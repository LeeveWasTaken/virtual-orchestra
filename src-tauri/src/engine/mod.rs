// The Python engine as a sidecar: `python music/vo.py serve`, started once and kept.
//
// It speaks JSON-RPC 2.0 over its stdio, one object per line (music/vo.py: cmd_serve):
//   run {args}    one `vo` command in its own process; its log lines come back as `progress` notifications and
//                 its --json result as the reply
//   cancel {id}   kills that job's process tree; the job's reply is then the error -32800
//   ping
// Here: one reader thread per engine process hands replies to whoever waits for them and forwards progress to the
// front end; when the process ends without being asked to, everyone waiting gets an error and a new one is started.
//
// Events to the front end:
//   engine:progress {job, line}
//   engine:state    {state: "running" | "exited" | "failed", pid, restarts, code, error}
//   engine:log      {line}        the server's own stderr (a traceback, should it ever print one)
use std::collections::{HashMap, VecDeque};
use std::io::{BufRead, BufReader, Read, Write};
use std::process::{Child, ChildStdin, Command, Stdio};
use std::sync::atomic::{AtomicU64, Ordering};
use std::sync::{Arc, Mutex};
use std::time::{Duration, Instant};

use serde::Serialize;
use serde_json::{json, Value};
use tokio::sync::oneshot;

use crate::settings::EngineSettings;

mod job;
use job::ProcessGroup;

/// `vo serve`'s code for a job that was cancelled (the front end sees it as the rejection's `code`).
#[cfg_attr(not(test), allow(dead_code))]
pub const CANCELLED: i64 = -32800;
/// The engine process ended before it answered.
pub const ENGINE_GONE: i64 = -32000;
/// The engine cannot be started (no Python, no engine folder).
pub const NO_ENGINE: i64 = -32001;
/// No answer in time.
pub const TIMEOUT: i64 = -32002;
const INVALID_PARAMS: i64 = -32602;

const ANSWER_IN: Duration = Duration::from_secs(10);
/// More exits than this within a minute and the shell stops restarting until it is asked for something.
const MAX_DEATHS: usize = 5;

#[derive(Debug, Clone, Serialize)]
pub struct RpcError {
    pub code: i64,
    pub message: String,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub data: Option<Value>,
}

impl RpcError {
    fn new(code: i64, message: impl Into<String>) -> Self {
        RpcError { code, message: message.into(), data: None }
    }
}

type Reply = Result<Value, RpcError>;
/// How events leave the engine (the Tauri app's emit; a list in the tests).
pub type Emit = Arc<dyn Fn(&str, Value) + Send + Sync>;

#[derive(Debug, Clone, Serialize)]
#[serde(rename_all = "camelCase")]
pub struct JobStatus {
    pub job: String,
    pub args: Vec<String>,
    pub seconds: f64,
}

#[derive(Debug, Clone, Serialize)]
#[serde(rename_all = "camelCase")]
pub struct Status {
    pub running: bool,
    pub pid: Option<u32>,
    /// How often the engine was started again after it ended by itself.
    pub restarts: u64,
    /// Live processes in the engine's job object (Windows; null elsewhere). Idle it is 2: the server and the
    /// console host Windows gives it. More than that while a job runs; the same again once a cancel is through.
    pub processes: Option<u32>,
    pub jobs: Vec<JobStatus>,
    pub last_error: Option<String>,
}

#[derive(Debug, Clone, Serialize)]
pub struct Pong {
    pub pong: bool,
    /// The round trip through the engine's stdio.
    pub ms: f64,
    #[serde(flatten)]
    pub status: Status,
}

struct Proc {
    pid: u32,
    generation: u64,
    stdin: ChildStdin,
    child: Arc<Mutex<Child>>,
    group: Option<ProcessGroup>,
}

struct Job {
    name: String,
    args: Vec<String>,
    started: Instant,
}

#[derive(Default)]
struct State {
    proc: Option<Proc>,
    generation: u64, // how many engine processes were started
    stopping: bool,
    deaths: Vec<Instant>,
    last_error: Option<String>,
    pending: HashMap<u64, oneshot::Sender<Reply>>,
    jobs: HashMap<u64, Job>, // by request id
    stderr: VecDeque<String>,
}

struct Inner {
    cfg: EngineSettings,
    emit: Emit,
    next_id: AtomicU64,
    state: Mutex<State>,
}

#[derive(Clone)]
pub struct Engine {
    inner: Arc<Inner>,
}

