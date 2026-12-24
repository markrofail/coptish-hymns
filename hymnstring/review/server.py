"""The review page's local server: the page and the recording, on 127.0.0.1 only.

Every request must name this server in its Host header, and an Origin header, when
present, must be this server too. That refuses other websites and DNS rebinding.
"""

import json
import re
import threading
from dataclasses import dataclass, field
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from pydantic import ValidationError

from hymnstring.contracts.audio import Recording, SyllableTimes
from hymnstring.contracts.judgement import HymnString, PhraseApproval, ReviewRecord, RoundTripReport
from hymnstring.contracts.text import PreparedText
from hymnstring.library import Library, LibraryError
from hymnstring.review.fixes import FixRefused, apply_fix
from hymnstring.review.page import build_page

_TYPES = {
    ".wav": "audio/wav",
    ".mp3": "audio/mpeg",
    ".flac": "audio/flac",
    ".m4a": "audio/mp4",
    ".ogg": "audio/ogg",
}
_RANGE = re.compile(r"^bytes=(\d*)-(\d*)$")
_CHUNK = 1 << 16
_MAX_BODY = 64 * 1024
_DRAIN = 1 << 20  # an oversize body is read and thrown away up to this much, so the refusal reaches the client


@dataclass
class Session:
    string: HymnString
    text: PreparedText
    library_root: Path | None
    report: RoundTripReport | None = None
    recording: Recording | None = None
    syllable_times: SyllableTimes | None = None
    recording_sha256: str | None = None  # the audio file's sha256; with a library it enables "Mark as right"
    lock: threading.Lock = field(default_factory=threading.Lock)


def save_fix(
    session: Session, *, phrase_id: str, after: str, comment: str, reviewer: str, recording: str | None = None
) -> tuple[ReviewRecord, str]:
    """The one write path for a fix: apply it, record it in the library, then update the session.

    Raises FixRefused, LibraryError or OSError unchanged; when it raises, session.string is unchanged.
    Returns the review record and the phrase's new canonical notation.
    """
    if session.library_root is None:
        raise FixRefused("this session has no library to save to")
    with session.lock:
        new, record = apply_fix(
            session.string,
            session.text,
            phrase_id=phrase_id,
            after=after,
            comment=comment,
            reviewer=reviewer,
            recording=recording,
        )
        Library(session.library_root).add_correction(session.text, record)
        session.string = new
    notation = next(p.notation for p in new.phrases if p.phrase_id == record.phrase_id)
    return record, notation


def approve(session: Session, *, phrase_id: str, reviewer: str, recording: str) -> PhraseApproval:
    """Records that a reviewer accepts the phrase as the session now has it, on this recording.

    Raises FixRefused for an unknown phrase, a session without a library, or a refused approval;
    LibraryError or OSError from the library are raised unchanged."""
    if session.library_root is None:
        raise FixRefused("this session has no library to save to")
    with session.lock:
        current = next((p for p in session.string.phrases if p.phrase_id == phrase_id), None)
        if current is None:
            raise FixRefused(f"there is no phrase {phrase_id!r} in this hymn")
        try:
            approval = PhraseApproval(
                format_version=1,
                fingerprint=session.text.fingerprint,
                phrase_id=phrase_id,
                notation=current.notation,
                reviewer=reviewer,
                recording=recording,
            )
        except ValidationError as error:
            raise FixRefused(f"phrase {phrase_id} cannot be approved: {error.errors()[0]['msg']}") from error
        Library(session.library_root).add_approval(session.text, approval)
    return approval


def check_origin(host: str | None, origin: str | None, port: int) -> bool:
    """True when Host names this server and Origin, if sent, is this server over http."""
    allowed = {f"127.0.0.1:{port}", f"localhost:{port}"}
    if host not in allowed:
        return False
    return origin is None or origin in {f"http://{name}" for name in allowed}


