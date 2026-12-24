use crate::{
    Tool, ToolContext, ToolFuture, ToolRegistry,
    process::{ProcessOutput, run_process_with_env},
    store::atomic_write,
};
use mue_control::{Candidate, Verification, publication_gate};
use mue_core::{Error, Result, ToolDefinition, ToolOutput};
use serde::{Deserialize, Serialize};
use serde_json::{Value, json};
use sha2::{Digest, Sha256};
use std::{
    collections::BTreeMap,
    fs::{File, OpenOptions},
    io::Read,
    path::{Path, PathBuf},
    sync::Arc,
    time::Duration,
};
use tokio::sync::Mutex;

fn yes() -> bool {
    true
}
fn default_timeout() -> u64 {
    120
}

#[derive(Clone, Debug, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct CheckCommand {
    pub name: String,
    pub program: String,
    #[serde(default)]
    pub args: Vec<String>,
    #[serde(default = "default_timeout")]
    pub timeout_seconds: u64,
    #[serde(default)]
    pub replay_safe: bool,
}

#[derive(Clone, Debug, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct GitPolicy {
    pub checks: Vec<CheckCommand>,
    #[serde(default)]
    pub remote: Option<String>,
    #[serde(default)]
    pub branch: Option<String>,
    #[serde(default = "yes")]
    pub publish: bool,
}

impl GitPolicy {
    pub fn validate_contract(&self, contract: &crate::TaskContract) -> Result<()> {
        if self.publish && contract.reply_pattern.is_some() {
            return Err(Error::new(
                "task_contract",
                "reply_pattern cannot be verified before Git publication; use a separate reporting run",
            ));
        }
        Ok(())
    }

    pub fn validate(&self) -> Result<()> {
        if self.checks.is_empty() || self.checks.len() > 32 {
            return Err(Error::new(
                "git_policy",
                "configure 1..32 required verification commands",
            ));
        }
        let mut names = std::collections::BTreeSet::new();
        for check in &self.checks {
            mue_control::identifier(&check.name)?;
            if !names.insert(&check.name)
                || check.program.is_empty()
                || check.program.len() > 4096
                || check.args.len() > 128
                || !(1..=3600).contains(&check.timeout_seconds)
                || check.args.iter().map(String::len).sum::<usize>() > 32 * 1024
            {
                return Err(Error::new(
                    "git_policy",
                    "invalid or duplicate verification command",
                ));
            }
        }
        if self.publish {
            let remote = self
                .remote
                .as_deref()
                .ok_or_else(|| Error::new("git_policy", "publishing needs a named remote"))?;
            mue_control::identifier(remote)?;
            if remote.starts_with('-')
                || self.branch.as_ref().is_none_or(|b| {
                    b.is_empty() || b.len() > 256 || b.chars().any(char::is_control)
                })
            {
                return Err(Error::new("git_policy", "invalid remote or target branch"));
            }
        }
        Ok(())
    }
}

#[derive(Clone, Debug, Serialize, Deserialize)]
pub struct GitBinding {
    pub run_id: String,
    pub original: PathBuf,
    pub workspace: PathBuf,
    pub journal: PathBuf,
}

#[derive(Clone, Debug, Serialize, Deserialize)]
struct CommitIntent {
    workspace: PathBuf,
    parent: String,
    tree: String,
    second_parent: Option<String>,
    message: String,
    date: String,
    commit: Option<String>,
    complete: bool,
    milestone: Option<String>,
}

#[derive(Clone, Debug, Serialize, Deserialize)]
struct CheckResult {
    name: String,
    exit_code: Option<i32>,
    passed: bool,
    stdout: String,
    stderr: String,
}

#[derive(Clone, Debug, Serialize, Deserialize)]
struct Checked {
    evidence: Verification,
    checks: Vec<CheckResult>,
}

#[derive(Clone, Debug, Serialize, Deserialize)]
struct PushIntent {
    commit: String,
    evidence: String,
    complete: bool,
}

#[derive(Clone, Debug, Serialize, Deserialize)]
struct GitState {
    version: u32,
    binding: GitBinding,
    policy: GitPolicy,
    suite: String,
    base: String,
    branch: String,
    author_name: String,
    author_email: String,
    commits: BTreeMap<String, CommitIntent>,
    verifications: BTreeMap<String, Checked>,
    pushes: BTreeMap<String, PushIntent>,
    verification_attempts: u32,
}

