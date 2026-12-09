// The pieces' data over a custom protocol with HTTP Range.
//
// The app streams every track's Opus packets with `fetch(url, { headers: { Range: "bytes=a-b" } })`, about 30 KB at
// a time, from its decode worker. On Windows a custom scheme `pieces` is reached as http://pieces.localhost/<path>
// (WebView2 has no real custom schemes; elsewhere it is pieces://localhost/<path>). The folder behind it is a
// setting (settings.rs): app/public/data in a checkout, the app-data folder in an installed app.
//
// `respond` is the whole HTTP behaviour and has no Tauri in it, so the tests below run it on real files.
use std::fs::File;
use std::io::{Read, Seek, SeekFrom};
use std::path::{Component, Path, PathBuf};
use std::sync::mpsc::{channel, Sender};
use std::sync::{Arc, Mutex};

use tauri::http::{header, Method, Request, Response, StatusCode};
use tauri::UriSchemeResponder;

pub const SCHEME: &str = "pieces";

/// The address of the data root as the page sees it.
pub fn root_url() -> String {
    if cfg!(any(windows, target_os = "android")) {
        format!("http://{SCHEME}.localhost/")
    } else {
        format!("{SCHEME}://localhost/")
    }
}

/// What a Range header asks for, of a file of `len` bytes.
#[derive(Debug, PartialEq, Eq, Clone, Copy)]
pub enum ByteRange {
    /// No header, or one this server does not act on (another unit, several ranges, not a number): the whole
    /// file with 200, as RFC 9110 allows.
    Whole,
    /// Inclusive first and last byte: 206.
    Part(u64, u64),
    /// A well-formed range with nothing of the file in it: 416.
    Unsatisfiable,
}

/// `bytes=a-b`, `bytes=a-` (to the end) and `bytes=-n` (the last n bytes). An end past the file is clamped.
pub fn parse_range(value: Option<&str>, len: u64) -> ByteRange {
    let Some(spec) = value.and_then(|v| v.trim().strip_prefix("bytes=")) else {
        return ByteRange::Whole;
    };
    let Some((first, last)) = spec.trim().split_once('-') else {
        return ByteRange::Whole;
    };
    let number = |s: &str| -> Option<u64> {
        let s = s.trim();
        if s.is_empty() || !s.bytes().all(|b| b.is_ascii_digit()) {
            return None;
        }
        s.parse().ok()
    };
    if first.trim().is_empty() {
        // a suffix: the last n bytes
        return match number(last) {
            None => ByteRange::Whole,
            Some(0) => ByteRange::Unsatisfiable,
            Some(_) if len == 0 => ByteRange::Unsatisfiable,
            Some(n) => ByteRange::Part(len.saturating_sub(n), len - 1),
        };
    }
    let Some(a) = number(first) else {
        return ByteRange::Whole;
    };
    let b = if last.trim().is_empty() {
        u64::MAX
    } else {
        match number(last) {
            Some(b) => b,
            None => return ByteRange::Whole,
        }
    };
    if b < a {
        return ByteRange::Whole; // not a range at all: ignored
    }
    if a >= len {
        return ByteRange::Unsatisfiable;
    }
    ByteRange::Part(a, b.min(len - 1))
}

fn percent_decode(s: &str) -> Option<String> {
    let b = s.as_bytes();
    let mut out = Vec::with_capacity(b.len());
    let mut i = 0;
    while i < b.len() {
        if b[i] == b'%' {
            let hex = s.get(i + 1..i + 3)?;
            out.push(u8::from_str_radix(hex, 16).ok()?);
            i += 3;
        } else {
            out.push(b[i]);
            i += 1;
        }
    }
    String::from_utf8(out).ok()
}

/// The file a request path names, or None when the path would leave the root (.., a drive, a backslash, a
/// stream name) or is not valid.
fn resolve(root: &Path, uri_path: &str) -> Option<PathBuf> {
    let rel = percent_decode(uri_path.trim_start_matches('/'))?;
    if rel.is_empty() || rel.contains(['\\', ':', '\0']) {
        return None;
    }
    let rel = Path::new(&rel);
    if rel.components().any(|c| !matches!(c, Component::Normal(_))) {
        return None;
    }
    Some(root.join(rel))
}