def _handler_for(session: Session):
    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.0"
        timeout = 30  # seconds a slow client may hold a thread

        def log_message(self, format, *args):
            pass

        def end_headers(self) -> None:
            # Every response, whatever sent it: no other site may embed or read this one.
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

        def _checked(self) -> bool:
            port = self.server.server_address[1]
            if check_origin(self.headers.get("Host"), self.headers.get("Origin"), port):
                return True
            self._send(403, b"forbidden", {"Content-Type": "text/plain; charset=utf-8"})
            return False

        def do_GET(self) -> None:
            if not self._checked():
                return
            path = self.path.split("?", 1)[0]
            if path == "/":
                try:
                    self._page()
                except Exception:
                    self._send(500, b"internal error", {"Content-Type": "text/plain; charset=utf-8"})
            elif path == "/audio":
                self._audio()
            else:
                self._send(404, b"not found", {"Content-Type": "text/plain; charset=utf-8"})

        do_HEAD = do_GET

        def _json(self, status: int, payload: dict) -> None:
            body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
            self._send(status, body, {"Content-Type": "application/json; charset=utf-8", "Cache-Control": "no-store"})

        def do_POST(self) -> None:
            if not self._checked():
                return
            route = self.path.split("?", 1)[0]
            if route not in ("/fix", "/approve"):
                self._send(404, b"not found", {"Content-Type": "text/plain; charset=utf-8"})
                return
            try:
                self._fix() if route == "/fix" else self._approve()
            except (BrokenPipeError, ConnectionResetError, TimeoutError):
                raise
            except Exception:
                what = "the fix could not be saved" if route == "/fix" else "the phrase could not be marked as right"
                self._json(500, {"error": what})

        def _body(self) -> dict | None:
            """The JSON object posted, or None after answering the client with the reason."""
            kind = self.headers.get("Content-Type", "").split(";", 1)[0].strip().lower()
            if kind != "application/json":
                self._json(415, {"error": "send the body as application/json"})
                return None
            try:
                length = int(self.headers.get("Content-Length", ""))
                if length < 0:
                    raise ValueError
            except ValueError:
                self._json(400, {"error": "a Content-Length is required"})
                return None
            if length > _MAX_BODY:
                left = min(length, _DRAIN)
                while left > 0:
                    got = self.rfile.read(min(_CHUNK, left))
                    if not got:
                        break
                    left -= len(got)
                self._json(413, {"error": "the body is too large"})
                return None
            raw = self.rfile.read(length)
            try:
                data = json.loads(raw.decode("utf-8"))
            except ValueError:  # includes UnicodeDecodeError
                self._json(400, {"error": "the body is not valid JSON"})
                return None
            if not isinstance(data, dict):
                self._json(400, {"error": "the body must be a JSON object"})
                return None
            return data

        def _fix(self) -> None:
            data = self._body()
            if data is None:
                return
            comment = data.get("comment", "")
            fields = [data.get(name) for name in ("phrase_id", "after", "reviewer")]
            if not all(isinstance(value, str) for value in fields) or not isinstance(comment, str):
                self._json(400, {"error": "phrase_id, after and reviewer must be strings, and comment a string"})
                return
            phrase_id, after, reviewer = fields
            if not phrase_id.strip() or not reviewer.strip():
                self._json(400, {"error": "phrase_id and reviewer must not be empty"})
                return
            try:
                record, notation = save_fix(
                    session,
                    phrase_id=phrase_id.strip(),
                    after=after,
                    comment=comment,
                    reviewer=reviewer.strip(),
                    recording=session.recording_sha256,
                )
            except FixRefused as refused:
                self._json(422, {"error": str(refused)})
                return
            except (LibraryError, OSError):
                self._json(500, {"error": "the fix could not be saved to the library"})
                return
            self._json(200, {"saved": True, "phrase_id": record.phrase_id, "notation": notation})

        def _approve(self) -> None:
            data = self._body()
            if data is None:
                return
            if session.recording_sha256 is None or session.library_root is None:
                self._json(400, {"error": "this session has no recording, so a phrase cannot be marked as right"})
                return
            fields = [data.get(name) for name in ("phrase_id", "reviewer")]
            if not all(isinstance(value, str) for value in fields):
                self._json(400, {"error": "phrase_id and reviewer must be strings"})
                return
            phrase_id, reviewer = fields
            if not phrase_id.strip() or not reviewer.strip():
                self._json(400, {"error": "phrase_id and reviewer must not be empty"})
                return
            try:
                approval = approve(
                    session, phrase_id=phrase_id.strip(), reviewer=reviewer.strip(), recording=session.recording_sha256
                )
            except FixRefused as refused:
                self._json(422, {"error": str(refused)})
                return
            except (LibraryError, OSError):
                self._json(500, {"error": "the approval could not be saved to the library"})
                return
            self._json(200, {"approved": True, "phrase_id": approval.phrase_id, "notation": approval.notation})

        def _page(self) -> None:
            with session.lock:
                page = build_page(
                    session.string,
                    report=session.report,
                    recording=session.recording,
                    syllable_times=session.syllable_times,
                    over_http=True,
                    can_approve=session.recording_sha256 is not None and session.library_root is not None,
                )
            self._send(
                200,
                page.encode("utf-8"),
                {"Content-Type": "text/html; charset=utf-8", "Cache-Control": "no-store"},
            )

        def _audio(self) -> None:
            recording = session.recording
            path = Path(recording.path) if recording else None
            if path is None or not path.is_file():
                self._send(404, b"no recording", {"Content-Type": "text/plain; charset=utf-8"})
                return
            size = path.stat().st_size
            headers = {
                "Content-Type": _TYPES.get(path.suffix.lower(), "application/octet-stream"),
                "Accept-Ranges": "bytes",
                "Cache-Control": "no-store",
            }
            start, end, status = 0, size - 1, 200
            requested = self.headers.get("Range")
            if requested:
                match = _RANGE.match(requested.strip())
                if match and (match.group(1) or match.group(2)):
                    first, last = match.groups()
                    if first:
                        start = int(first)
                        end = min(int(last), size - 1) if last else size - 1
                    else:
                        start = max(size - int(last), 0)
                    if start >= size or start > end:
                        self._send(416, b"", {**headers, "Content-Range": f"bytes */{size}"})
                        return
                    status = 206
                    headers["Content-Range"] = f"bytes {start}-{end}/{size}"
            length = end - start + 1
            self.send_response(status)
            for name, value in headers.items():
                self.send_header(name, value)
            self.send_header("Content-Length", str(length))
            self.end_headers()
            if self.command == "HEAD":
                return
            try:
                with path.open("rb") as source:
                    source.seek(start)
                    left = length
                    while left > 0:
                        chunk = source.read(min(_CHUNK, left))
                        if not chunk:
                            break
                        self.wfile.write(chunk)
                        left -= len(chunk)
            except (BrokenPipeError, ConnectionResetError):
                pass  # the browser cancelled the request

    return Handler


def make_server(session: Session, *, port: int = 0) -> ThreadingHTTPServer:
    server = ThreadingHTTPServer(("127.0.0.1", port), _handler_for(session))
    server.daemon_threads = True
    return server
