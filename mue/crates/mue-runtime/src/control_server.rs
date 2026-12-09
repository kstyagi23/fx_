//! Authenticated loopback control. Connections and queues are bounded; watch
//! clients receive the latest complete view through notifications, never polls.
use mue_core::{Error, Result};
use serde::{Deserialize, Serialize};
use serde_json::{Value, json};
use std::{
    io::{Read, Write},
    net::SocketAddr,
    path::{Path, PathBuf},
    sync::Arc,
    time::Duration,
};
use tokio::{
    io::{AsyncBufReadExt, AsyncReadExt, AsyncWriteExt, BufReader},
    net::{TcpListener, TcpStream},
    sync::{Semaphore, mpsc, oneshot, watch},
    task::JoinHandle,
};
use tokio_util::sync::CancellationToken;

#[derive(Clone, Debug, Serialize, Deserialize)]
#[serde(tag = "command", rename_all = "snake_case", deny_unknown_fields)]
pub enum ControlCommand {
    Pause,
    Cancel,
    Swarm { enabled: bool },
    Message { text: String },
    Status,
    Watch,
}

#[derive(Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
struct Packet {
    token: String,
    request: ControlCommand,
}

#[derive(Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
struct Endpoint {
    version: u32,
    address: SocketAddr,
    token: String,
}

pub(crate) struct ControlMessage {
    pub command: ControlCommand,
    pub reply: oneshot::Sender<Result<Value>>,
}

pub struct ControlServer {
    endpoint: PathBuf,
    stop: CancellationToken,
    task: Option<JoinHandle<()>>,
    pub(crate) receiver: Option<mpsc::Receiver<ControlMessage>>,
    pub(crate) views: watch::Sender<Value>,
}

impl ControlServer {
    pub async fn open(run_path: &Path, initial: Value) -> Result<Self> {
        let listener = TcpListener::bind(("127.0.0.1", 0))
            .await
            .map_err(|e| crate::io_error("bind local control socket", e))?;
        let mut random = [0u8; 32];
        getrandom::getrandom(&mut random)
            .map_err(|_| Error::new("control_random", "OS randomness unavailable"))?;
        let token = random
            .iter()
            .map(|b| format!("{b:02x}"))
            .collect::<String>();
        let endpoint = endpoint_path(run_path);
        let record = Endpoint {
            version: 1,
            address: listener
                .local_addr()
                .map_err(|e| crate::io_error("read local address", e))?,
            token: token.clone(),
        };
        write_private(
            &endpoint,
            &serde_json::to_vec(&record)
                .map_err(|_| Error::new("control_encode", "invalid endpoint"))?,
        )?;
        let stop = CancellationToken::new();
        let shutdown = stop.clone();
        let (sender, receiver) = mpsc::channel(16);
        let (views, view_receiver) = watch::channel(initial);
        let task = tokio::spawn(async move {
            let connections = Arc::new(Semaphore::new(16));
            let watchers = Arc::new(Semaphore::new(4));
            let mut clients = tokio::task::JoinSet::new();
            loop {
                tokio::select! {
                    biased;
                    _ = shutdown.cancelled() => break,
                    Some(_) = clients.join_next(), if !clients.is_empty() => {},
                    accepted = listener.accept() => {
                        let Ok((stream,_)) = accepted else { break };
                        let Ok(permit) = connections.clone().try_acquire_owned() else { drop(stream); continue };
                        let token = token.clone();
                        let sender = sender.clone();
                        let view = view_receiver.clone();
                        let stop = shutdown.clone();
                        let watchers = watchers.clone();
                        clients.spawn(async move {
                            let _permit = permit;
                            let _ = connection(stream,&token,sender,view,stop,watchers).await;
                        });
                    }
                }
            }
            shutdown.cancel();
            let drain = async { while clients.join_next().await.is_some() {} };
            let _ = tokio::time::timeout(Duration::from_secs(5), drain).await;
        });
        Ok(Self {
            endpoint,
            stop,
            task: Some(task),
            receiver: Some(receiver),
            views,
        })
    }