fn content_type(path: &Path) -> &'static str {
    match path.extension().and_then(|e| e.to_str()).map(str::to_ascii_lowercase).as_deref() {
        Some("json") => "application/json",
        Some("ogg" | "opus") => "audio/ogg",
        Some("flac") => "audio/flac",
        Some("wav") => "audio/wav",
        Some("png") => "image/png",
        Some("jpg" | "jpeg") => "image/jpeg",
        Some("webp") => "image/webp",
        Some("svg") => "image/svg+xml",
        Some("txt" | "md") => "text/plain; charset=utf-8",
        _ => "application/octet-stream", // .packets, .idx
    }
}

/// The pages that may read the data from another origin: the app itself (the built app's tauri.localhost, a dev
/// server on this machine).
fn origin_allowed(origin: &str) -> bool {
    if matches!(origin, "http://tauri.localhost" | "https://tauri.localhost" | "tauri://localhost") {
        return true;
    }
    ["http://localhost", "http://127.0.0.1", "http://[::1]"].iter().any(|host| match origin.strip_prefix(host) {
        Some("") => true,
        Some(rest) => rest.strip_prefix(':').is_some_and(|p| !p.is_empty() && p.bytes().all(|b| b.is_ascii_digit())),
        None => false,
    })
}

fn reply(req: &Request<Vec<u8>>, status: StatusCode) -> tauri::http::response::Builder {
    let mut b = Response::builder()
        .status(status)
        .header(header::ACCEPT_RANGES, "bytes")
        // the files change under the same address whenever a piece is exported again
        .header(header::CACHE_CONTROL, "no-store")
        // a page that is cross-origin isolated (the dev server's) may still load these
        .header("Cross-Origin-Resource-Policy", "cross-origin")
        .header(header::VARY, "Origin");
    if let Some(origin) = req.headers().get(header::ORIGIN).and_then(|v| v.to_str().ok()) {
        if origin_allowed(origin) {
            b = b
                .header(header::ACCESS_CONTROL_ALLOW_ORIGIN, origin)
                .header(header::ACCESS_CONTROL_EXPOSE_HEADERS, "Content-Range, Accept-Ranges, Content-Length");
        }
    }
    b
}

fn empty(req: &Request<Vec<u8>>, status: StatusCode) -> Response<Vec<u8>> {
    reply(req, status).header(header::CONTENT_LENGTH, "0").body(Vec::new()).unwrap()
}

/// Answer one request for a file under `root`: GET and HEAD, with or without a Range; OPTIONS for a preflight.
pub fn respond(root: &Path, req: &Request<Vec<u8>>) -> Response<Vec<u8>> {
    if req.method() == Method::OPTIONS {
        return reply(req, StatusCode::NO_CONTENT)
            .header(header::ACCESS_CONTROL_ALLOW_METHODS, "GET, HEAD, OPTIONS")
            .header(header::ACCESS_CONTROL_ALLOW_HEADERS, "Range")
            .header(header::ACCESS_CONTROL_MAX_AGE, "86400")
            .body(Vec::new())
            .unwrap();
    }
    let head = req.method() == Method::HEAD;
    if !head && req.method() != Method::GET {
        return reply(req, StatusCode::METHOD_NOT_ALLOWED).header(header::ALLOW, "GET, HEAD, OPTIONS").body(Vec::new()).unwrap();
    }
    let Some(path) = resolve(root, req.uri().path()) else {
        return empty(req, StatusCode::FORBIDDEN);
    };
    let Ok(mut file) = File::open(&path) else {
        return empty(req, StatusCode::NOT_FOUND);
    };
    let len = match file.metadata() {
        Ok(m) if m.is_file() => m.len(),
        _ => return empty(req, StatusCode::NOT_FOUND),
    };
    let range = parse_range(req.headers().get(header::RANGE).and_then(|v| v.to_str().ok()), len);
    let (status, first, count) = match range {
        ByteRange::Whole => (StatusCode::OK, 0, len),
        ByteRange::Part(a, b) => (StatusCode::PARTIAL_CONTENT, a, b - a + 1),
        ByteRange::Unsatisfiable => {
            return reply(req, StatusCode::RANGE_NOT_SATISFIABLE)
                .header(header::CONTENT_RANGE, format!("bytes */{len}"))
                .header(header::CONTENT_LENGTH, "0")
                .body(Vec::new())
                .unwrap();
        }
    };
    let mut body = Vec::new();
    if !head {
        body = vec![0u8; count as usize];
        if file.seek(SeekFrom::Start(first)).is_err() || file.read_exact(&mut body).is_err() {
            return empty(req, StatusCode::INTERNAL_SERVER_ERROR);
        }
    }
    let mut b = reply(req, status).header(header::CONTENT_TYPE, content_type(&path)).header(header::CONTENT_LENGTH, count.to_string());
    if status == StatusCode::PARTIAL_CONTENT {
        b = b.header(header::CONTENT_RANGE, format!("bytes {first}-{}/{len}", first + count - 1));
    }
    b.body(body).unwrap()
}