pub struct GitService {
    binding: GitBinding,
    policy: GitPolicy,
    state: Mutex<GitState>,
    _lock: File,
}

impl GitService {
    pub(crate) fn validate_contract(&self, contract: &crate::TaskContract) -> Result<()> {
        self.policy.validate_contract(contract)
    }

    pub async fn create(
        workspace: &Path,
        run_id: &str,
        policy: GitPolicy,
        context: &ToolContext,
    ) -> Result<Arc<Self>> {
        policy.validate()?;
        mue_control::identifier(run_id)?;
        let original = workspace
            .canonicalize()
            .map_err(|e| crate::io_error("open Git workspace", e))?;
        let repo = PathBuf::from(
            git(
                &original,
                &["rev-parse", "--show-toplevel"],
                None,
                &[],
                context,
            )
            .await?,
        )
        .canonicalize()
        .map_err(|e| crate::io_error("open repository root", e))?;
        let relative = original
            .strip_prefix(&repo)
            .map_err(|_| Error::new("git_workspace", "workspace is outside its repository"))?
            .to_owned();
        if !git(
            &repo,
            &["status", "--porcelain", "--untracked-files=normal"],
            None,
            &[],
            context,
        )
        .await?
        .is_empty()
        {
            return Err(Error::new(
                "git_dirty",
                "the initial repository has uncommitted changes; select a clean committed baseline",
            ));
        }
        let common = repo
            .join(
                git(
                    &repo,
                    &["rev-parse", "--git-common-dir"],
                    None,
                    &[],
                    context,
                )
                .await?,
            )
            .canonicalize()
            .map_err(|e| crate::io_error("open common Git directory", e))?;
        let directory = common.join("mue-runs").join(run_id);
        tokio::fs::create_dir_all(&directory)
            .await
            .map_err(|e| crate::io_error("create Git run directory", e))?;
        let journal = directory.join("state.json");
        let lock = acquire_lock(&journal)?;
        if journal.exists() {
            return Err(Error::new(
                "git_run_exists",
                "Git run already exists; resume its saved run",
            ));
        }
        let branch = format!("mue/{run_id}");
        let base = git(&repo, &["rev-parse", "HEAD"], None, &[], context).await?;
        let tree = directory.join("worktree");
        if !tree.exists() {
            git(
                &repo,
                &[
                    "worktree",
                    "add",
                    "-b",
                    &branch,
                    &tree.to_string_lossy(),
                    &base,
                ],
                None,
                &[],
                context,
            )
            .await?;
        } else if git(&tree, &["rev-parse", "HEAD"], None, &[], context).await? != base {
            return Err(Error::new(
                "git_run_exists",
                "unrecorded run worktree has a different base",
            ));
        }
        if let Some(target) = &policy.branch {
            git(
                &repo,
                &["check-ref-format", &format!("refs/heads/{target}")],
                None,
                &[],
                context,
            )
            .await?;
        }
        let binding = GitBinding {
            run_id: run_id.into(),
            original,
            workspace: tree
                .join(relative)
                .canonicalize()
                .map_err(|e| crate::io_error("open run worktree", e))?,
            journal,
        };
        let state = GitState {
            version: 1,
            binding: binding.clone(),
            suite: digest(
                &serde_json::to_vec(&policy)
                    .map_err(|_| Error::new("git_policy", "cannot encode policy"))?,
            ),
            policy: policy.clone(),
            base,
            branch,
            author_name: git(&repo, &["config", "user.name"], None, &[], context).await?,
            author_email: git(&repo, &["config", "user.email"], None, &[], context).await?,
            commits: BTreeMap::new(),
            verifications: BTreeMap::new(),
            pushes: BTreeMap::new(),
            verification_attempts: 0,
        };
        let service = Arc::new(Self {
            binding,
            policy,
            state: Mutex::new(state),
            _lock: lock,
        });
        service.save(&*service.state.lock().await).await?;
        Ok(service)
    }