    pub async fn close(&mut self) {
        self.stop.cancel();
        if let Some(task) = self.task.take() {
            let _ = task.await;
        }
        let _ = std::fs::remove_file(&self.endpoint);
    }
}

impl Drop for ControlServer {
    fn drop(&mut self) {
        self.stop.cancel();
        let _ = std::fs::remove_file(&self.endpoint);
    }
}

async fn connection(
    stream: TcpStream,
    token: &str,
    sender: mpsc::Sender<ControlMessage>,
    mut view: watch::Receiver<Value>,
    stop: CancellationToken,
    watchers: Arc<Semaphore>,
) -> Result<()> {
    let mut reader = BufReader::new(stream);
    let line = tokio::time::timeout(Duration::from_secs(10), read_frame(&mut reader))
        .await
        .map_err(|_| Error::new("control_timeout", "control request timed out"))??;
    let packet: Packet = serde_json::from_slice(&line)
        .map_err(|_| Error::new("control_input", "invalid control request"))?;
    if packet.token != token {
        return Err(Error::new("control_auth", "invalid local control token"));
    }
    if matches!(packet.request, ControlCommand::Watch) {
        let _permit = watchers
            .try_acquire_owned()
            .map_err(|_| Error::new("control_busy", "watcher limit reached"))?;
        loop {
            let current = view.borrow_and_update().clone();
            write_frame(reader.get_mut(), &current).await?;
            if current["terminal"] == true || current["status"] == "paused" {
                break;
            }
            tokio::select! {
                _ = stop.cancelled() => {
                    let current = view.borrow().clone();
                    write_frame(reader.get_mut(),&current).await?;
                    break;
                }
                result = view.changed() => { if result.is_err() { break; } }
            }
        }
    } else if matches!(packet.request, ControlCommand::Status) {
        let current = view.borrow().clone();
        write_frame(reader.get_mut(), &json!({"ok":true,"value":current})).await?;
    } else {
        let (reply, result) = oneshot::channel();
        sender
            .try_send(ControlMessage {
                command: packet.request,
                reply,
            })
            .map_err(|_| Error::new("control_busy", "control queue is full or closed"))?;
        let response = tokio::select! {
            biased;
            result = result => result.map_err(|_|Error::new("control_closed","supervisor stopped"))?,
            _ = stop.cancelled() => Err(Error::new("control_closed","supervisor stopped")),
        };
        let value = match response {
            Ok(value) => json!({"ok":true,"value":value}),
            Err(error) => json!({"ok":false,"error":error}),
        };
        write_frame(reader.get_mut(), &value).await?;
    }
    Ok(())
}

async fn read_frame(reader: &mut BufReader<TcpStream>) -> Result<Vec<u8>> {
    let mut bytes = Vec::new();
    let mut bounded = reader.take(1024 * 1024 + 1);
    bounded
        .read_until(b'\n', &mut bytes)
        .await
        .map_err(|e| crate::io_error("read control frame", e))?;
    if bytes.is_empty() || bytes.len() > 1024 * 1024 || bytes.last() != Some(&b'\n') {
        return Err(Error::new(
            "control_frame",
            "empty, incomplete or oversized control frame",
        ));
    }
    Ok(bytes)
}

async fn write_frame(stream: &mut TcpStream, value: &Value) -> Result<()> {
    let mut bytes = serde_json::to_vec(value)
        .map_err(|_| Error::new("control_encode", "invalid control response"))?;
    if bytes.len() > 1024 * 1024 {
        return Err(Error::new(
            "control_frame",
            "control response exceeds 1 MiB",
        ));
    }
    bytes.push(b'\n');
    tokio::time::timeout(Duration::from_secs(3), stream.write_all(&bytes))
        .await
        .map_err(|_| Error::new("control_timeout", "control client is not reading"))?
        .map_err(|e| crate::io_error("write control frame", e))
}