type Job = (Request<Vec<u8>>, UriSchemeResponder);

/// Serves the data folder. Requests are answered by a few long-lived threads, so the window's thread (where
/// WebView2 hands every request over) never waits for the disk. With no threads it answers right there.
pub struct DataServer {
    root: Arc<PathBuf>,
    queue: Option<Mutex<Sender<Job>>>,
}

impl DataServer {
    pub fn new(root: PathBuf, threads: usize) -> Self {
        let root = Arc::new(root);
        if threads == 0 {
            return Self { root, queue: None };
        }
        let (tx, rx) = channel::<Job>();
        let rx = Arc::new(Mutex::new(rx));
        for i in 0..threads {
            let rx = rx.clone();
            let root = root.clone();
            std::thread::Builder::new()
                .name(format!("pieces-{i}"))
                .spawn(move || loop {
                    let job = rx.lock().unwrap().recv();
                    match job {
                        Ok((request, responder)) => responder.respond(respond(&root, &request)),
                        Err(_) => break, // the server is gone
                    }
                })
                .expect("a thread for the pieces protocol");
        }
        Self { root, queue: Some(Mutex::new(tx)) }
    }

    pub fn root(&self) -> &Path {
        &self.root
    }

    pub fn handle(&self, request: Request<Vec<u8>>, responder: UriSchemeResponder) {
        match &self.queue {
            Some(queue) => {
                if let Err(back) = queue.lock().unwrap().send((request, responder)) {
                    let (request, responder) = back.0;
                    responder.respond(respond(&self.root, &request));
                }
            }
            None => responder.respond(respond(&self.root, &request)),
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    /// A folder with one file of 1000 bytes (byte i is i % 251) and a small JSON file; removed when dropped.
    struct Fixture(PathBuf);

    impl Fixture {
        fn new(name: &str) -> Self {
            let dir = std::env::temp_dir().join(format!("vo-shell-{}-{name}", std::process::id()));
            let _ = std::fs::remove_dir_all(&dir);
            std::fs::create_dir_all(dir.join("a-piece").join("audio")).unwrap();
            std::fs::write(dir.join("a-piece").join("audio").join("cellos.packets"), bytes(0, 1000)).unwrap();
            std::fs::write(dir.join("pieces.json"), b"[]").unwrap();
            std::fs::write(dir.join("a-piece").join("empty.idx"), b"").unwrap();
            std::fs::write(dir.join("a-piece").join("with space.json"), b"{}").unwrap();
            Fixture(dir)
        }
    }

    impl Drop for Fixture {
        fn drop(&mut self) {
            let _ = std::fs::remove_dir_all(&self.0);
        }
    }

    fn bytes(first: usize, count: usize) -> Vec<u8> {
        (first..first + count).map(|i| (i % 251) as u8).collect()
    }

    const PACKETS: &str = "http://pieces.localhost/a-piece/audio/cellos.packets";

    fn request(method: &str, uri: &str, range: Option<&str>) -> Request<Vec<u8>> {
        let mut b = Request::builder().method(method).uri(uri).header("Origin", "http://tauri.localhost");
        if let Some(r) = range {
            b = b.header("Range", r);
        }
        b.body(Vec::new()).unwrap()
    }

    fn get(fx: &Fixture, uri: &str, range: Option<&str>) -> Response<Vec<u8>> {
        respond(&fx.0, &request("GET", uri, range))
    }

    fn h<'a>(r: &'a Response<Vec<u8>>, name: &str) -> &'a str {
        r.headers().get(name).map(|v| v.to_str().unwrap()).unwrap_or("")
    }

    #[test]
    fn the_whole_file() {
        let fx = Fixture::new("whole");
        let r = get(&fx, PACKETS, None);
        assert_eq!(r.status(), 200);
        assert_eq!(h(&r, "accept-ranges"), "bytes");
        assert_eq!(h(&r, "content-length"), "1000");
        assert_eq!(h(&r, "content-type"), "application/octet-stream");
        assert_eq!(h(&r, "content-range"), "");
        assert_eq!(r.body(), &bytes(0, 1000));
        // a range from the first byte to the end is the whole file too, but as a 206
        let r = get(&fx, PACKETS, Some("bytes=0-"));
        assert_eq!(r.status(), 206);
        assert_eq!(h(&r, "content-range"), "bytes 0-999/1000");
        assert_eq!(r.body(), &bytes(0, 1000));
        let r = get(&fx, "http://pieces.localhost/pieces.json", None);
        assert_eq!((r.status().as_u16(), h(&r, "content-type"), r.body().as_slice()), (200, "application/json", &b"[]"[..]));
    }