fn read_lines(source: impl Read, mut each: impl FnMut(&str)) {
    let mut reader = BufReader::new(source);
    let mut buf = Vec::new();
    loop {
        buf.clear();
        match reader.read_until(b'\n', &mut buf) {
            Ok(0) | Err(_) => break,
            Ok(_) => each(String::from_utf8_lossy(&buf).trim_end_matches(['\r', '\n'])),
        }
    }
}

impl Inner {
    /// Start an engine process. The caller holds the state.
    fn spawn(self: &Arc<Self>, st: &mut State) -> Result<(), RpcError> {
        let result = self.spawn_process(st);
        if let Err(e) = &result {
            st.last_error = Some(e.message.clone());
            (self.emit)("engine:state", json!({ "state": "failed", "pid": null, "restarts": st.generation.saturating_sub(1), "error": e.message }));
        }
        result
    }

    fn spawn_process(self: &Arc<Self>, st: &mut State) -> Result<(), RpcError> {
        let cfg = &self.cfg;
        let root = cfg.root.as_ref().ok_or_else(|| RpcError::new(NO_ENGINE, "no engine folder is set (VO_ENGINE_ROOT, or engine.root in settings.json)"))?;
        let script = root.join("music").join("vo.py");
        if !script.is_file() {
            return Err(RpcError::new(NO_ENGINE, format!("no engine at {}", script.display())));
        }
        // both caches must be writable folders: an installed engine's own folder is not
        for dir in [&cfg.music_cache_dir, &cfg.numba_cache_dir] {
            std::fs::create_dir_all(dir).map_err(|e| RpcError::new(NO_ENGINE, format!("the engine's cache folder {}: {e}", dir.display())))?;
        }
        let mut cmd = Command::new(&cfg.python);
        cmd.arg(&script)
            .arg("serve")
            .current_dir(root)
            // every line at once (a pipe is block-buffered otherwise), and as UTF-8: the server decodes its jobs'
            // output as UTF-8, which a job would otherwise write in the system code page
            .env("PYTHONUNBUFFERED", "1")
            .env("PYTHONIOENCODING", "utf-8")
            .env("MUSIC_CACHE_DIR", &cfg.music_cache_dir)
            .env("NUMBA_CACHE_DIR", &cfg.numba_cache_dir)
            .stdin(Stdio::piped())
            .stdout(Stdio::piped())
            .stderr(Stdio::piped());
        #[cfg(windows)]
        {
            use std::os::windows::process::CommandExt;
            cmd.creation_flags(0x0800_0000); // CREATE_NO_WINDOW: no console window for the engine or its jobs
        }
        let mut child = cmd
            .spawn()
            .map_err(|e| RpcError::new(NO_ENGINE, format!("cannot start the engine ({} {} serve): {e}", cfg.python, script.display())))?;
        // the server starts processes only when asked to, so nothing can escape between its start and this
        let group = match ProcessGroup::new().and_then(|g| g.add(&child).map(|_| g)) {
            Ok(g) => Some(g),
            Err(e) => {
                (self.emit)("engine:log", json!({ "line": format!("no job object for the engine ({e}): a killed engine may leave its jobs running") }));
                None
            }
        };
        let (stdin, stdout, stderr) = (child.stdin.take().unwrap(), child.stdout.take().unwrap(), child.stderr.take().unwrap());
        st.generation += 1;
        let generation = st.generation;
        let pid = child.id();
        st.proc = Some(Proc { pid, generation, stdin, child: Arc::new(Mutex::new(child)), group });
        st.last_error = None;
        st.stderr.clear();

        let me = self.clone();
        std::thread::Builder::new()
            .name("engine-out".into())
            .spawn(move || {
                read_lines(stdout, |line| me.on_line(generation, line));
                me.on_exit(generation);
            })
            .expect("a thread for the engine's replies");
        let me = self.clone();
        std::thread::Builder::new()
            .name("engine-err".into())
            .spawn(move || {
                read_lines(stderr, |line| {
                    {
                        let mut st = me.state.lock().unwrap();
                        if st.generation == generation {
                            if st.stderr.len() >= 20 {
                                st.stderr.pop_front();
                            }
                            st.stderr.push_back(line.to_string());
                        }
                    }
                    (me.emit)("engine:log", json!({ "line": line }));
                })
            })
            .expect("a thread for the engine's stderr");
        (self.emit)("engine:state", json!({ "state": "running", "pid": pid, "restarts": generation - 1 }));
        Ok(())
    }

