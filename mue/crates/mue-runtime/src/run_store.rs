//! A single database worker commits control state, checkpoints, events and outbox
//! records atomically. SQLite never runs on the async executor's event loop.
use mue_control::{DomainEvent, Supervisor};
use mue_core::{Error, Result};
use rusqlite::{Connection, OpenFlags, OptionalExtension, params};
use serde::{Deserialize, Serialize};
use serde_json::Value;
use std::{
    fs::{File, OpenOptions},
    path::{Path, PathBuf},
    thread::JoinHandle,
};
use tokio::sync::{mpsc, oneshot};

const SCHEMA: u32 = 3;
const MAX_CHECKPOINT: usize = 16 * 1024 * 1024;
const MAX_RESIDENT_HISTORY: i64 = 64 * 1024 * 1024;

#[derive(Clone, Debug, Serialize, Deserialize, PartialEq, Eq)]
#[serde(rename_all = "snake_case")]
pub enum EffectState {
    Pending,
    Completed,
    Uncertain,
}

#[derive(Clone, Debug, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct EffectRecord {
    pub id: String,
    pub owner: String,
    pub generation: u64,
    pub state: EffectState,
    pub idempotent: bool,
    /// Missing in earlier databases: conservatively assume dispatch occurred.
    #[serde(default = "legacy_dispatched")]
    pub started: bool,
    pub request: Value,
    pub result: Option<Value>,
}

#[derive(Clone, Serialize, Deserialize)]
pub struct StoredRun {
    pub revision: u64,
    pub state: Supervisor,
    pub snapshots: Vec<(String, Vec<u8>)>,
    pub effects: Vec<EffectRecord>,
    pub extension: Value,
}

#[derive(Clone, Serialize, Deserialize)]
pub struct RunSummary {
    pub revision: u64,
    pub state: Supervisor,
    pub extension: Value,
}

fn legacy_dispatched() -> bool {
    true
}

pub struct Commit {
    pub expected_revision: u64,
    pub state: Supervisor,
    pub snapshots: Vec<(String, Vec<u8>)>,
    pub effects: Vec<EffectRecord>,
    pub events: Vec<DomainEvent>,
    pub extension: Value,
}

enum Request {
    Commit(Box<Commit>, oneshot::Sender<Result<u64>>),
    Events(u64, usize, oneshot::Sender<Result<Vec<DomainEvent>>>),
}

pub struct RunStore {
    path: PathBuf,
    sender: Option<mpsc::Sender<Request>>,
    worker: Option<JoinHandle<()>>,
}

impl RunStore {
    pub async fn open(path: &Path) -> Result<(Self, Option<StoredRun>)> {
        let path = path.to_owned();
        let worker_path = path.clone();
        let (sender, mut receiver) = mpsc::channel(16);
        let (ready, started) = oneshot::channel();
        let worker = std::thread::Builder::new()
            .name("mue-store".into())
            .spawn(move || {
                let opened = open_writer(&worker_path);
                let (mut db, _lock) = match opened {
                    Ok(value) => value,
                    Err(error) => {
                        let _ = ready.send(Err(error));
                        return;
                    }
                };
                if ready.send(load(&db)).is_err() {
                    return;
                }
                while let Some(request) = receiver.blocking_recv() {
                    match request {
                        Request::Commit(commit, reply) => {
                            let _ = reply.send(commit_batch(&mut db, *commit));
                        }
                        Request::Events(after, limit, reply) => {
                            let _ = reply.send(events(&db, after, limit));
                        }
                    }
                }
            })
            .map_err(|_| Error::new("run_store", "could not start database worker"))?;
        let store = Self {
            path,
            sender: Some(sender),
            worker: Some(worker),
        };
        let loaded = started
            .await
            .map_err(|_| Error::new("run_store", "database worker stopped"))??;
        Ok((store, loaded))
    }

    pub fn path(&self) -> &Path {
        &self.path
    }

    pub async fn commit(&self, commit: Commit) -> Result<u64> {
        let (reply, result) = oneshot::channel();
        self.sender
            .as_ref()
            .ok_or_else(closed)?
            .send(Request::Commit(Box::new(commit), reply))
            .await
            .map_err(|_| closed())?;
        result.await.map_err(|_| closed())?
    }