    pub async fn resume(binding: &GitBinding) -> Result<Arc<Self>> {
        let lock = acquire_lock(&binding.journal)?;
        let path = binding.journal.clone();
        let state: GitState = tokio::task::spawn_blocking(move || -> Result<GitState> {
            let mut bytes = Vec::new();
            File::open(path)
                .map_err(|e| crate::io_error("open Git journal", e))?
                .take(8 * 1024 * 1024 + 1)
                .read_to_end(&mut bytes)
                .map_err(|e| crate::io_error("read Git journal", e))?;
            if bytes.len() > 8 * 1024 * 1024 {
                return Err(Error::new("git_journal", "Git journal exceeds its limit"));
            }
            serde_json::from_slice(&bytes)
                .map_err(|_| Error::new("git_journal", "invalid Git journal"))
        })
        .await
        .map_err(|_| Error::new("git_journal", "Git journal worker stopped"))??;
        if state.version != 1
            || state.binding.run_id != binding.run_id
            || state.binding.workspace != binding.workspace
            || state.binding.journal != binding.journal
        {
            return Err(Error::new(
                "git_journal",
                "unsupported Git journal version or mismatched run",
            ));
        }
        state.policy.validate()?;
        Ok(Arc::new(Self {
            binding: binding.clone(),
            policy: state.policy.clone(),
            state: Mutex::new(state),
            _lock: lock,
        }))
    }

    pub fn binding(&self) -> &GitBinding {
        &self.binding
    }

    pub fn install(self: &Arc<Self>, registry: &mut ToolRegistry) -> Result<()> {
        for kind in [
            GitKind::Snapshot,
            GitKind::Checkpoint,
            GitKind::Integrate,
            GitKind::Verify,
            GitKind::Publish,
            GitKind::Status,
        ] {
            registry.register(GitTool {
                service: self.clone(),
                kind,
            })?;
        }
        Ok(())
    }

    async fn save(&self, state: &GitState) -> Result<()> {
        let bytes = serde_json::to_vec(state)
            .map_err(|_| Error::new("git_journal", "cannot encode Git journal"))?;
        if bytes.len() > 8 * 1024 * 1024 {
            return Err(Error::new("git_journal", "Git journal budget exhausted"));
        }
        let path = self.binding.journal.clone();
        tokio::task::spawn_blocking(move || atomic_write(&path, &bytes))
            .await
            .map_err(|_| Error::new("git_journal", "journal worker stopped"))?
    }

    async fn workspace(&self, requested: Option<&str>, context: &ToolContext) -> Result<PathBuf> {
        let path = requested
            .map(PathBuf::from)
            .unwrap_or_else(|| context.workspace.as_ref().clone());
        let path = path
            .canonicalize()
            .map_err(|e| crate::io_error("open owned workspace", e))?;
        if !context.owned_workspaces.iter().any(|owned| owned == &path) {
            return Err(Error::new(
                "git_scope",
                "Git operation targets an unowned workspace",
            ));
        }
        let common = path
            .join(
                git(
                    &path,
                    &["rev-parse", "--git-common-dir"],
                    None,
                    &[],
                    context,
                )
                .await?,
            )
            .canonicalize()
            .map_err(|e| crate::io_error("resolve Git repository", e))?;
        let own_common = self
            .binding
            .workspace
            .join(
                git(
                    &self.binding.workspace,
                    &["rev-parse", "--git-common-dir"],
                    None,
                    &[],
                    context,
                )
                .await?,
            )
            .canonicalize()
            .map_err(|e| crate::io_error("resolve run repository", e))?;
        if common != own_common {
            return Err(Error::new(
                "git_scope",
                "workspace belongs to another repository",
            ));
        }
        Ok(path)
    }

    async fn snapshot(&self, workspace: &Path, key: &str, context: &ToolContext) -> Result<Value> {
        let parent = git(workspace, &["rev-parse", "HEAD"], None, &[], context).await?;
        let index = self
            .binding
            .journal
            .parent()
            .expect("run directory")
            .join("indexes")
            .join(key);
        tokio::fs::create_dir_all(index.parent().expect("index directory"))
            .await
            .map_err(|e| crate::io_error("create private index", e))?;
        let environment = vec![(
            "GIT_INDEX_FILE".into(),
            index.to_string_lossy().into_owned(),
        )];
        git(
            workspace,
            &["read-tree", &parent],
            None,
            &environment,
            context,
        )
        .await?;
        git(
            workspace,
            &["add", "--all", "--", "."],
            None,
            &environment,
            context,
        )
        .await?;
        let tree = git(workspace, &["write-tree"], None, &environment, context).await?;
        let mut diff_context = context.clone();
        diff_context.max_output_bytes = 1024 * 1024;
        let diff = git(
            workspace,
            &[
                "diff",
                "--no-ext-diff",
                "--no-textconv",
                "--no-color",
                &parent,
                &tree,
                "--",
                ".",
            ],
            None,
            &[],
            &diff_context,
        )
        .await?;
        Ok(
            json!({"workspace":workspace,"parent":parent,"tree":tree,"diff":excerpt(&diff,12*1024),
            "diff_truncated":diff.len()>12*1024}),
        )
    }