    /// One line from the engine: a progress notification or the reply to a request.
    fn on_line(&self, generation: u64, line: &str) {
        let Ok(msg) = serde_json::from_str::<Value>(line) else {
            (self.emit)("engine:log", json!({ "line": line }));
            return;
        };
        if msg.get("method").and_then(Value::as_str) == Some("progress") {
            let id = msg["params"]["id"].as_u64();
            let job = id.and_then(|id| self.state.lock().unwrap().jobs.get(&id).map(|j| j.name.clone()));
            (self.emit)("engine:progress", json!({ "job": job, "line": msg["params"]["line"] }));
            return;
        }
        let Some(id) = msg.get("id").and_then(Value::as_u64) else {
            return;
        };
        let waiting = {
            let mut st = self.state.lock().unwrap();
            if st.generation != generation {
                return;
            }
            st.jobs.remove(&id);
            st.pending.remove(&id)
        };
        let reply = match msg.get("error") {
            Some(e) if !e.is_null() => Err(RpcError {
                code: e["code"].as_i64().unwrap_or(-32603),
                message: e["message"].as_str().unwrap_or("engine error").to_string(),
                data: e.get("data").cloned(),
            }),
            _ => Ok(msg.get("result").cloned().unwrap_or(Value::Null)),
        };
        if let Some(tx) = waiting {
            let _ = tx.send(reply);
        }
    }

    /// The engine's stdout closed: it ended. Unless the shell asked for that, tell everyone who waits and start
    /// a new one.
    fn on_exit(self: &Arc<Self>, generation: u64) {
        let (proc, waiting, tail) = {
            let mut st = self.state.lock().unwrap();
            match &st.proc {
                Some(p) if p.generation == generation => {}
                _ => return, // shutdown took it
            }
            st.jobs.clear();
            let waiting: Vec<_> = st.pending.drain().map(|(_, tx)| tx).collect();
            let tail = st.stderr.iter().cloned().collect::<Vec<_>>().join("\n");
            (st.proc.take().unwrap(), waiting, tail)
        };
        // what its jobs left running would go on rendering for nobody
        if let Some(group) = &proc.group {
            group.kill();
        }
        let code = proc.child.lock().unwrap().wait().ok().and_then(|s| s.code());
        let message = match code {
            Some(c) => format!("the engine process ended (exit code {c})"),
            None => "the engine process ended".to_string(),
        };
        for tx in waiting {
            let _ = tx.send(Err(RpcError { code: ENGINE_GONE, message: message.clone(), data: (!tail.is_empty()).then(|| json!(tail)) }));
        }
        let pid = proc.pid;
        drop(proc);
        (self.emit)("engine:state", json!({ "state": "exited", "pid": pid, "restarts": generation - 1, "code": code, "error": tail }));

        // again, a little later each time; an engine that cannot stay up is left alone until someone needs it
        let wait = {
            let mut st = self.state.lock().unwrap();
            if st.stopping {
                return;
            }
            let now = Instant::now();
            st.deaths.retain(|t| now.duration_since(*t) < Duration::from_secs(60));
            st.deaths.push(now);
            if st.deaths.len() > MAX_DEATHS {
                let error = format!("the engine ended {} times within a minute; it starts again with the next request", st.deaths.len());
                st.last_error = Some(error.clone());
                (self.emit)("engine:state", json!({ "state": "failed", "pid": null, "restarts": generation - 1, "error": error }));
                return;
            }
            Duration::from_millis(100 << st.deaths.len().min(6))
        };
        std::thread::sleep(wait);
        let mut st = self.state.lock().unwrap();
        if !st.stopping && st.proc.is_none() {
            let _ = self.spawn(&mut st);
        }
    }

    fn request(self: &Arc<Self>, method: &str, params: Value, job: Option<Job>) -> Result<(u64, oneshot::Receiver<Reply>), RpcError> {
        let mut st = self.state.lock().unwrap();
        if st.stopping {
            return Err(RpcError::new(NO_ENGINE, "the shell is closing"));
        }
        if let Some(j) = &job {
            if st.jobs.values().any(|other| other.name == j.name) {
                return Err(RpcError::new(INVALID_PARAMS, format!("a job named {} is running", j.name)));
            }
        }
        if st.proc.is_none() {
            self.spawn(&mut st)?;
        }
        let id = self.next_id.fetch_add(1, Ordering::Relaxed);
        let mut line = json!({ "jsonrpc": "2.0", "id": id, "method": method, "params": params }).to_string();
        line.push('\n');
        let (tx, rx) = oneshot::channel();
        st.pending.insert(id, tx);
        if let Some(j) = job {
            st.jobs.insert(id, j);
        }
        let stdin = &mut st.proc.as_mut().unwrap().stdin;
        if let Err(e) = stdin.write_all(line.as_bytes()).and_then(|_| stdin.flush()) {
            st.pending.remove(&id);
            st.jobs.remove(&id);
            return Err(RpcError::new(ENGINE_GONE, format!("the engine takes no requests: {e}")));
        }
        Ok((id, rx))
    }