    pub async fn events(&self, after: u64, limit: usize) -> Result<Vec<DomainEvent>> {
        let (reply, result) = oneshot::channel();
        self.sender
            .as_ref()
            .ok_or_else(closed)?
            .send(Request::Events(after, limit, reply))
            .await
            .map_err(|_| closed())?;
        result.await.map_err(|_| closed())?
    }

    /// Read-only inspection can coexist with the live supervisor.
    pub fn inspect(path: &Path) -> Result<Option<StoredRun>> {
        let db = Connection::open_with_flags(path, OpenFlags::SQLITE_OPEN_READ_ONLY)
            .map_err(db_error)?;
        check_schema(&db)?;
        load(&db)
    }

    pub fn summary(path: &Path) -> Result<Option<RunSummary>> {
        let db = Connection::open_with_flags(path, OpenFlags::SQLITE_OPEN_READ_ONLY)
            .map_err(db_error)?;
        check_schema(&db)?;
        summary(&db)
    }
}

impl Drop for RunStore {
    fn drop(&mut self) {
        self.sender.take();
        if let Some(worker) = self.worker.take() {
            let _ = worker.join();
        }
    }
}

fn closed() -> Error {
    Error::new("run_store", "database worker stopped")
}
fn db_error(error: rusqlite::Error) -> Error {
    Error::new("run_store", error.to_string())
}
fn sql_number(value: u64) -> Result<i64> {
    i64::try_from(value).map_err(|_| Error::new("run_limit", "database sequence exhausted"))
}
fn encode(value: &impl Serialize) -> Result<Vec<u8>> {
    let bytes = serde_json::to_vec(value)
        .map_err(|_| Error::new("run_encode", "could not encode run state"))?;
    if bytes.len() > MAX_CHECKPOINT {
        return Err(Error::new("run_limit", "record exceeds 16 MiB"));
    }
    Ok(bytes)
}
fn decode<T: serde::de::DeserializeOwned>(bytes: &[u8]) -> Result<T> {
    if bytes.len() > MAX_CHECKPOINT {
        return Err(Error::new("run_limit", "record exceeds 16 MiB"));
    }
    serde_json::from_slice(bytes).map_err(|_| Error::new("run_decode", "invalid run record"))
}

fn check_schema(db: &Connection) -> Result<u32> {
    let version = db
        .pragma_query_value(None, "user_version", |row| row.get::<_, u32>(0))
        .map_err(db_error)?;
    if version > SCHEMA {
        return Err(Error::new(
            "run_version",
            "unsupported run database version; left intact",
        ));
    }
    Ok(version)
}