    async fn checkpoint(&self, key: &str, input: Value, context: &ToolContext) -> Result<Value> {
        #[derive(Deserialize)]
        #[serde(deny_unknown_fields)]
        struct Args {
            workspace: Option<String>,
            expected_parent: String,
            expected_tree: String,
            message: String,
            milestone: Option<String>,
        }
        let args: Args = serde_json::from_value(input)
            .map_err(|e| Error::new("git_arguments", e.to_string()))?;
        oid(&args.expected_parent)?;
        oid(&args.expected_tree)?;
        if args.message.trim().is_empty() || args.message.len() > 4096 {
            return Err(Error::new(
                "git_message",
                "commit message must contain 1..4096 bytes",
            ));
        }
        let workspace = self.workspace(args.workspace.as_deref(), context).await?;
        let mut state = self.state.lock().await;
        if let Some(intent) = state.commits.get(key) {
            if intent.workspace != workspace
                || intent.parent != args.expected_parent
                || intent.tree != args.expected_tree
                || intent.message != args.message
            {
                return Err(Error::new(
                    "git_effect_conflict",
                    "commit operation identity was reused with another request",
                ));
            }
        } else {
            let snapshot = self.snapshot(&workspace, key, context).await?;
            if snapshot["parent"] != args.expected_parent || snapshot["tree"] != args.expected_tree
            {
                return Err(Error::new(
                    "git_snapshot_changed",
                    "workspace changed since the reviewed snapshot",
                ));
            }
            let parent_tree = git(
                &workspace,
                &["rev-parse", &format!("{}^{{tree}}", args.expected_parent)],
                None,
                &[],
                context,
            )
            .await?;
            if parent_tree == args.expected_tree {
                return Ok(
                    json!({"commit":args.expected_parent,"tree":args.expected_tree,"empty":true,"milestone":args.milestone,"workspace":workspace}),
                );
            }
            state.commits.insert(
                key.into(),
                CommitIntent {
                    workspace,
                    parent: args.expected_parent,
                    tree: args.expected_tree,
                    second_parent: None,
                    message: args.message,
                    date: format!("{} +0000", crate::managed::now_ms() / 1000),
                    commit: None,
                    complete: false,
                    milestone: args.milestone,
                },
            );
            self.save(&state).await?;
        }
        self.apply_commit(key, &mut state, context).await
    }