    #[test]
    fn a_middle_slice() {
        let fx = Fixture::new("middle");
        let r = get(&fx, PACKETS, Some("bytes=100-199"));
        assert_eq!(r.status(), 206);
        assert_eq!(h(&r, "content-range"), "bytes 100-199/1000");
        assert_eq!(h(&r, "content-length"), "100");
        assert_eq!(h(&r, "accept-ranges"), "bytes");
        assert_eq!(r.body(), &bytes(100, 100));
        // one byte, the first and the last
        let r = get(&fx, PACKETS, Some("bytes=0-0"));
        assert_eq!((r.status().as_u16(), h(&r, "content-range"), r.body().as_slice()), (206, "bytes 0-0/1000", &[0u8][..]));
        let r = get(&fx, PACKETS, Some("bytes=999-999"));
        assert_eq!((r.status().as_u16(), h(&r, "content-range"), r.body().len()), (206, "bytes 999-999/1000", 1));
    }

    #[test]
    fn the_last_bytes() {
        let fx = Fixture::new("last");
        // a suffix range
        let r = get(&fx, PACKETS, Some("bytes=-16"));
        assert_eq!(r.status(), 206);
        assert_eq!(h(&r, "content-range"), "bytes 984-999/1000");
        assert_eq!(r.body(), &bytes(984, 16));
        // from a byte to the end
        let r = get(&fx, PACKETS, Some("bytes=984-"));
        assert_eq!((r.status().as_u16(), h(&r, "content-range")), (206, "bytes 984-999/1000"));
        assert_eq!(r.body(), &bytes(984, 16));
        // a suffix longer than the file is the whole file
        let r = get(&fx, PACKETS, Some("bytes=-5000"));
        assert_eq!((r.status().as_u16(), h(&r, "content-range"), r.body().len()), (206, "bytes 0-999/1000", 1000));
    }

    #[test]
    fn a_range_past_the_end() {
        let fx = Fixture::new("past");
        // it starts inside the file and ends past it: clamped to the last byte
        let r = get(&fx, PACKETS, Some("bytes=990-2000"));
        assert_eq!(r.status(), 206);
        assert_eq!(h(&r, "content-range"), "bytes 990-999/1000");
        assert_eq!(h(&r, "content-length"), "10");
        assert_eq!(r.body(), &bytes(990, 10));
        // it starts at or past the end: nothing to send, and the answer says how long the file is
        for range in ["bytes=1000-", "bytes=1000-1010", "bytes=5000-6000", "bytes=-0"] {
            let r = get(&fx, PACKETS, Some(range));
            assert_eq!(r.status(), 416, "{range}");
            assert_eq!(h(&r, "content-range"), "bytes */1000", "{range}");
            assert!(r.body().is_empty(), "{range}");
        }
        // an empty file has no byte to give
        let r = get(&fx, "http://pieces.localhost/a-piece/empty.idx", Some("bytes=0-"));
        assert_eq!((r.status().as_u16(), h(&r, "content-range")), (416, "bytes */0"));
        let r = get(&fx, "http://pieces.localhost/a-piece/empty.idx", None);
        assert_eq!((r.status().as_u16(), h(&r, "content-length")), (200, "0"));
    }

    #[test]
    fn range_headers_it_does_not_act_on_get_the_whole_file() {
        let fx = Fixture::new("ignored");
        for range in ["bytes=0-9,20-29", "items=0-9", "bytes=abc-", "bytes=9-0", "bytes=", "bytes=-", "bytes=1 0-20", "bytes=+5-9"] {
            let r = get(&fx, PACKETS, Some(range));
            assert_eq!(r.status(), 200, "{range}");
            assert_eq!(r.body().len(), 1000, "{range}");
        }
    }

