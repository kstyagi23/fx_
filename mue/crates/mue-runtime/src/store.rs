use crate::io_error;
use mue_core::{Engine, Error, Result};
use std::{
    fs::{self, File, OpenOptions},
    io::{Read, Write},
    path::{Path, PathBuf},
};

const MAX_SNAPSHOT_BYTES: u64 = 16 * 1024 * 1024;

pub struct SessionStore {
    path: PathBuf,
    _lock: File,
}

impl SessionStore {
    pub fn open(path: &Path) -> Result<Self> {
        let parent = path
            .parent()
            .filter(|p| !p.as_os_str().is_empty())
            .unwrap_or(Path::new("."));
        fs::create_dir_all(parent).map_err(|error| io_error("create session directory", error))?;
        let lock_path = path.with_extension("lock");
        let lock = OpenOptions::new()
            .create(true)
            .truncate(false)
            .read(true)
            .write(true)
            .open(&lock_path)
            .map_err(|error| io_error("open session lock", error))?;
        lock.try_lock()
            .map_err(|_| Error::new("session_busy", "another process owns this session"))?;
        Ok(Self {
            path: path.to_owned(),
            _lock: lock,
        })
    }

    pub fn load(&self) -> Result<Option<Engine>> {
        let file = match File::open(&self.path) {
            Ok(file) => file,
            Err(error) if error.kind() == std::io::ErrorKind::NotFound => return Ok(None),
            Err(error) => return Err(io_error("open session", error)),
        };
        let mut bytes = Vec::new();
        file.take(MAX_SNAPSHOT_BYTES + 1)
            .read_to_end(&mut bytes)
            .map_err(|error| io_error("read session", error))?;
        if bytes.len() as u64 > MAX_SNAPSHOT_BYTES {
            return Err(Error::new(
                "snapshot_limit",
                "saved session exceeds its byte limit",
            ));
        }
        Engine::restore(&bytes).map(Some)
    }

    pub fn save(&self, engine: &Engine) -> Result<()> {
        atomic_write(&self.path, &engine.snapshot()?)
    }

    pub fn path(&self) -> &Path {
        &self.path
    }
}

pub(crate) fn atomic_write(path: &Path, bytes: &[u8]) -> Result<()> {
    let parent = path
        .parent()
        .filter(|p| !p.as_os_str().is_empty())
        .unwrap_or(Path::new("."));
    let mut temporary = tempfile::NamedTempFile::new_in(parent)
        .map_err(|error| io_error("create temporary file", error))?;
    match fs::metadata(path) {
        Ok(metadata) => temporary
            .as_file()
            .set_permissions(metadata.permissions())
            .map_err(|error| io_error("preserve file permissions", error))?,
        Err(error) if error.kind() == std::io::ErrorKind::NotFound => {}
        Err(error) => return Err(io_error("read existing file permissions", error)),
    }
    temporary
        .write_all(bytes)
        .map_err(|error| io_error("write temporary file", error))?;
    temporary
        .as_file()
        .sync_all()
        .map_err(|error| io_error("sync temporary file", error))?;
    temporary
        .persist(path)
        .map_err(|error| io_error("atomically replace file", error.error))?;
    #[cfg(unix)]
    File::open(parent)
        .and_then(|file| file.sync_all())
        .map_err(|error| io_error("sync parent directory", error))?;
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;
    use mue_core::{EngineConfig, Limits};

    #[test]
    fn exclusive_session_lock_releases_with_its_owner() {
        let dir = tempfile::tempdir().unwrap();
        let path = dir.path().join("session.json");
        let store = SessionStore::open(&path).unwrap();
        assert!(SessionStore::open(&path).is_err());
        let engine = Engine::new(
            EngineConfig {
                model: "test".into(),
                instructions: String::new(),
                limits: Limits::default(),
                ..EngineConfig::default()
            },
            vec![],
        )
        .unwrap();
        store.save(&engine).unwrap();
        assert!(store.load().unwrap().is_some());
        drop(store);
        assert!(SessionStore::open(&path).is_ok());
    }

    #[test]
    fn malformed_sessions_are_preserved() {
        let dir = tempfile::tempdir().unwrap();
        let path = dir.path().join("session.json");
        fs::write(&path, b"not-json").unwrap();
        let store = SessionStore::open(&path).unwrap();
        assert!(store.load().is_err());
        assert_eq!(fs::read(&path).unwrap(), b"not-json");
    }

    #[cfg(unix)]
    #[test]
    fn atomic_replacement_preserves_executable_permissions() {
        use std::os::unix::fs::PermissionsExt;
        let dir = tempfile::tempdir().unwrap();
        let path = dir.path().join("executable");
        fs::write(&path, b"before").unwrap();
        fs::set_permissions(&path, fs::Permissions::from_mode(0o750)).unwrap();
        atomic_write(&path, b"after").unwrap();
        assert_eq!(
            fs::metadata(&path).unwrap().permissions().mode() & 0o777,
            0o750
        );
    }
}