    async fn apply_commit(
        &self,
        key: &str,
        state: &mut GitState,
        context: &ToolContext,
    ) -> Result<Value> {
        let mut intent = state.commits[key].clone();
        if intent.commit.is_none() {
            let mut args = vec![
                "commit-tree".into(),
                intent.tree.clone(),
                "-p".into(),
                intent.parent.clone(),
            ];
            if let Some(parent) = &intent.second_parent {
                args.extend(["-p".into(), parent.clone()]);
            }
            let environment = vec![
                ("GIT_AUTHOR_NAME".into(), state.author_name.clone()),
                ("GIT_AUTHOR_EMAIL".into(), state.author_email.clone()),
                ("GIT_COMMITTER_NAME".into(), state.author_name.clone()),
                ("GIT_COMMITTER_EMAIL".into(), state.author_email.clone()),
                ("GIT_AUTHOR_DATE".into(), intent.date.clone()),
                ("GIT_COMMITTER_DATE".into(), intent.date.clone()),
            ];
            let message = format!("{}\n\nMue-Operation: {key}\n", intent.message.trim());
            let output = run_process_with_env(
                "git",
                &args,
                &intent.workspace,
                Some(message.into_bytes()),
                &environment,
                context,
            )
            .await?;
            if !output.success {
                return Err(Error::new("git_commit", output.stderr));
            }
            intent.commit = Some(output.stdout.trim().into());
            state.commits.insert(key.into(), intent.clone());
            self.save(state).await?;
        }
        let commit = intent.commit.clone().expect("prepared commit");
        let head = git(
            &intent.workspace,
            &["rev-parse", "HEAD"],
            None,
            &[],
            context,
        )
        .await?;
        if head == intent.parent {
            git(
                &intent.workspace,
                &["update-ref", "HEAD", &commit, &intent.parent],
                None,
                &[],
                context,
            )
            .await?;
        } else if head != commit && !intent.complete {
            return Err(Error::new(
                "git_head_changed",
                "branch moved while a commit was pending",
            ));
        }
        if !intent.complete {
            if intent.second_parent.is_some() {
                git(
                    &intent.workspace,
                    &["read-tree", "-m", "-u", &intent.parent, &commit],
                    None,
                    &[],
                    context,
                )
                .await?;
            } else {
                git(
                    &intent.workspace,
                    &["read-tree", &commit],
                    None,
                    &[],
                    context,
                )
                .await?;
            }
            intent.complete = true;
            state.commits.insert(key.into(), intent.clone());
            self.save(state).await?;
        }
        Ok(
            json!({"commit":commit,"tree":intent.tree,"workspace":intent.workspace,"milestone":intent.milestone,"empty":false}),
        )
    }

    async fn integrate(&self, key: &str, input: Value, context: &ToolContext) -> Result<Value> {
        #[derive(Deserialize)]
        #[serde(deny_unknown_fields)]
        struct Args {
            commit: String,
            expected_parent: String,
            message: String,
        }
        let args: Args = serde_json::from_value(input)
            .map_err(|e| Error::new("git_arguments", e.to_string()))?;
        oid(&args.commit)?;
        oid(&args.expected_parent)?;
        if args.message.trim().is_empty() || args.message.len() > 4096 {
            return Err(Error::new(
                "git_message",
                "integration needs a bounded commit message",
            ));
        }
        self.workspace(Some(&self.binding.workspace.to_string_lossy()), context)
            .await?;
        let mut state = self.state.lock().await;
        if !state.commits.contains_key(key) {
            let head = git(
                &self.binding.workspace,
                &["rev-parse", "HEAD"],
                None,
                &[],
                context,
            )
            .await?;
            if head != args.expected_parent || !clean(&self.binding.workspace, context).await? {
                return Err(Error::new(
                    "git_head_changed",
                    "integration needs the expected clean parent",
                ));
            }
            if !state
                .commits
                .values()
                .any(|c| c.complete && c.commit.as_deref() == Some(&args.commit))
            {
                return Err(Error::new(
                    "git_scope",
                    "integrate requires a recorded run-owned commit",
                ));
            }
            let merged = git(
                &self.binding.workspace,
                &["merge-tree", "--write-tree", &head, &args.commit],
                None,
                &[],
                context,
            )
            .await?;
            let tree = merged.lines().next().unwrap_or("").to_owned();
            oid(&tree)?;
            state.commits.insert(
                key.into(),
                CommitIntent {
                    workspace: self.binding.workspace.clone(),
                    parent: head,
                    tree,
                    second_parent: Some(args.commit),
                    message: args.message,
                    date: format!("{} +0000", crate::managed::now_ms() / 1000),
                    commit: None,
                    complete: false,
                    milestone: None,
                },
            );
            self.save(&state).await?;
        }
        self.apply_commit(key, &mut state, context).await
    }

    async fn candidate(
        &self,
        commit: &str,
        context: &ToolContext,
        state: &GitState,
    ) -> Result<Candidate> {
        oid(commit)?;
        if !context.publish_ready {
            return Err(Error::new(
                "verify_busy",
                "finish required work before sealing a candidate",
            ));
        }
        let head = git(
            &self.binding.workspace,
            &["rev-parse", "HEAD"],
            None,
            &[],
            context,
        )
        .await?;
        if head != commit || !clean(&self.binding.workspace, context).await? {
            return Err(Error::new(
                "candidate_changed",
                "candidate must be the clean run branch HEAD",
            ));
        }
        for contribution in state
            .commits
            .values()
            .filter(|c| c.complete && c.workspace != self.binding.workspace)
        {
            if let Some(child) = &contribution.commit
                && git(
                    &self.binding.workspace,
                    &["merge-base", "--is-ancestor", child, commit],
                    None,
                    &[],
                    context,
                )
                .await
                .is_err()
            {
                return Err(Error::new(
                    "contribution_missing",
                    format!("integrate recorded child commit {child} before verifying"),
                ));
            }
        }
        let tree = git(
            &self.binding.workspace,
            &["rev-parse", &format!("{commit}^{{tree}}")],
            None,
            &[],
            context,
        )
        .await?;
        Ok(Candidate {
            commit: commit.into(),
            tree,
            revision: context.mutation_revision,
            workset: context.workset.clone(),
            suite: state.suite.clone(),
        })
    }