    fn status(&self) -> Status {
        let st = self.state.lock().unwrap();
        let mut jobs: Vec<JobStatus> = st.jobs.values().map(|j| JobStatus { job: j.name.clone(), args: j.args.clone(), seconds: j.started.elapsed().as_secs_f64() }).collect();
        jobs.sort_by(|a, b| b.seconds.total_cmp(&a.seconds));
        Status {
            running: st.proc.is_some(),
            pid: st.proc.as_ref().map(|p| p.pid),
            restarts: st.generation.saturating_sub(1),
            processes: st.proc.as_ref().and_then(|p| p.group.as_ref()).and_then(ProcessGroup::count),
            jobs,
            last_error: st.last_error.clone(),
        }
    }
}

impl Engine {
    pub fn new(cfg: EngineSettings, emit: Emit) -> Self {
        Engine { inner: Arc::new(Inner { cfg, emit, next_id: AtomicU64::new(1), state: Mutex::new(State::default()) }) }
    }

    /// Start the engine now, so the first request does not wait for Python. A failure is reported as an
    /// `engine:state` event and by the next request; the window opens either way.
    pub fn start(&self) {
        let mut st = self.inner.state.lock().unwrap();
        if st.proc.is_none() && !st.stopping {
            let _ = self.inner.spawn(&mut st);
        }
    }

    pub fn status(&self) -> Status {
        self.inner.status()
    }

    async fn answer(&self, id: u64, rx: oneshot::Receiver<Reply>) -> Reply {
        match tokio::time::timeout(ANSWER_IN, rx).await {
            Ok(Ok(reply)) => reply,
            Ok(Err(_)) => Err(RpcError::new(ENGINE_GONE, "the engine process ended")),
            Err(_) => {
                self.inner.state.lock().unwrap().pending.remove(&id);
                Err(RpcError::new(TIMEOUT, format!("the engine did not answer within {} s", ANSWER_IN.as_secs())))
            }
        }
    }

    pub async fn ping(&self) -> Result<Pong, RpcError> {
        let t0 = Instant::now();
        let (id, rx) = self.inner.request("ping", json!({}), None)?;
        self.answer(id, rx).await?;
        Ok(Pong { pong: true, ms: t0.elapsed().as_secs_f64() * 1000.0, status: self.status() })
    }

    /// Run one `vo` command (`["build", "lemon-street", "--app"]`) and wait for its --json result. Its log lines
    /// arrive as `engine:progress` events under the job's name, which is also what `cancel` takes.
    pub async fn run(&self, args: Vec<String>, job: Option<String>) -> Reply {
        if args.is_empty() || args[0] == "serve" {
            return Err(RpcError::new(INVALID_PARAMS, "args: a vo command, like [\"pieces\"]"));
        }
        let name = job.unwrap_or_else(|| format!("job-{}", self.inner.next_id.fetch_add(1, Ordering::Relaxed)));
        let params = json!({ "args": args });
        let (_, rx) = self.inner.request("run", params, Some(Job { name, args, started: Instant::now() }))?;
        rx.await.unwrap_or_else(|_| Err(RpcError::new(ENGINE_GONE, "the engine process ended")))
    }

    /// Cancel a running job by its name: the engine kills its process tree. False when no such job runs.
    pub async fn cancel(&self, job: &str) -> Result<bool, RpcError> {
        let id = self.inner.state.lock().unwrap().jobs.iter().find(|(_, j)| j.name == job).map(|(id, _)| *id);
        let Some(target) = id else {
            return Ok(false);
        };
        let (id, rx) = self.inner.request("cancel", json!({ "id": target }), None)?;
        Ok(self.answer(id, rx).await?["cancelled"].as_bool().unwrap_or(false))
    }