pub async fn control_request(path: &Path, request: ControlCommand) -> Result<Value> {
    tokio::time::timeout(Duration::from_secs(30), async {
        let mut reader = connect(path, request).await?;
        let bytes = read_frame(&mut reader).await?;
        let response: Value = serde_json::from_slice(&bytes)
            .map_err(|_| Error::new("control_response", "invalid control response"))?;
        if response["ok"] != true {
            return Err(Error::new(
                "control_rejected",
                response["error"].to_string(),
            ));
        }
        Ok(response["value"].clone())
    })
    .await
    .map_err(|_| {
        Error::new(
            "control_timeout",
            "supervisor did not acknowledge the command",
        )
    })?
}

pub async fn watch_run(
    path: &Path,
    cancel: CancellationToken,
    emit: &mut (dyn FnMut(Value) + Send),
) -> Result<()> {
    let mut reader = connect(path, ControlCommand::Watch).await?;
    loop {
        let bytes = tokio::select! {
            _=cancel.cancelled()=>return Ok(()),
            frame=read_frame(&mut reader)=>frame?,
        };
        let value: Value = serde_json::from_slice(&bytes)
            .map_err(|_| Error::new("control_response", "invalid watch view"))?;
        let done = value["terminal"] == true || value["status"] == "paused";
        emit(value);
        if done {
            return Ok(());
        }
    }
}

async fn connect(path: &Path, request: ControlCommand) -> Result<BufReader<TcpStream>> {
    let mut bytes = Vec::new();
    FileRead::read(&endpoint_path(path), &mut bytes)?;
    let endpoint: Endpoint = serde_json::from_slice(&bytes)
        .map_err(|_| Error::new("control_endpoint", "invalid local endpoint"))?;
    if endpoint.version != 1 || !endpoint.address.ip().is_loopback() {
        return Err(Error::new(
            "control_endpoint",
            "only version-1 loopback endpoints are supported",
        ));
    }
    let mut stream = TcpStream::connect(endpoint.address)
        .await
        .map_err(|e| crate::io_error("connect to live supervisor", e))?;
    let packet = serde_json::to_value(Packet {
        token: endpoint.token,
        request,
    })
    .map_err(|_| Error::new("control_encode", "invalid control packet"))?;
    write_frame(&mut stream, &packet).await?;
    Ok(BufReader::new(stream))
}

fn endpoint_path(path: &Path) -> PathBuf {
    path.with_extension("control")
}

fn write_private(path: &Path, bytes: &[u8]) -> Result<()> {
    let parent = path
        .parent()
        .filter(|p| !p.as_os_str().is_empty())
        .unwrap_or(Path::new("."));
    std::fs::create_dir_all(parent).map_err(|e| crate::io_error("create endpoint directory", e))?;
    let mut file = tempfile::NamedTempFile::new_in(parent)
        .map_err(|e| crate::io_error("create private endpoint", e))?;
    file.write_all(bytes)
        .and_then(|_| file.as_file().sync_all())
        .map_err(|e| crate::io_error("save control endpoint", e))?;
    file.persist(path)
        .map_err(|e| crate::io_error("publish control endpoint", e.error))?;
    Ok(())
}

struct FileRead;
impl FileRead {
    fn read(path: &Path, bytes: &mut Vec<u8>) -> Result<()> {
        std::fs::File::open(path)
            .map_err(|_| {
                Error::new(
                    "control_offline",
                    "no live supervisor endpoint; inspect or resume the saved run",
                )
            })?
            .take(4097)
            .read_to_end(bytes)
            .map_err(|e| crate::io_error("read local endpoint", e))?;
        if bytes.len() > 4096 {
            return Err(Error::new(
                "control_endpoint",
                "endpoint file exceeds its limit",
            ));
        }
        Ok(())
    }
}