    async fn verify(&self, key: &str, input: Value, context: &ToolContext) -> Result<Value> {
        #[derive(Deserialize)]
        #[serde(deny_unknown_fields)]
        struct Args {
            commit: String,
        }
        let args: Args = serde_json::from_value(input)
            .map_err(|e| Error::new("git_arguments", e.to_string()))?;
        let mut state = self.state.lock().await;
        let candidate = self.candidate(&args.commit, context, &state).await?;
        if let Some(previous) = state.verifications.get(key) {
            if previous.evidence.candidate != candidate {
                return Err(Error::new(
                    "verification_changed",
                    "verification operation now names a different candidate",
                ));
            }
            return Ok(json!(previous));
        }
        state.verification_attempts += 1;
        if state.verification_attempts > 128 {
            return Err(Error::new(
                "verification_limit",
                "verification attempt budget exhausted",
            ));
        }
        self.save(&state).await?;
        let directory = self
            .binding
            .journal
            .parent()
            .expect("run directory")
            .join("checks")
            .join(format!("{key}-{}", state.verification_attempts));
        git(
            &self.binding.workspace,
            &[
                "worktree",
                "add",
                "--detach",
                &directory.to_string_lossy(),
                &args.commit,
            ],
            None,
            &[],
            context,
        )
        .await?;
        let repo = PathBuf::from(
            git(
                &self.binding.workspace,
                &["rev-parse", "--show-toplevel"],
                None,
                &[],
                context,
            )
            .await?,
        )
        .canonicalize()
        .map_err(|e| crate::io_error("open verification repository", e))?;
        let relative = self
            .binding
            .workspace
            .strip_prefix(&repo)
            .map_err(|_| Error::new("git_workspace", "invalid project prefix"))?;
        let workspace = directory.join(relative);
        let mut checks = Vec::new();
        for check in &state.policy.checks {
            let mut check_context = context.clone();
            check_context.timeout = Duration::from_secs(check.timeout_seconds);
            check_context.max_output_bytes = 64 * 1024;
            let output = run_process_with_env(
                &check.program,
                &check.args,
                &workspace,
                None,
                &[],
                &check_context,
            )
            .await;
            match output {
                Ok(output) => checks.push(CheckResult {
                    name: check.name.clone(),
                    exit_code: output.exit_code,
                    passed: output.success,
                    stdout: excerpt(&output.stdout, 8192),
                    stderr: excerpt(&output.stderr, 8192),
                }),
                Err(error) if error.code == "cancelled" => return Err(error),
                Err(error) => checks.push(CheckResult {
                    name: check.name.clone(),
                    exit_code: None,
                    passed: false,
                    stdout: String::new(),
                    stderr: error.to_string(),
                }),
            }
        }
        let source_clean = git(
            &workspace,
            &["diff", "--exit-code", "HEAD", "--"],
            None,
            &[],
            context,
        )
        .await
        .is_ok()
            && git(
                &workspace,
                &["diff", "--cached", "--exit-code", "HEAD", "--"],
                None,
                &[],
                context,
            )
            .await
            .is_ok();
        let passed = source_clean && checks.iter().all(|c| c.passed);
        let checked = Checked {
            evidence: Verification {
                id: key.into(),
                candidate,
                passed,
            },
            checks,
        };
        state.verifications.insert(key.into(), checked.clone());
        self.save(&state).await?;
        Ok(json!(checked))
    }