    /// The window is gone: end the engine and everything it started. Closing its stdin is the polite way (the
    /// server cancels its jobs and leaves); the job object ends whatever is still there.
    pub fn shutdown(&self) {
        let (proc, waiting) = {
            let mut st = self.inner.state.lock().unwrap();
            st.stopping = true;
            st.jobs.clear();
            let waiting: Vec<_> = st.pending.drain().map(|(_, tx)| tx).collect();
            (st.proc.take(), waiting)
        };
        for tx in waiting {
            let _ = tx.send(Err(RpcError::new(ENGINE_GONE, "the shell is closing")));
        }
        let Some(Proc { stdin, child, group, .. }) = proc else {
            return;
        };
        drop(stdin);
        let deadline = Instant::now() + Duration::from_secs(2);
        loop {
            match child.lock().unwrap().try_wait() {
                Ok(Some(_)) => break,
                Ok(None) if Instant::now() < deadline => std::thread::sleep(Duration::from_millis(15)),
                _ => {
                    let _ = child.lock().unwrap().kill();
                    break;
                }
            }
        }
        if let Some(group) = &group {
            group.kill();
        }
        let _ = child.lock().unwrap().wait();
    }
}

// The real engine, started from this checkout with the Python on the PATH (`cargo test` skips these with a note
// when one of the two is missing).
#[cfg(test)]
mod tests {
    use super::*;
    use crate::settings;

    type Events = Arc<Mutex<Vec<(String, Value)>>>;

    /// The test's cache folders, removed when it ends.
    struct Caches(std::path::PathBuf);

    impl Drop for Caches {
        fn drop(&mut self) {
            let _ = std::fs::remove_dir_all(&self.0);
        }
    }

    fn engine(name: &str) -> Option<(Engine, Events, Caches)> {
        let Some(root) = settings::checkout() else {
            eprintln!("skipped: no checkout around this crate");
            return None;
        };
        if Command::new("python").arg("--version").output().is_err() {
            eprintln!("skipped: no python on the PATH");
            return None;
        }
        let caches = std::env::temp_dir().join(format!("vo-shell-engine-{}-{name}", std::process::id()));
        let cfg = EngineSettings { python: "python".into(), root: Some(root), music_cache_dir: caches.join("cache"), numba_cache_dir: caches.join("numba") };
        let events: Events = Arc::default();
        let sink = events.clone();
        Some((Engine::new(cfg, Arc::new(move |name, payload| sink.lock().unwrap().push((name.to_string(), payload)))), events, Caches(caches)))
    }

    fn rt() -> tokio::runtime::Runtime {
        tokio::runtime::Builder::new_current_thread().enable_time().build().unwrap()
    }

    fn states(events: &Events) -> Vec<String> {
        events.lock().unwrap().iter().filter(|(n, _)| n == "engine:state").map(|(_, p)| p["state"].as_str().unwrap_or("").to_string()).collect()
    }

    fn alive(pid: u32) -> bool {
        if cfg!(windows) {
            let out = Command::new("tasklist").args(["/FI", &format!("PID eq {pid}"), "/NH", "/FO", "CSV"]).output().unwrap();
            String::from_utf8_lossy(&out.stdout).contains(&format!("\"{pid}\""))
        } else {
            Command::new("kill").args(["-0", &pid.to_string()]).status().map(|s| s.success()).unwrap_or(false)
        }
    }

    fn kill(pid: u32) {
        if cfg!(windows) {
            Command::new("taskkill").args(["/F", "/PID", &pid.to_string()]).output().unwrap();
        } else {
            Command::new("kill").args(["-9", &pid.to_string()]).status().unwrap();
        }
    }

    fn wait_for(what: &str, mut done: impl FnMut() -> bool) {
        let end = Instant::now() + Duration::from_secs(20);
        while !done() {
            assert!(Instant::now() < end, "timed out waiting for {what}");
            std::thread::sleep(Duration::from_millis(20));
        }
    }

    #[test]
    fn ping_and_the_list_of_pieces() {
        let Some((engine, events, _caches)) = engine("ping") else { return };
        let rt = rt();
        let pong = rt.block_on(engine.ping()).expect("ping");
        assert!(pong.pong && pong.status.running && pong.status.restarts == 0);
        let pid = pong.status.pid.unwrap();
        assert!(alive(pid));
        let pieces = rt.block_on(engine.run(vec!["pieces".into()], None)).expect("vo pieces");
        let ids: Vec<&str> = pieces["pieces"].as_array().expect("a list of pieces").iter().filter_map(|p| p["id"].as_str()).collect();
        assert!(ids.contains(&"beethoven-5") && ids.contains(&"lemon-street"), "{ids:?}");
        // not a vo command, and a command vo does not know (its own error, not ours)
        assert_eq!(rt.block_on(engine.run(vec![], None)).unwrap_err().code, INVALID_PARAMS);
        assert_eq!(rt.block_on(engine.run(vec!["serve".into()], None)).unwrap_err().code, INVALID_PARAMS);
        assert!(rt.block_on(engine.run(vec!["no-such-command".into()], None)).is_err());
        assert!(rt.block_on(engine.ping()).is_ok());
        engine.shutdown();
        wait_for("the engine to be gone", || !alive(pid));
        assert_eq!(states(&events), ["running"]); // a wanted end is not an "exited" event, and nothing restarts
        assert_eq!(rt.block_on(engine.ping()).unwrap_err().code, NO_ENGINE);
    }

