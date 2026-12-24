"""The app's HTTP routes, on port 0 with a Runner built on the fake launcher (no Claude, no real pipeline)."""

import fcntl
import http.client
import json
import signal
import threading
from pathlib import Path
from urllib.parse import quote

import pytest

from hymnstring.app import jobs
from hymnstring.app.__main__ import main
from hymnstring.app.jobs import Runner
from hymnstring.app.server import make_server
from hymnstring.slice_c.progress import STAGES
from hymnstring.text import prepare

from tests.slice_c_helpers import fixture_text, recorded_store, tiny_wav
from tests.test_app_jobs import Launcher, group_signal

JSON = {"Content-Type": "application/json"}
BINARY = {"Content-Type": "application/octet-stream"}


@pytest.fixture
def app(tmp_path):
    launcher = Launcher()
    store = recorded_store(tmp_path, prepare(fixture_text()))
    runner = Runner(tmp_path / "app", store=store, library=None, launch=launcher, signal_group=group_signal,
                    term_after_s=0.05, kill_after_s=0.05, review_wait_s=1.0)
    server = make_server(runner, tmp_path / "app")
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    yield server.server_address[1], runner, launcher, tmp_path
    server.shutdown()
    thread.join(5)
    server.server_close()
    runner.close()


def call(port, method, path, body=None, headers=None):
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
    try:
        conn.request(method, path, body=body, headers=headers or {})
        response = conn.getresponse()
        data = response.read()
        return response.status, dict(response.getheaders()), data
    finally:
        conn.close()


def post_json(port, path, payload):
    status, headers, data = call(port, "POST", path, json.dumps(payload).encode("utf-8"), JSON)
    return status, json.loads(data)


def upload(port, tmp_path, name="hymn.wav"):
    wav = tiny_wav(tmp_path / "src.wav", 0.5)
    status, _, data = call(port, "POST", "/api/audio", wav.read_bytes(),
                           {**BINARY, "X-File-Name": quote(name)})
    assert status == 200, data
    return json.loads(data)["upload"]


def test_foreign_host_and_origin_refused(app):
    port = app[0]
    assert call(port, "GET", "/", headers={"Host": "evil.example"})[0] == 403
    assert call(port, "GET", "/api/status", headers={"Origin": "http://evil.example"})[0] == 403
    assert call(port, "POST", "/api/cancel", b"{}", {**JSON, "Origin": "http://evil.example"})[0] == 403


def test_wrong_content_type_415(app):
    port = app[0]
    assert call(port, "POST", "/api/check", b"{}", {"Content-Type": "text/plain"})[0] == 415
    assert call(port, "POST", "/api/audio", b"x", {"Content-Type": "application/json", "X-File-Name": "a.wav"})[0] == 415


def test_missing_length_411(app):
    conn = http.client.HTTPConnection("127.0.0.1", app[0], timeout=10)
    try:
        conn.putrequest("POST", "/api/audio")
        conn.putheader("Content-Type", "application/octet-stream")
        conn.putheader("X-File-Name", "a.wav")
        conn.endheaders()
        assert conn.getresponse().status == 411
    finally:
        conn.close()


def test_audio_over_cap_413(app, monkeypatch):
    port, _, _, tmp_path = app
    monkeypatch.setattr(jobs, "MAX_AUDIO_BYTES", 100)
    status, _, _ = call(port, "POST", "/api/audio", b"x" * 500, {**BINARY, "X-File-Name": "a.wav"})
    assert status == 413
    incoming = tmp_path / "app" / ".incoming"
    assert not incoming.exists() or list(incoming.iterdir()) == []


def test_bad_suffix_400(app):
    status, _, data = call(app[0], "POST", "/api/audio", b"abc", {**BINARY, "X-File-Name": "notes.txt"})
    assert status == 400 and b"the recording must be" in data