    async fn publish(&self, key: &str, input: Value, context: &ToolContext) -> Result<Value> {
        #[derive(Deserialize)]
        #[serde(deny_unknown_fields)]
        struct Args {
            commit: String,
            evidence: String,
        }
        let args: Args = serde_json::from_value(input)
            .map_err(|e| Error::new("git_arguments", e.to_string()))?;
        let mut state = self.state.lock().await;
        if !state.policy.publish {
            return Err(Error::new(
                "publish_denied",
                "this run has no publication grant",
            ));
        }
        let candidate = self.candidate(&args.commit, context, &state).await?;
        let evidence = &state
            .verifications
            .get(&args.evidence)
            .ok_or_else(|| Error::new("verification_missing", "unknown verification receipt"))?
            .evidence;
        publication_gate(evidence, &candidate, context.publish_ready)?;
        let remote = state.policy.remote.clone().expect("validated remote");
        let branch = state.policy.branch.clone().expect("validated branch");
        let target = format!("refs/heads/{branch}");
        if let Some(previous) = state.pushes.get(key) {
            if previous.commit != args.commit || previous.evidence != args.evidence {
                return Err(Error::new(
                    "git_effect_conflict",
                    "push operation identity changed",
                ));
            }
        } else {
            state.pushes.insert(
                key.into(),
                PushIntent {
                    commit: args.commit.clone(),
                    evidence: args.evidence.clone(),
                    complete: false,
                },
            );
            self.save(&state).await?;
        }
        if !state.pushes[key].complete {
            let advertised = git(
                &self.binding.workspace,
                &["ls-remote", &remote, &target],
                None,
                &[],
                context,
            )
            .await?;
            if advertised.split_whitespace().next() != Some(args.commit.as_str()) {
                git(
                    &self.binding.workspace,
                    &[
                        "push",
                        "--porcelain",
                        &remote,
                        &format!("{}:{target}", args.commit),
                    ],
                    None,
                    &[],
                    context,
                )
                .await?;
            }
            state.pushes.get_mut(key).expect("recorded push").complete = true;
            self.save(&state).await?;
        }
        Ok(
            json!({"published":true,"commit":args.commit,"remote":remote,"branch":branch,"evidence":args.evidence}),
        )
    }

    pub async fn completion(&self, context: &ToolContext) -> Result<Value> {
        let state = self.state.lock().await;
        let head = git(
            &self.binding.workspace,
            &["rev-parse", "HEAD"],
            None,
            &[],
            context,
        )
        .await?;
        let current = Candidate {
            commit: head.clone(),
            tree: git(
                &self.binding.workspace,
                &["rev-parse", "HEAD^{tree}"],
                None,
                &[],
                context,
            )
            .await?,
            revision: context.mutation_revision,
            workset: context.workset.clone(),
            suite: state.suite.clone(),
        };
        let verified = state
            .verifications
            .values()
            .any(|v| publication_gate(&v.evidence, &current, context.publish_ready).is_ok());
        let published = state
            .pushes
            .values()
            .any(|p| p.complete && p.commit == head);
        let complete = verified
            && clean(&self.binding.workspace, context).await?
            && (!state.policy.publish || published);
        Ok(
            json!({"complete":complete,"verified":verified,"published":published,"commit":head,
            "workspace":self.binding.workspace,"branch":state.branch,"remote":state.policy.remote,"target":state.policy.branch}),
        )
    }
}

#[derive(Clone, Copy)]
enum GitKind {
    Snapshot,
    Checkpoint,
    Integrate,
    Verify,
    Publish,
    Status,
}
struct GitTool {
    service: Arc<GitService>,
    kind: GitKind,
}

