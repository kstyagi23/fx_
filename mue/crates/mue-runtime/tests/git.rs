use mue_runtime::{
    CancellationToken, CheckCommand, GitPolicy, GitService, ToolContext, ToolRegistry,
};
use serde_json::{Value, json};
use std::{
    path::{Path, PathBuf},
    process::Command,
};

fn git(path: &Path, args: &[&str]) -> String {
    let output = Command::new("git")
        .current_dir(path)
        .args(args)
        .output()
        .unwrap();
    assert!(
        output.status.success(),
        "git {args:?}: {}",
        String::from_utf8_lossy(&output.stderr)
    );
    String::from_utf8(output.stdout).unwrap().trim().into()
}

fn repository(base: &Path) -> PathBuf {
    let repo = base.join("repo");
    std::fs::create_dir(&repo).unwrap();
    git(&repo, &["init", "--initial-branch=main"]);
    git(&repo, &["config", "user.name", "μe fixture"]);
    git(&repo, &["config", "user.email", "fixture@example.test"]);
    std::fs::write(repo.join("README.md"), "Fixture baseline\n").unwrap();
    git(&repo, &["add", "README.md"]);
    git(&repo, &["commit", "-m", "Initial fixture"]);
    let remote = base.join("remote.git");
    git(base, &["init", "--bare", &remote.to_string_lossy()]);
    git(
        &repo,
        &["remote", "add", "origin", &remote.to_string_lossy()],
    );
    git(&repo, &["push", "origin", "main"]);
    repo
}

fn policy(path: &str) -> GitPolicy {
    GitPolicy {
        checks: vec![CheckCommand {
            name: "required-artifact".into(),
            program: "git".into(),
            args: vec!["cat-file".into(), "-e".into(), format!("HEAD:{path}")],
            timeout_seconds: 20,
            replay_safe: true,
        }],
        remote: Some("origin".into()),
        branch: Some("main".into()),
        publish: true,
    }
}

async fn tool(
    registry: &ToolRegistry,
    name: &str,
    id: &str,
    input: Value,
    context: &ToolContext,
) -> Value {
    let output = registry
        .execute(name, id, &input.to_string(), context)
        .await
        .unwrap();
    assert!(!output.is_error, "{}", output.content);
    serde_json::from_str(&output.content).unwrap()
}