    #[test]
    fn a_cancelled_job_leaves_no_process_and_reports_its_lines() {
        let Some((engine, events, _caches)) = engine("cancel") else { return };
        let rt = rt();
        let idle = rt.block_on(engine.ping()).unwrap().status;
        let pid = idle.pid.unwrap();
        // the engine tests: six scripts one after the other (minutes); it is cancelled during the first
        let runner = engine.clone();
        let job = std::thread::spawn(move || self::rt().block_on(runner.run(vec!["test".into(), "engine".into()], Some("the-job".into()))));
        wait_for("the job's first line", || events.lock().unwrap().iter().any(|(n, p)| n == "engine:progress" && p["job"] == "the-job"));
        let status = engine.status();
        assert_eq!(status.jobs.len(), 1);
        assert_eq!((status.jobs[0].job.as_str(), status.jobs[0].args.join(" ")), ("the-job", "test engine".to_string()));
        if let (Some(n), Some(idle)) = (status.processes, idle.processes) {
            assert!(n > idle, "the job's processes on top of the idle engine's: {n} > {idle}");
        }
        // a second job of the same name is refused; an unknown one is not there to cancel
        assert_eq!(rt.block_on(engine.run(vec!["pieces".into()], Some("the-job".into()))).unwrap_err().code, INVALID_PARAMS);
        assert!(!rt.block_on(engine.cancel("another")).unwrap());
        assert!(rt.block_on(engine.cancel("the-job")).unwrap());
        assert_eq!(job.join().unwrap().unwrap_err().code, CANCELLED);
        wait_for("the job's processes to be gone", || engine.status().processes == idle.processes);
        assert!(engine.status().jobs.is_empty());
        // the server itself is untouched
        let pong = rt.block_on(engine.ping()).unwrap();
        assert_eq!((pong.status.pid, pong.status.restarts), (Some(pid), 0));
        engine.shutdown();
    }

    #[test]
    fn a_killed_engine_fails_what_waits_and_is_started_again() {
        let Some((engine, events, _caches)) = engine("restart") else { return };
        let rt = rt();
        let idle = rt.block_on(engine.ping()).unwrap().status;
        let first = idle.pid.unwrap();
        let runner = engine.clone();
        let job = std::thread::spawn(move || self::rt().block_on(runner.run(vec!["test".into(), "engine".into()], Some("doomed".into()))));
        wait_for("the job's first line", || events.lock().unwrap().iter().any(|(n, _)| n == "engine:progress"));
        kill(first);
        assert_eq!(job.join().unwrap().unwrap_err().code, ENGINE_GONE);
        wait_for("a new engine", || states(&events) == ["running", "exited", "running"]);
        let pong = rt.block_on(engine.ping()).expect("ping after the restart");
        let second = pong.status.pid.unwrap();
        assert_ne!(first, second);
        assert_eq!(pong.status.restarts, 1);
        assert!(pong.status.jobs.is_empty());
        // what the killed server's job had started went with the old job object: the new engine is idle
        assert_eq!(pong.status.processes, idle.processes);
        assert!(!alive(first));
        engine.shutdown();
        wait_for("the second engine to be gone", || !alive(second));
    }

    #[test]
    fn without_an_engine_every_request_says_so() {
        let cfg = EngineSettings { python: "python".into(), root: None, music_cache_dir: "x".into(), numba_cache_dir: "y".into() };
        let events: Events = Arc::default();
        let sink = events.clone();
        let engine = Engine::new(cfg, Arc::new(move |name, payload| sink.lock().unwrap().push((name.to_string(), payload))));
        engine.start();
        let err = rt().block_on(engine.ping()).unwrap_err();
        assert_eq!(err.code, NO_ENGINE);
        assert!(!engine.status().running && engine.status().last_error.is_some());
        assert_eq!(states(&events), ["failed", "failed"]);
    }
}