impl Tool for GitTool {
    fn definition(&self) -> ToolDefinition {
        let (name, description, properties, required, writes, idempotent) = match self.kind {
            GitKind::Snapshot => (
                "git_snapshot",
                "Capture the exact parent/tree and a bounded diff of an owned workspace.",
                json!({"workspace":{"type":"string"}}),
                vec![],
                false,
                true,
            ),
            GitKind::Checkpoint => (
                "git_checkpoint",
                "Commit a reviewed unchanged snapshot with a meaningful message. Uses a private index and durable intent.",
                json!({"workspace":{"type":"string"},"expected_parent":{"type":"string"},"expected_tree":{"type":"string"},"message":{"type":"string"},"milestone":{"type":"string"}}),
                vec!["expected_parent", "expected_tree", "message"],
                true,
                true,
            ),
            GitKind::Integrate => (
                "git_integrate",
                "Merge a recorded child commit into the clean run branch, preserving both histories.",
                json!({"commit":{"type":"string"},"expected_parent":{"type":"string"},"message":{"type":"string"}}),
                vec!["commit", "expected_parent", "message"],
                true,
                true,
            ),
            GitKind::Verify => (
                "git_verify",
                "Run the user-pinned checks on an isolated checkout of the exact final commit. Wait for work to finish first.",
                json!({"commit":{"type":"string"}}),
                vec!["commit"],
                true,
                self.service.policy.checks.iter().all(|c| c.replay_safe),
            ),
            GitKind::Publish => (
                "git_publish",
                "Push the verified exact commit to the user-granted remote/branch after the host's completion gate passes.",
                json!({"commit":{"type":"string"},"evidence":{"type":"string"}}),
                vec!["commit", "evidence"],
                true,
                true,
            ),
            GitKind::Status => (
                "git_run_status",
                "Inspect run-owned commits and verification receipts.",
                json!({}),
                vec![],
                false,
                true,
            ),
        };
        ToolDefinition {
            name: name.into(),
            description: description.into(),
            idempotent,
            writes,
            input_schema: json!({"type":"object","properties":properties,"required":required,"additionalProperties":false}),
        }
    }

    fn execute<'a>(
        &'a self,
        id: &'a str,
        input: Value,
        context: &'a ToolContext,
    ) -> ToolFuture<'a> {
        Box::pin(async move {
            let key = digest(format!("{}:{id}", context.operation_namespace).as_bytes());
            let value = match self.kind {
                GitKind::Snapshot => {
                    let workspace = self
                        .service
                        .workspace(input.get("workspace").and_then(Value::as_str), context)
                        .await?;
                    let _guard = self.service.state.lock().await;
                    self.service.snapshot(&workspace, &key, context).await?
                }
                GitKind::Checkpoint => self.service.checkpoint(&key, input, context).await?,
                GitKind::Integrate => self.service.integrate(&key, input, context).await?,
                GitKind::Verify => self.service.verify(&key, input, context).await?,
                GitKind::Publish => self.service.publish(&key, input, context).await?,
                GitKind::Status => {
                    let state = self.service.state.lock().await;
                    json!({"workspace":state.binding.workspace,"branch":state.branch,"commits":state.commits,
                        "verifications":state.verifications,"pushes":state.pushes})
                }
            };
            Ok(ToolOutput::success(value.to_string()))
        })
    }
}

fn acquire_lock(journal: &Path) -> Result<File> {
    let lock = OpenOptions::new()
        .create(true)
        .truncate(false)
        .read(true)
        .write(true)
        .open(journal.with_extension("lock"))
        .map_err(|e| crate::io_error("open Git run lock", e))?;
    lock.try_lock()
        .map_err(|_| Error::new("git_run_busy", "another host owns this Git run"))?;
    Ok(lock)
}

async fn git(
    workspace: &Path,
    args: &[&str],
    input: Option<Vec<u8>>,
    environment: &[(String, String)],
    context: &ToolContext,
) -> Result<String> {
    let output: ProcessOutput = run_process_with_env(
        "git",
        &args.iter().map(|s| (*s).into()).collect::<Vec<_>>(),
        workspace,
        input,
        environment,
        context,
    )
    .await?;
    if !output.success {
        return Err(Error::new("git", excerpt(&output.stderr, 8192)));
    }
    Ok(output.stdout.trim().to_owned())
}

async fn clean(workspace: &Path, context: &ToolContext) -> Result<bool> {
    Ok(git(
        workspace,
        &["status", "--porcelain", "--untracked-files=normal"],
        None,
        &[],
        context,
    )
    .await?
    .is_empty())
}

fn oid(value: &str) -> Result<()> {
    if !matches!(value.len(), 40 | 64) || !value.bytes().all(|b| b.is_ascii_hexdigit()) {
        return Err(Error::new("git_oid", "expected a complete Git object ID"));
    }
    Ok(())
}

pub(crate) fn digest(bytes: &[u8]) -> String {
    format!("{:x}", Sha256::digest(bytes))
}
fn excerpt(value: &str, limit: usize) -> String {
    let mut end = value.len().min(limit);
    while !value.is_char_boundary(end) {
        end -= 1;
    }
    value[..end].into()
}