fn open_writer(path: &Path) -> Result<(Connection, File)> {
    let parent = path
        .parent()
        .filter(|p| !p.as_os_str().is_empty())
        .unwrap_or(Path::new("."));
    std::fs::create_dir_all(parent).map_err(|e| crate::io_error("create run directory", e))?;
    let lock = OpenOptions::new()
        .create(true)
        .truncate(false)
        .read(true)
        .write(true)
        .open(path.with_extension("lock"))
        .map_err(|e| crate::io_error("open run lock", e))?;
    lock.try_lock()
        .map_err(|_| Error::new("run_busy", "another supervisor owns this run"))?;
    #[cfg(unix)]
    {
        use std::os::unix::fs::OpenOptionsExt;
        match OpenOptions::new()
            .create_new(true)
            .write(true)
            .mode(0o600)
            .open(path)
        {
            Ok(_) => {}
            Err(error) if error.kind() == std::io::ErrorKind::AlreadyExists => {}
            Err(error) => return Err(crate::io_error("create private run database", error)),
        }
    }
    let db = Connection::open(path).map_err(db_error)?;
    let version = check_schema(&db)?;
    db.execute_batch(
        "PRAGMA journal_mode=WAL; PRAGMA synchronous=FULL;
        PRAGMA foreign_keys=ON; PRAGMA max_page_count=65536;",
    )
    .map_err(db_error)?;
    if version == 0 {
        let tables: i64 = db.query_row(
            "SELECT COUNT(*) FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'",
            [], |row| row.get(0),
        ).map_err(db_error)?;
        if tables != 0 {
            return Err(Error::new(
                "run_version",
                "unrecognized database; left intact",
            ));
        }
        db.execute_batch("BEGIN IMMEDIATE;
            CREATE TABLE checkpoint (id INTEGER PRIMARY KEY CHECK(id=1), revision INTEGER NOT NULL, state BLOB NOT NULL, extension BLOB NOT NULL);
            CREATE TABLE agents (id TEXT PRIMARY KEY, snapshot BLOB NOT NULL);
            CREATE TABLE effects (id TEXT PRIMARY KEY, record BLOB NOT NULL);
            CREATE TABLE events (sequence INTEGER PRIMARY KEY, record BLOB NOT NULL);
            PRAGMA user_version=3;
            COMMIT;").map_err(db_error)?;
    }
    if matches!(version, 1 | 2) {
        db.execute_batch("BEGIN IMMEDIATE; PRAGMA user_version=3; COMMIT;")
            .map_err(db_error)?;
    }
    Ok((db, lock))
}

fn load(db: &Connection) -> Result<Option<StoredRun>> {
    let tx = db.unchecked_transaction().map_err(db_error)?;
    load_consistent(&tx)
}

fn load_consistent(db: &Connection) -> Result<Option<StoredRun>> {
    let Some(RunSummary {
        revision,
        state,
        extension,
    }) = summary(db)?
    else {
        return Ok(None);
    };
    load_details(db, revision, state, extension)
}

fn summary(db: &Connection) -> Result<Option<RunSummary>> {
    let row = db
        .query_row(
            "SELECT revision,state,extension FROM checkpoint WHERE id=1",
            [],
            |r| {
                Ok((
                    r.get::<_, i64>(0)?,
                    r.get::<_, Vec<u8>>(1)?,
                    r.get::<_, Vec<u8>>(2)?,
                ))
            },
        )
        .optional()
        .map_err(db_error)?;
    let Some((revision, state, extension)) = row else {
        return Ok(None);
    };
    let revision =
        u64::try_from(revision).map_err(|_| Error::new("run_snapshot", "negative revision"))?;
    let mut state: Supervisor = decode(&state)?;
    state.upgrade()?;
    Ok(Some(RunSummary {
        revision,
        state,
        extension: decode(&extension)?,
    }))
}

fn load_details(
    db: &Connection,
    revision: u64,
    state: Supervisor,
    extension: Value,
) -> Result<Option<StoredRun>> {
    let snapshots = db
        .prepare("SELECT id,snapshot FROM agents ORDER BY id")
        .map_err(db_error)?
        .query_map([], |r| Ok((r.get(0)?, r.get(1)?)))
        .map_err(db_error)?
        .collect::<std::result::Result<Vec<(String, Vec<u8>)>, _>>()
        .map_err(db_error)?;
    if snapshots.iter().map(|(_, s)| s.len()).sum::<usize>() > MAX_RESIDENT_HISTORY as usize {
        return Err(Error::new(
            "run_limit",
            "saved agent histories exceed aggregate limit",
        ));
    }
    let effects = db
        .prepare("SELECT record FROM effects ORDER BY id")
        .map_err(db_error)?
        .query_map([], |r| r.get::<_, Vec<u8>>(0))
        .map_err(db_error)?
        .map(|r| decode(&r.map_err(db_error)?))
        .collect::<Result<Vec<_>>>()?;
    Ok(Some(StoredRun {
        revision,
        state,
        snapshots,
        effects,
        extension,
    }))
}

fn commit_batch(db: &mut Connection, batch: Commit) -> Result<u64> {
    batch.state.validate()?;
    let tx = db.transaction().map_err(db_error)?;
    let previous: i64 = tx
        .query_row("SELECT revision FROM checkpoint WHERE id=1", [], |r| {
            r.get(0)
        })
        .optional()
        .map_err(db_error)?
        .unwrap_or(0);
    let previous =
        u64::try_from(previous).map_err(|_| Error::new("run_snapshot", "negative revision"))?;
    if previous != batch.expected_revision {
        return Err(Error::new(
            "stale_checkpoint",
            "control checkpoint revision changed",
        ));
    }
    let mut sequence: i64 = tx
        .query_row("SELECT COALESCE(MAX(sequence),0) FROM events", [], |row| {
            row.get(0)
        })
        .map_err(db_error)?;
    for event in &batch.events {
        sequence += 1;
        if sql_number(event.sequence)? != sequence {
            return Err(Error::new(
                "event_sequence",
                "event sequence is not contiguous",
            ));
        }
    }
    if sql_number(batch.state.sequence)? != sequence {
        return Err(Error::new(
            "event_sequence",
            "checkpoint and event sequence disagree",
        ));
    }
    let next = previous
        .checked_add(1)
        .ok_or_else(|| Error::new("run_limit", "revision exhausted"))?;
    tx.execute("INSERT INTO checkpoint VALUES(1,?1,?2,?3)
        ON CONFLICT(id) DO UPDATE SET revision=excluded.revision,state=excluded.state,extension=excluded.extension",
        params![sql_number(next)?, encode(&batch.state)?, encode(&batch.extension)?]).map_err(db_error)?;
    for (id, snapshot) in batch.snapshots {
        if snapshot.len() > MAX_CHECKPOINT || !batch.state.agents.contains_key(&id) {
            return Err(Error::new("run_snapshot", "invalid agent checkpoint"));
        }
        mue_core::Engine::restore(&snapshot)?;
        tx.execute("INSERT INTO agents VALUES(?1,?2) ON CONFLICT(id) DO UPDATE SET snapshot=excluded.snapshot",
            params![id, snapshot]).map_err(db_error)?;
    }
    let total: i64 = tx
        .query_row(
            "SELECT COALESCE(SUM(length(snapshot)),0) FROM agents",
            [],
            |r| r.get(0),
        )
        .map_err(db_error)?;
    if total > MAX_RESIDENT_HISTORY {
        return Err(Error::new(
            "run_limit",
            "aggregate agent history exceeds 64 MiB",
        ));
    }
    for effect in batch.effects {
        let previous = tx
            .query_row(
                "SELECT record FROM effects WHERE id=?1",
                [&effect.id],
                |r| r.get::<_, Vec<u8>>(0),
            )
            .optional()
            .map_err(db_error)?;
        if let Some(previous) = previous {
            let previous: EffectRecord = decode(&previous)?;
            if previous.owner != effect.owner
                || previous.generation != effect.generation
                || previous.request != effect.request
                || previous.idempotent != effect.idempotent
                || (previous.started && !effect.started)
                || (previous.state != EffectState::Pending
                    && (previous.state != effect.state || previous.result != effect.result))
            {
                return Err(Error::new(
                    "effect_conflict",
                    "effect identity or recorded outcome changed",
                ));
            }
        }
        tx.execute("INSERT INTO effects VALUES(?1,?2) ON CONFLICT(id) DO UPDATE SET record=excluded.record",
            params![effect.id, encode(&effect)?]).map_err(db_error)?;
    }
    for event in batch.events {
        tx.execute(
            "INSERT INTO events VALUES(?1,?2)",
            params![sql_number(event.sequence)?, encode(&event)?],
        )
        .map_err(db_error)?;
    }
    tx.commit().map_err(db_error)?;
    Ok(next)
}

fn events(db: &Connection, after: u64, limit: usize) -> Result<Vec<DomainEvent>> {
    db.prepare("SELECT record FROM events WHERE sequence>?1 ORDER BY sequence LIMIT ?2")
        .map_err(db_error)?
        .query_map(params![sql_number(after)?, limit.min(1024) as i64], |r| {
            r.get::<_, Vec<u8>>(0)
        })
        .map_err(db_error)?
        .map(|r| decode(&r.map_err(db_error)?))
        .collect()
}

#[cfg(test)]
mod tests {
    use super::*;
    use mue_control::{ROOT, RunLimits};
    use mue_core::{Engine, EngineConfig};
    use serde_json::json;
    use std::collections::BTreeSet;

    fn batch(state: &Supervisor, revision: u64) -> Commit {
        Commit {
            expected_revision: revision,
            state: state.clone(),
            snapshots: vec![],
            effects: vec![],
            events: if revision == 0 {
                state.events.clone()
            } else {
                vec![]
            },
            extension: Value::Null,
        }
    }

    #[tokio::test]
    async fn transaction_reopens_pending_effect_and_events_with_exclusive_ownership() {
        let dir = tempfile::tempdir().unwrap();
        let path = dir.path().join("run.sqlite");
        let (store, saved) = RunStore::open(&path).await.unwrap();
        assert!(saved.is_none());
        assert!(RunStore::open(&path).await.is_err());
        let state = Supervisor::new(
            "test".into(),
            "task".into(),
            BTreeSet::new(),
            true,
            RunLimits::default(),
        )
        .unwrap();
        let engine = Engine::new(
            EngineConfig {
                model: "test".into(),
                ..EngineConfig::default()
            },
            vec![],
        )
        .unwrap();
        let mut first = batch(&state, 0);
        first
            .snapshots
            .push((ROOT.into(), engine.snapshot().unwrap()));
        first.events = state.events.clone();
        first.effects.push(EffectRecord {
            id: "e1".into(),
            owner: ROOT.into(),
            generation: 1,
            state: EffectState::Pending,
            idempotent: false,
            started: false,
            request: json!({"op":"write"}),
            result: None,
        });
        assert_eq!(store.commit(first).await.unwrap(), 1);
        assert!(store.commit(batch(&state, 0)).await.is_err());
        assert_eq!(store.events(0, 10).await.unwrap().len(), 1);
        assert_eq!(RunStore::inspect(&path).unwrap().unwrap().revision, 1);
        drop(store);
        let (_store, saved) = RunStore::open(&path).await.unwrap();
        let saved = saved.unwrap();
        assert_eq!(saved.effects[0].state, EffectState::Pending);
        assert_eq!(saved.snapshots.len(), 1);
    }

    #[tokio::test]
    async fn completed_results_cannot_be_rewritten_and_failed_batch_is_atomic() {
        let dir = tempfile::tempdir().unwrap();
        let path = dir.path().join("run.sqlite");
        let (store, _) = RunStore::open(&path).await.unwrap();
        let state = Supervisor::new(
            "test".into(),
            "task".into(),
            BTreeSet::new(),
            false,
            RunLimits::default(),
        )
        .unwrap();
        let mut first = batch(&state, 0);
        let effect = EffectRecord {
            id: "e1".into(),
            owner: ROOT.into(),
            generation: 1,
            state: EffectState::Completed,
            idempotent: true,
            started: true,
            request: json!({}),
            result: Some(json!("original")),
        };
        first.effects.push(effect.clone());
        store.commit(first).await.unwrap();
        let mut next = batch(&state, 1);
        next.effects.push(EffectRecord {
            result: Some(json!("replacement")),
            ..effect
        });
        assert!(store.commit(next).await.is_err());
        let saved = RunStore::inspect(&path).unwrap().unwrap();
        assert_eq!(saved.revision, 1);
        assert_eq!(saved.effects[0].result, Some(json!("original")));
    }

    #[tokio::test]
    async fn legacy_database_migrates_without_assuming_pending_effects_are_unstarted() {
        let dir = tempfile::tempdir().unwrap();
        let path = dir.path().join("legacy.sqlite");
        let (store, _) = RunStore::open(&path).await.unwrap();
        let state = Supervisor::new(
            "legacy".into(),
            "Keep this goal.".into(),
            BTreeSet::new(),
            false,
            RunLimits::default(),
        )
        .unwrap();
        let mut first = batch(&state, 0);
        first.effects.push(EffectRecord {
            id: "effect".into(),
            owner: ROOT.into(),
            generation: 1,
            state: EffectState::Pending,
            idempotent: false,
            started: true,
            request: json!({"op":"write"}),
            result: None,
        });
        store.commit(first).await.unwrap();
        drop(store);
        let db = Connection::open(&path).unwrap();
        let mut old = serde_json::to_value(&state).unwrap();
        old["version"] = json!(1);
        old["agents"]["root"]
            .as_object_mut()
            .unwrap()
            .remove("user_mailbox");
        db.execute(
            "UPDATE checkpoint SET state=?1",
            params![serde_json::to_vec(&old).unwrap()],
        )
        .unwrap();
        let bytes: Vec<u8> = db
            .query_row("SELECT record FROM effects", [], |row| row.get(0))
            .unwrap();
        let mut effect: Value = serde_json::from_slice(&bytes).unwrap();
        effect.as_object_mut().unwrap().remove("started");
        db.execute(
            "UPDATE effects SET record=?1",
            params![serde_json::to_vec(&effect).unwrap()],
        )
        .unwrap();
        db.pragma_update(None, "user_version", 1).unwrap();
        drop(db);
        let (_store, saved) = RunStore::open(&path).await.unwrap();
        let saved = saved.unwrap();
        assert_eq!(saved.state.version, mue_control::CONTROL_VERSION);
        assert_eq!(saved.state.tasks["task-1"].prompt, "Keep this goal.");
        assert!(saved.effects[0].started);
        assert_eq!(saved.effects[0].state, EffectState::Pending);
    }
}