#[tokio::test]
async fn checkpoint_is_reconciled_and_only_exact_verified_commit_can_publish() {
    let dir = tempfile::tempdir().unwrap();
    let repo = repository(dir.path());
    let original = git(&repo, &["rev-parse", "HEAD"]);
    let initial = ToolContext::new(&repo, CancellationToken::new()).unwrap();
    let service = GitService::create(&repo, "git-fixture", policy("result.txt"), &initial)
        .await
        .unwrap();
    let binding = service.binding().clone();
    let mut context = ToolContext::new(&binding.workspace, CancellationToken::new()).unwrap();
    context.operation_namespace = "fixture/root".into();
    context.mutation_revision = 1;
    context.workset = "accepted-workset".into();
    context.publish_ready = true;
    let mut tools = ToolRegistry::new();
    service.install(&mut tools).unwrap();
    std::fs::write(binding.workspace.join("result.txt"), "Verified fixture\n").unwrap();
    let snapshot = tool(&tools, "git_snapshot", "snapshot", json!({}), &context).await;
    let input = json!({"expected_parent":snapshot["parent"],"expected_tree":snapshot["tree"],"message":"Add verified fixture result"});
    let commit = tool(
        &tools,
        "git_checkpoint",
        "checkpoint",
        input.clone(),
        &context,
    )
    .await;
    assert_eq!(
        git(&binding.workspace, &["rev-list", "--count", "HEAD"]),
        "2"
    );
    assert_eq!(git(&repo, &["rev-parse", "HEAD"]), original);
    assert!(!repo.join("result.txt").exists());
    drop(tools);
    drop(service);
    let service = GitService::resume(&binding).await.unwrap();
    let mut tools = ToolRegistry::new();
    service.install(&mut tools).unwrap();
    let replay = tool(&tools, "git_checkpoint", "checkpoint", input, &context).await;
    assert_eq!(commit["commit"], replay["commit"]);
    assert_eq!(
        git(&binding.workspace, &["rev-list", "--count", "HEAD"]),
        "2"
    );
    let verified = tool(
        &tools,
        "git_verify",
        "verify",
        json!({"commit":commit["commit"]}),
        &context,
    )
    .await;
    assert_eq!(verified["evidence"]["passed"], true);
    let publish = json!({"commit":commit["commit"],"evidence":verified["evidence"]["id"]});
    context.mutation_revision += 1;
    assert!(
        tools
            .execute("git_publish", "publish", &publish.to_string(), &context)
            .await
            .is_err()
    );
    context.mutation_revision -= 1;
    context.publish_ready = false;
    assert!(
        tools
            .execute("git_publish", "publish", &publish.to_string(), &context)
            .await
            .is_err()
    );
    context.publish_ready = true;
    let result = tool(&tools, "git_publish", "publish", publish.clone(), &context).await;
    assert_eq!(result["published"], true);
    assert_eq!(
        git(
            &dir.path().join("remote.git"),
            &["rev-parse", "refs/heads/main"]
        ),
        commit["commit"].as_str().unwrap()
    );
    assert_eq!(
        tool(&tools, "git_publish", "publish", publish, &context).await,
        result
    );
    assert_eq!(
        service.completion(&context).await.unwrap()["complete"],
        true
    );
    // The remote accepted the push, but the host lost its acknowledgment.
    drop(tools);
    drop(service);
    let mut journal: Value =
        serde_json::from_slice(&std::fs::read(&binding.journal).unwrap()).unwrap();
    for intent in journal["pushes"].as_object_mut().unwrap().values_mut() {
        intent["complete"] = json!(false);
    }
    std::fs::write(&binding.journal, serde_json::to_vec(&journal).unwrap()).unwrap();
    let service = GitService::resume(&binding).await.unwrap();
    let mut tools = ToolRegistry::new();
    service.install(&mut tools).unwrap();
    let reconciled = tool(
        &tools,
        "git_publish",
        "publish",
        json!({
            "commit":commit["commit"],"evidence":verified["evidence"]["id"]
        }),
        &context,
    )
    .await;
    assert_eq!(reconciled["published"], true);
    assert_eq!(
        git(
            &dir.path().join("remote.git"),
            &["rev-list", "--count", "refs/heads/main"]
        ),
        "2"
    );
}

#[tokio::test]
async fn failed_checks_and_unreviewed_mutations_cannot_publish() {
    let dir = tempfile::tempdir().unwrap();
    let repo = repository(dir.path());
    let initial = ToolContext::new(&repo, CancellationToken::new()).unwrap();
    let service = GitService::create(&repo, "failure", policy("missing.txt"), &initial)
        .await
        .unwrap();
    let mut context =
        ToolContext::new(&service.binding().workspace, CancellationToken::new()).unwrap();
    context.publish_ready = true;
    context.workset = "work".into();
    let mut tools = ToolRegistry::new();
    service.install(&mut tools).unwrap();
    std::fs::write(context.workspace.join("result.txt"), "first").unwrap();
    let snapshot = tool(&tools, "git_snapshot", "s", json!({}), &context).await;
    std::fs::write(context.workspace.join("result.txt"), "changed after review").unwrap();
    let input = json!({"expected_parent":snapshot["parent"],"expected_tree":snapshot["tree"],"message":"Reviewed change"});
    assert!(
        tools
            .execute("git_checkpoint", "c", &input.to_string(), &context)
            .await
            .is_err()
    );
    let snapshot = tool(&tools, "git_snapshot", "s2", json!({}), &context).await;
    let commit = tool(&tools,"git_checkpoint","c2",json!({"expected_parent":snapshot["parent"],"expected_tree":snapshot["tree"],"message":"Current change"}),&context).await;
    let checked = tool(
        &tools,
        "git_verify",
        "v",
        json!({"commit":commit["commit"]}),
        &context,
    )
    .await;
    assert_eq!(checked["evidence"]["passed"], false);
    assert!(
        tools
            .execute(
                "git_publish",
                "p",
                &json!({"commit":commit["commit"],"evidence":checked["evidence"]["id"]})
                    .to_string(),
                &context
            )
            .await
            .is_err()
    );
}
