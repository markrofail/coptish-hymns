"""The app's HTTP side: the page, the recording upload and the routes that check, run, cancel and report. It holds no
pipeline logic; `jobs.Runner` does that. Every request passes the same Host and Origin check as the review server."""

import json
import re
import secrets
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import unquote

from hymnstring.app import jobs
from hymnstring.app.jobs import AUDIO_SUFFIXES, Job, JobError, Runner, check_job, create_job
from hymnstring.review.server import check_origin

STATIC = Path(__file__).parent / "static"
_PAGES = {"/": ("index.html", "text/html; charset=utf-8"), "/app.js": ("app.js", "text/javascript; charset=utf-8"),
          "/app.css": ("app.css", "text/css; charset=utf-8")}
_TOKEN = re.compile(r"[0-9a-f]{32}")
_JOB_ID = re.compile(r"[0-9a-f]{16}")
_MAX_JSON = 4 * 1024 * 1024  # the text cap is in bytes of text; JSON escapes can make the body larger
_CHUNK = 1 << 16
_DRAIN = 1 << 20  # an oversize body is read and thrown away up to this much, so the refusal reaches the client
_PLAIN = {"Content-Type": "text/plain; charset=utf-8"}


def _handler_for(runner: Runner, root: Path):
    incoming = Path(root) / ".incoming"

    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.0"
        timeout = 60  # seconds a slow client may hold a thread

        def log_message(self, format, *args):
            pass

        def end_headers(self) -> None:
            self.send_header("Cross-Origin-Resource-Policy", "same-origin")
            self.send_header("Content-Security-Policy", "frame-ancestors 'none'")
            super().end_headers()

        def _send(self, status: int, body: bytes = b"", headers: dict[str, str] | None = None) -> None:
            self.send_response(status)
            for name, value in (headers or {}).items():
                self.send_header(name, value)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            if self.command != "HEAD":
                self.wfile.write(body)

        def _json(self, status: int, payload: dict) -> None:
            body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
            self._send(status, body, {"Content-Type": "application/json; charset=utf-8", "Cache-Control": "no-store"})

        def _checked(self) -> bool:
            if check_origin(self.headers.get("Host"), self.headers.get("Origin"), self.server.server_address[1]):
                return True
            self._send(403, b"forbidden", _PLAIN)
            return False

        def _drain(self, length: int) -> None:
            left = min(length, _DRAIN)
            while left > 0:
                got = self.rfile.read(min(_CHUNK, left))
                if not got:
                    break
                left -= len(got)

        def _length(self) -> int | None:
            try:
                length = int(self.headers.get("Content-Length", ""))
                if length < 0:
                    raise ValueError
            except ValueError:
                self._json(411, {"error": "a Content-Length is required"})
                return None
            return length

        def _kind(self) -> str:
            return self.headers.get("Content-Type", "").split(";", 1)[0].strip().lower()

        # -- GET

        def do_GET(self) -> None:
            if not self._checked():
                return
            path = self.path.split("?", 1)[0]
            try:
                if path in _PAGES:
                    name, kind = _PAGES[path]
                    self._send(200, (STATIC / name).read_bytes(), {"Content-Type": kind, "Cache-Control": "no-store"})
                elif path == "/api/status":
                    self._json(200, runner.status())
                else:
                    self._send(404, b"not found", _PLAIN)
            except (BrokenPipeError, ConnectionResetError, TimeoutError):
                pass  # the tab went away; nothing to answer and nothing worth a traceback
            except Exception:
                self._send(500, b"internal error", _PLAIN)

        do_HEAD = do_GET

        # -- POST

        def do_POST(self) -> None:
            if not self._checked():
                return
            route = self.path.split("?", 1)[0]
            handlers = {"/api/audio": self._audio, "/api/check": self._check, "/api/run": self._run,
                        "/api/cancel": self._cancel, "/api/resume": self._resume}
            if route not in handlers:
                self._send(404, b"not found", _PLAIN)
                return
            try:
                handlers[route]()
            except (BrokenPipeError, ConnectionResetError, TimeoutError):
                pass  # the tab went away; nothing to answer and nothing worth a traceback
            except Exception:
                self._json(500, {"error": "something went wrong inside the app"})

        def _body(self) -> dict | None:
            """The JSON object posted, or None after answering the client with the reason."""
            if self._kind() != "application/json":
                self._json(415, {"error": "send the body as application/json"})
                return None
            length = self._length()
            if length is None:
                return None
            if length > _MAX_JSON:
                self._drain(length)
                self._json(413, {"error": "the body is too large"})
                return None
            try:
                data = json.loads(self.rfile.read(length).decode("utf-8"))
            except ValueError:
                self._json(400, {"error": "the body is not valid JSON"})
                return None
            if not isinstance(data, dict):
                self._json(400, {"error": "the body must be a JSON object"})
                return None
            return data

        def _running(self) -> bool:
            return runner.status()["state"] == "running"

        def _audio(self) -> None:
            if self._kind() != "application/octet-stream":
                self._json(415, {"error": "send the recording as application/octet-stream"})
                return
            length = self._length()
            if length is None:
                return
            suffix = Path(unquote(self.headers.get("X-File-Name", ""))).suffix.lower()
            if suffix not in AUDIO_SUFFIXES:
                self._drain(length)
                self._json(400, {"error": "the recording must be .mp3, .wav, .flac, .m4a or .ogg"})
                return
            if length > jobs.MAX_AUDIO_BYTES:
                self._drain(length)
                self._json(413, {"error": "the recording is too large (300 MiB at most)"})
                return
            incoming.mkdir(parents=True, exist_ok=True)
            token = secrets.token_hex(16)
            path = incoming / f"{token}{suffix}"
            try:
                with path.open("wb") as out:
                    left = length
                    while left > 0:
                        chunk = self.rfile.read(min(_CHUNK, left))
                        if not chunk:
                            raise ConnectionResetError("the upload stopped early")
                        out.write(chunk)
                        left -= len(chunk)
            except BaseException:
                path.unlink(missing_ok=True)
                raise
            self._json(200, {"upload": token})

        def _upload_path(self, token: object) -> Path | None:
            if not isinstance(token, str) or not _TOKEN.fullmatch(token) or not incoming.is_dir():
                return None
            return next((p for p in incoming.iterdir() if p.stem == token), None)

        def _check(self) -> None:
            data = self._body()
            if data is None:
                return
            text = data.get("text")
            if not isinstance(text, str):
                self._json(400, {"error": "the text is missing"})
                return
            if len(text.encode("utf-8")) > jobs.MAX_TEXT_BYTES:
                self._json(413, {"error": "the text is too large (256 KiB at most)"})
                return
            if self._running():
                self._json(409, {"error": "a run is already going"})
                return
            upload = self._upload_path(data.get("upload"))
            if upload is None:
                self._json(404, {"error": "that recording was not uploaded; choose it again"})
                return
            try:
                job = create_job(root, upload, upload.name, text)
                estimate = check_job(job, runner.store)
            except JobError as error:
                self._json(400, {"error": str(error)})
                return
            self._json(200, {"job": job.id, "estimate": {
                "lines": estimate.lines, "pronunciation_calls": estimate.pronunciation_calls,
                "claude_cap": estimate.claude_cap, "rules_cap": estimate.rules_cap,
                "claude_typical": estimate.claude_typical}})

        def _job(self, job_id: object) -> Job | None:
            if not isinstance(job_id, str) or not _JOB_ID.fullmatch(job_id):
                return None
            folder = Path(root) / job_id
            audio = next((folder / f"recording{s}" for s in AUDIO_SUFFIXES if (folder / f"recording{s}").is_file()),
                         None)
            if audio is None or not (folder / "text.txt").is_file():
                return None
            return Job(job_id, folder, audio, folder / "text.txt")

        def _run(self) -> None:
            data = self._body()
            if data is None:
                return
            writer = data.get("writer")
            if writer not in ("claude", "baseline"):
                self._json(400, {"error": "the writer must be claude or baseline"})
                return
            job = self._job(data.get("job"))
            if job is None:
                self._json(404, {"error": "unknown job; check the files again"})
                return
            if self._running():
                self._json(409, {"error": "a run is already going"})
                return
            try:
                estimate = check_job(job, runner.store)
                runner.start(job, writer, estimate)
            except JobError as error:
                self._json(409 if self._running() else 400, {"error": str(error)})
                return
            self._json(202, {"started": True})

        def _cancel(self) -> None:
            if self._body() is None:
                return
            if not self._running():
                self._json(409, {"error": "nothing is running"})
                return
            runner.cancel()
            self._json(202, {"cancelling": True})

        def _resume(self) -> None:
            if self._body() is None:
                return
            try:
                runner.resume()
            except JobError as error:
                self._json(409, {"error": str(error)})
                return
            self._json(202, {"resumed": True})

    return Handler


def make_server(runner: Runner, root: Path, *, port: int = 0) -> ThreadingHTTPServer:
    server = ThreadingHTTPServer(("127.0.0.1", port), _handler_for(runner, Path(root)))
    server.daemon_threads = True
    return server
