import http.client
import json
import re
import threading
import urllib.error
import urllib.request
import wave
from contextlib import contextmanager
from pathlib import Path

import pytest

from hymnstring.contracts.audio import Recording, SyllableTime, SyllableTimes
from hymnstring.review.server import Session, make_server

from review_helpers import fixture_string, fixture_text


def make_wav(path: Path) -> bytes:
    with wave.open(str(path), "wb") as out:
        out.setnchannels(1)
        out.setsampwidth(2)
        out.setframerate(8000)
        out.writeframes(b"\x00\x00" * 8000)
    return path.read_bytes()


def session_for(tmp_path, recording=None, times=None):
    return Session(
        string=fixture_string(),
        text=fixture_text(),
        library_root=tmp_path / "lib",
        report=None,
        recording=recording,
        syllable_times=times,
    )


@contextmanager
def running(session):
    server = make_server(session)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield server, server.server_address[1]
    finally:
        server.shutdown()
        server.server_close()
        thread.join(5)
        assert not thread.is_alive()


def raw_get(port, path, headers=None):
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
    try:
        conn.request("GET", path, headers=headers or {})
        response = conn.getresponse()
        return response.status, dict(response.getheaders()), response.read()
    finally:
        conn.close()


def wav_session(tmp_path):
    wav = tmp_path / "rec.wav"
    data = make_wav(wav)
    return session_for(tmp_path, Recording(path=str(wav))), data


def test_binds_to_loopback_only(tmp_path):
    import inspect

    assert "host" not in inspect.signature(make_server).parameters
    with running(session_for(tmp_path)) as (server, port):
        assert server.server_address[0] == "127.0.0.1"
        assert port > 0


def test_get_root_returns_the_page(tmp_path):
    with running(session_for(tmp_path)) as (_, port):
        status, headers, body = raw_get(port, "/")
    assert status == 200
    assert headers["Content-Type"].startswith("text/html")
    assert headers["Cache-Control"] == "no-store"
    assert b'id="session"' in body and b'data-phrase="p1"' in body


def test_page_is_rebuilt_from_the_current_string(tmp_path):
    session = session_for(tmp_path)
    with running(session) as (_, port):
        first = raw_get(port, "/")[2]
        old = session.string.phrases[0].notation
        new = old[:-1] + "6"
        phrases = (session.string.phrases[0].model_copy(update={"notation": new}),) + session.string.phrases[1:]
        with session.lock:
            session.string = session.string.model_copy(
                update={"phrases": phrases, "text": session.string.text.replace(old, new)}
            )
        second = raw_get(port, "/")[2]
    assert first != second


def test_page_does_not_leak_the_filesystem_path_over_http(tmp_path):
    session, _ = wav_session(tmp_path)
    with running(session) as (_, port):
        body = raw_get(port, "/")[2].decode("utf-8")
    raw = re.search(r'<script type="application/json" id="session">(.*?)</script>', body, re.S).group(1)
    data = json.loads(raw)
    assert not data.get("audio_file_url")
    assert str(tmp_path) not in body and "file://" not in raw


def test_audio_full_and_range(tmp_path):
    session, data = wav_session(tmp_path)
    with running(session) as (_, port):
        status, headers, body = raw_get(port, "/audio")
        assert status == 200 and body == data
        assert headers["Accept-Ranges"] == "bytes"
        assert headers["Content-Type"] == "audio/wav"
        status, headers, body = raw_get(port, "/audio", {"Range": "bytes=10-19"})
        assert status == 206 and body == data[10:20] and len(body) == 10
        assert headers["Content-Range"] == f"bytes 10-19/{len(data)}"
        status, headers, body = raw_get(port, "/audio", {"Range": "bytes=100-"})
        assert status == 206 and body == data[100:]
        assert headers["Content-Range"] == f"bytes 100-{len(data) - 1}/{len(data)}"
        status, headers, _ = raw_get(port, "/audio", {"Range": f"bytes={len(data) + 5}-{len(data) + 9}"})
        assert status == 416
        assert headers["Content-Range"] == f"bytes */{len(data)}"


def test_audio_content_type_by_extension(tmp_path):
    for name, expected in (("a.mp3", "audio/mpeg"), ("a.flac", "application/octet-stream")):
        path = tmp_path / name
        path.write_bytes(b"abc")
        with running(session_for(tmp_path, Recording(path=str(path)))) as (_, port):
            assert raw_get(port, "/audio")[1]["Content-Type"] == expected


def test_missing_audio_is_404(tmp_path):
    with running(session_for(tmp_path)) as (_, port):
        assert raw_get(port, "/audio")[0] == 404
    gone = session_for(tmp_path, Recording(path=str(tmp_path / "gone.wav")))
    with running(gone) as (_, port):
        assert raw_get(port, "/audio")[0] == 404


def test_foreign_host_header_is_refused(tmp_path):
    with running(session_for(tmp_path)) as (_, port):
        for path in ("/", "/audio"):
            assert raw_get(port, path, {"Host": "evil.example"})[0] == 403
            assert raw_get(port, path, {"Host": f"evil.example:{port}"})[0] == 403
            assert raw_get(port, path, {"Host": "127.0.0.1"})[0] == 403
        assert raw_get(port, "/", {"Host": f"localhost:{port}"})[0] == 200
        assert raw_get(port, "/", {"Host": f"127.0.0.1:{port}"})[0] == 200


def test_foreign_origin_is_refused(tmp_path):
    with running(session_for(tmp_path)) as (_, port):
        for origin in ("http://evil.example", "https://127.0.0.1:%d" % port, "null", "http://127.0.0.1:1"):
            assert raw_get(port, "/", {"Origin": origin})[0] == 403
        assert raw_get(port, "/", {"Origin": f"http://127.0.0.1:{port}"})[0] == 200
        assert raw_get(port, "/", {"Origin": f"http://localhost:{port}"})[0] == 200


def test_unknown_path_is_404(tmp_path):
    with running(session_for(tmp_path)) as (_, port):
        assert raw_get(port, "/nope")[0] == 404
        assert raw_get(port, "/audio/x")[0] == 404
        with pytest.raises(urllib.error.HTTPError) as err:
            urllib.request.urlopen(f"http://127.0.0.1:{port}/etc/passwd")
        assert err.value.code == 404
        err.value.close()