def test_upload_check_run_status(app):
    port, runner, launcher, tmp_path = app
    token = upload(port, tmp_path, "My hymn ⲁ.WAV")
    hymn = fixture_text()
    status, body = post_json(port, "/api/check", {"upload": token, "text": hymn.text})
    assert status == 200
    lines = len(prepare(hymn).lines)
    assert body["estimate"] == {"lines": lines, "pronunciation_calls": 0, "claude_cap": jobs.MAX_TRIES * lines,
                                "rules_cap": 0, "claude_typical": -(-107 * lines // 100)}
    status, started = post_json(port, "/api/run", {"job": body["job"], "writer": "baseline"})
    assert status == 202
    argv = launcher.pipeline_argvs()[0]
    assert argv[argv.index("--max-calls") + 1] == "0"
    status, headers, data = call(port, "GET", "/api/status")
    state = json.loads(data)
    assert status == 200 and headers["Cache-Control"] == "no-store"
    assert state["state"] == "running" and state["job"] == body["job"]
    assert [s["stage"] for s in state["steps"]] == list(STAGES)
    assert [s["label"] for s in state["steps"]] == [jobs.LABELS[s] for s in STAGES]
    assert post_json(port, "/api/run", {"job": body["job"], "writer": "baseline"})[0] == 409
    assert post_json(port, "/api/check", {"upload": token, "text": hymn.text})[0] == 409
    assert post_json(port, "/api/cancel", {})[0] == 202
    runner.wait(5)
    assert post_json(port, "/api/cancel", {})[0] == 409


def test_resume_refused_when_nothing_to_resume(app):
    status, body = post_json(app[0], "/api/resume", {})
    assert status == 409 and body["error"]


def test_check_bad_text_400(app):
    port, _, _, tmp_path = app
    token = upload(port, tmp_path)
    first = fixture_text().text.splitlines()[0]
    status, body = post_json(port, "/api/check", {"upload": token, "text": f"{first}\nhello world"})
    assert status == 400 and body["error"].startswith("the text: line")


def test_unknown_upload_and_job_404(app):
    port = app[0]
    assert post_json(port, "/api/check", {"upload": "0" * 32, "text": "ⲁ"})[0] == 404
    assert post_json(port, "/api/check", {"upload": "../../etc/passwd", "text": "ⲁ"})[0] == 404
    assert post_json(port, "/api/run", {"job": "0" * 16, "writer": "claude"})[0] == 404
    assert post_json(port, "/api/run", {"job": "../..", "writer": "claude"})[0] == 404
    assert post_json(port, "/api/run", {"job": "0" * 16, "writer": "other"})[0] == 400


def test_page_has_the_fields(app):
    port = app[0]
    status, headers, data = call(port, "GET", "/")
    page = data.decode("utf-8")
    assert status == 200 and page.count('type="file"') == 2 and "<textarea" in page
    assert 'accept=".mp3,.wav,.flac,.m4a,.ogg"' in page
    for path, kind in (("/", "text/html"), ("/app.js", "text/javascript"), ("/app.css", "text/css"),
                       ("/api/status", "application/json"), ("/nope", "text/plain")):
        status, headers, _ = call(port, "GET", path)
        assert headers["Cross-Origin-Resource-Policy"] == "same-origin"
        assert headers["Content-Security-Policy"] == "frame-ancestors 'none'"
        assert headers["Content-Type"].startswith(kind)
        assert status == (404 if path == "/nope" else 200)
    assert "innerHTML" not in call(port, "GET", "/app.js")[2].decode("utf-8")


def test_cli_no_browser_prints_address(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("HYMNSTRING_WORK", str(tmp_path))
    monkeypatch.setenv("HYMNSTRING_LLM_STORE", str(tmp_path / "llm"))
    ready = threading.Event()
    box = []
    code = []

    def on_ready(server):
        box.append(server)
        ready.set()

    thread = threading.Thread(target=lambda: code.append(main(["--no-browser", "--port", "0"], on_ready)))
    thread.start()
    assert ready.wait(10)
    port = box[0].server_address[1]
    assert call(port, "GET", "/api/status")[0] == 200
    box[0].shutdown()
    thread.join(10)
    assert code == [0]
    lines = capsys.readouterr().out.strip().splitlines()
    assert lines == [f"http://127.0.0.1:{port}/"]


def test_cancel_and_resume_need_json(app):
    port = app[0]
    for route in ("/api/cancel", "/api/resume"):
        assert call(port, "POST", route, b"{}", {"Content-Type": "text/plain"})[0] == 415


def test_short_upload_leaves_nothing_and_no_traceback(app, capfd):
    port, _, _, tmp_path = app
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
    conn.putrequest("POST", "/api/audio")
    for name, value in {**BINARY, "X-File-Name": "a.wav", "Content-Length": "1000"}.items():
        conn.putheader(name, value)
    conn.endheaders()
    conn.send(b"only a few bytes")
    conn.close()
    incoming = tmp_path / "app" / ".incoming"
    for _ in range(100):
        if incoming.is_dir() and not list(incoming.iterdir()):
            break
        threading.Event().wait(0.05)
    assert not list(incoming.iterdir())
    assert "Traceback" not in capfd.readouterr().err


def test_page_offers_only_what_the_server_accepts(app):
    page = call(app[0], "GET", "/")[2].decode("utf-8")
    assert "audio/*" not in page
    script = call(app[0], "GET", "/app.js")[2].decode("utf-8")
    assert "the recording must be .mp3, .wav, .flac, .m4a or .ogg" in script


def test_a_failed_check_removes_a_job_that_never_ran(app):
    port, _, _, tmp_path = app
    token = upload(port, tmp_path)
    first = fixture_text().text.splitlines()[0]
    assert post_json(port, "/api/check", {"upload": token, "text": f"{first}\nhello world"})[0] == 400
    assert [p for p in (tmp_path / "app").iterdir() if p.name != ".incoming"] == []


def test_cli_installs_signal_handlers_and_restores_them(tmp_path, monkeypatch):
    monkeypatch.setenv("HYMNSTRING_WORK", str(tmp_path))
    monkeypatch.setenv("HYMNSTRING_LLM_STORE", str(tmp_path / "llm"))
    before = {s: signal.getsignal(s) for s in (signal.SIGTERM, signal.SIGHUP)}
    seen = {}

    def on_ready(server):
        seen.update({s: signal.getsignal(s) for s in before})
        raise KeyboardInterrupt  # as the handlers would

    assert main(["--no-browser"], on_ready) == 0
    for sig in before:
        assert seen[sig] not in (before[sig], signal.SIG_DFL, signal.SIG_IGN)
        with pytest.raises(KeyboardInterrupt):
            seen[sig](sig, None)
        assert signal.getsignal(sig) == before[sig]


def test_a_second_start_reports_the_first(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("HYMNSTRING_WORK", str(tmp_path))
    opened = []
    monkeypatch.setattr("hymnstring.app.__main__.webbrowser.open", opened.append)
    root = tmp_path / "app"
    root.mkdir()
    with (root / "app.lock").open("w", encoding="utf-8") as first:
        fcntl.flock(first, fcntl.LOCK_EX | fcntl.LOCK_NB)
        first.write("http://127.0.0.1:4321/")
        first.flush()
        started = []
        monkeypatch.setattr("hymnstring.app.__main__.make_server", lambda *a, **k: started.append(1))
        assert main([], lambda server: started.append(server)) == 0
        assert capsys.readouterr().out.strip() == "the app is already running at http://127.0.0.1:4321/"
        assert opened == ["http://127.0.0.1:4321/"] and started == []
        assert main(["--no-browser"]) == 0 and opened == ["http://127.0.0.1:4321/"]
    capsys.readouterr()


def test_startup_clears_leftover_uploads(tmp_path, monkeypatch):
    monkeypatch.setenv("HYMNSTRING_WORK", str(tmp_path))
    monkeypatch.setenv("HYMNSTRING_LLM_STORE", str(tmp_path / "llm"))
    old = tmp_path / "app" / ".incoming"
    old.mkdir(parents=True)
    (old / "x.wav").write_bytes(b"left")
    assert main(["--no-browser"], lambda server: (_ for _ in ()).throw(KeyboardInterrupt)) == 0
    assert not (old / "x.wav").exists()