    #[test]
    fn parsing() {
        use ByteRange::*;
        assert_eq!(parse_range(None, 10), Whole);
        assert_eq!(parse_range(Some("bytes=0-0"), 10), Part(0, 0));
        assert_eq!(parse_range(Some("bytes=2-"), 10), Part(2, 9));
        assert_eq!(parse_range(Some(" bytes=2-5 "), 10), Part(2, 5));
        assert_eq!(parse_range(Some("bytes=-3"), 10), Part(7, 9));
        assert_eq!(parse_range(Some("bytes=5-100"), 10), Part(5, 9));
        assert_eq!(parse_range(Some("bytes=10-12"), 10), Unsatisfiable);
        assert_eq!(parse_range(Some("bytes=0-"), 0), Unsatisfiable);
        assert_eq!(parse_range(Some("bytes=-4"), 0), Unsatisfiable);
        assert_eq!(parse_range(Some("bytes=0-1,4-5"), 10), Whole);
        assert_eq!(parse_range(Some("bytes=18446744073709551616-"), 10), Whole); // not a u64
        assert_eq!(parse_range(Some("bytes=3-18446744073709551615"), 10), Part(3, 9));
    }

    #[test]
    fn head_options_and_other_methods() {
        let fx = Fixture::new("methods");
        let r = respond(&fx.0, &request("HEAD", PACKETS, None));
        assert_eq!((r.status().as_u16(), h(&r, "content-length"), r.body().len()), (200, "1000", 0));
        let r = respond(&fx.0, &request("HEAD", PACKETS, Some("bytes=10-19")));
        assert_eq!((r.status().as_u16(), h(&r, "content-range"), h(&r, "content-length"), r.body().len()), (206, "bytes 10-19/1000", "10", 0));
        let r = respond(&fx.0, &request("OPTIONS", PACKETS, None));
        assert_eq!(r.status(), 204);
        assert_eq!(h(&r, "access-control-allow-headers"), "Range");
        assert_eq!(h(&r, "access-control-allow-origin"), "http://tauri.localhost");
        let r = respond(&fx.0, &request("POST", PACKETS, None));
        assert_eq!(r.status(), 405);
    }

    #[test]
    fn only_files_inside_the_root() {
        let fx = Fixture::new("paths");
        std::fs::write(fx.0.parent().unwrap().join(format!("vo-shell-{}-outside.txt", std::process::id())), b"secret").unwrap();
        let outside = format!("vo-shell-{}-outside.txt", std::process::id());
        for path in [format!("../{outside}"), format!("a-piece/../../{outside}"), format!("%2e%2e/{outside}"), format!("..%5c{outside}"),
            "C:/Windows/win.ini".into(), "C%3A/Windows/win.ini".into(), "/etc/passwd".into(), "//server/share/x".into(), "pieces.json::$DATA".into(), "%zz".into()] {
            let r = get(&fx, &format!("http://pieces.localhost/{path}"), None);
            assert!(matches!(r.status().as_u16(), 403 | 404), "{path}: {}", r.status());
            assert!(r.body().is_empty(), "{path}");
        }
        let _ = std::fs::remove_file(fx.0.parent().unwrap().join(outside));
        assert_eq!(get(&fx, "http://pieces.localhost/", None).status(), 403);
        assert_eq!(get(&fx, "http://pieces.localhost/a-piece", None).status(), 404); // a folder
        assert_eq!(get(&fx, "http://pieces.localhost/a-piece/missing.packets", Some("bytes=0-9")).status(), 404);
        // a percent-encoded name, and a query that is not part of the name
        assert_eq!(get(&fx, "http://pieces.localhost/a-piece/with%20space.json?v=2", None).status(), 200);
    }

    #[test]
    fn cross_origin_reads_only_for_the_app() {
        let fx = Fixture::new("cors");
        for (origin, allowed) in [("http://tauri.localhost", true), ("http://localhost:5174", true), ("http://127.0.0.1:5175", true), ("http://localhost", true),
            ("https://example.com", false), ("http://localhost.example.com", false), ("http://localhost:5174.example.com", false), ("http://localhost:", false), ("null", false)] {
            let req = Request::builder().uri(PACKETS).header("Origin", origin).header("Range", "bytes=0-9").body(Vec::new()).unwrap();
            let r = respond(&fx.0, &req);
            assert_eq!(r.status(), 206);
            assert_eq!(h(&r, "access-control-allow-origin"), if allowed { origin } else { "" }, "{origin}");
            assert_eq!(h(&r, "access-control-expose-headers").contains("Content-Range"), allowed, "{origin}");
        }
        // no Origin (a same-origin read, a navigation): no CORS headers
        let r = respond(&fx.0, &Request::builder().uri(PACKETS).body(Vec::new()).unwrap());
        assert_eq!((r.status().as_u16(), h(&r, "access-control-allow-origin")), (200, ""));
    }
}
