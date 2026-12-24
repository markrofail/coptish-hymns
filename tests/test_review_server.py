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

from review_helpers import fixture_string, library_text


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
        text=library_text(),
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
    for name, expected in (("a.mp3", "audio/mpeg"), ("a.flac", "audio/flac"), ("a.m4a", "audio/mp4"), ("a.ogg", "audio/ogg"), ("a.xyz", "application/octet-stream")):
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


# ---- Task 6: audio edge cases, page errors, handler hardening ----


def raw_request(port, method, path, headers=None, body=None):
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
    try:
        conn.request(method, path, body=body, headers=headers or {})
        response = conn.getresponse()
        return response.status, dict(response.getheaders()), response.read()
    finally:
        conn.close()


def test_head_on_audio_has_the_headers_and_no_body(tmp_path):
    session, data = wav_session(tmp_path)
    with running(session) as (_, port):
        status, headers, body = raw_request(port, "HEAD", "/audio")
    assert status == 200 and body == b""
    assert headers["Content-Length"] == str(len(data))
    assert headers["Accept-Ranges"] == "bytes"


def test_suffix_range_returns_the_last_bytes(tmp_path):
    session, data = wav_session(tmp_path)
    with running(session) as (_, port):
        status, headers, body = raw_get(port, "/audio", {"Range": "bytes=-5"})
        assert status == 206 and body == data[-5:]
        assert headers["Content-Range"] == f"bytes {len(data) - 5}-{len(data) - 1}/{len(data)}"
        assert raw_get(port, "/audio", {"Range": "bytes=-0"})[0] == 416


def test_audio_refuses_a_foreign_origin_and_host(tmp_path):
    session, _ = wav_session(tmp_path)
    with running(session) as (_, port):
        assert raw_get(port, "/audio", {"Origin": "http://evil.example"})[0] == 403
        assert raw_get(port, "/audio", {"Host": "evil.example"})[0] == 403
        assert raw_request(port, "HEAD", "/audio", {"Origin": "http://evil.example"})[0] == 403


def test_the_handler_has_a_timeout(tmp_path):
    with running(session_for(tmp_path)) as (server, _):
        assert 0 < server.RequestHandlerClass.timeout <= 60


def test_a_page_build_error_is_a_generic_500(tmp_path, monkeypatch):
    def boom(*args, **kwargs):
        raise RuntimeError(f"cannot open {tmp_path}/secret")

    monkeypatch.setattr("hymnstring.review.server.build_page", boom)
    with running(session_for(tmp_path)) as (_, port):
        status, _, body = raw_get(port, "/")
    assert status == 500
    assert str(tmp_path) not in body.decode("utf-8") and b"secret" not in body


def test_a_cancelled_range_request_prints_no_traceback(tmp_path, capsys):
    import socket
    import time

    big = tmp_path / "big.wav"
    big.write_bytes(b"\x00" * (8 << 20))
    with running(session_for(tmp_path, Recording(path=str(big)))) as (server, port):
        for _ in range(3):
            sock = socket.create_connection(("127.0.0.1", port), timeout=5)
            sock.sendall(f"GET /audio HTTP/1.0\r\nHost: 127.0.0.1:{port}\r\n\r\n".encode())
            sock.recv(10)
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_LINGER, b"\x01\x00\x00\x00\x00\x00\x00\x00")
            sock.close()
        # The server must still answer. Poll, so a loaded CPU only makes this wait longer, never pass unchecked.
        deadline = time.monotonic() + 20
        status = None
        while time.monotonic() < deadline:
            status = raw_get(port, "/")[0]
            if status == 200:
                break
            time.sleep(0.05)
        assert status == 200
    # running() has now shut the server down and joined its thread, so every handler thread is finished.
    server.server_close()
    assert "Traceback" not in capsys.readouterr().err


# ---- Task 6: POST /fix ----

from hymnstring.library import Library
from review_helpers import ascii_fix_of


def post_fix(port, payload, headers=None, raw=None):
    body = raw if raw is not None else json.dumps(payload).encode("utf-8")
    sent = {"Content-Type": "application/json", **(headers or {})}
    status, _, answer = raw_request(port, "POST", "/fix", sent, body)
    try:
        return status, json.loads(answer)
    except ValueError:
        return status, answer


def fix_payload(session, **extra):
    return {"phrase_id": "p1", "after": ascii_fix_of(session.string), "comment": "held longer", "reviewer": "Mark", **extra}


def test_a_good_fix_is_saved_and_the_page_changes(tmp_path):
    session = session_for(tmp_path)
    after = ascii_fix_of(session.string)
    with running(session) as (_, port):
        before_page = raw_get(port, "/")[2]
        status, answer = post_fix(port, fix_payload(session))
        assert status == 200
        assert answer == {"saved": True, "phrase_id": "p1", "notation": after}
        page = raw_get(port, "/")[2]
    entry = Library(tmp_path / "lib").lookup(session.text)
    assert entry.corrections[-1].after == after
    assert entry.corrections[-1].reviewer == "Mark"
    assert session.string.phrases[0].notation == after
    embedded = re.search(r'<script type="application/json" id="session">(.*?)</script>', page.decode("utf-8"), re.S)
    assert page != before_page and json.loads(embedded.group(1))["phrases"]["p1"]["notation"] == after


def test_an_invalid_fix_gets_422_with_the_parsers_message_and_saves_nothing(tmp_path):
    session = session_for(tmp_path)
    original = session.string
    with running(session) as (_, port):
        status, answer = post_fix(port, fix_payload(session, after="2 ^ ("))
    assert status == 422 and answer["error"]
    assert not (tmp_path / "lib").exists() or not any((tmp_path / "lib").iterdir())
    assert session.string == original


def test_a_fix_breaking_a_motif_shape_gets_422(tmp_path):
    from hymnstring.contracts.judgement import HymnString, PhraseString

    session = session_for(tmp_path)
    session.string = HymnString(
        format_version=1,
        phrases=(
            PhraseString(phrase_id="p1", direction="ltr", notation="#1[2 ^ 1] 2"),
            PhraseString(phrase_id="p2", direction="ltr", notation="v #1[2 ^ 1]"),
        ),
    )
    with running(session) as (_, port):
        status, answer = post_fix(port, {"phrase_id": "p2", "after": "v #1[2 ^ 2] 4", "comment": "", "reviewer": "r"})
    assert status == 422 and "motif" in answer["error"]
    assert not (tmp_path / "lib").exists() or not any((tmp_path / "lib").iterdir())


def test_wrong_content_type_415(tmp_path):
    session = session_for(tmp_path)
    with running(session) as (_, port):
        body = json.dumps(fix_payload(session)).encode()
        for kind in ("text/plain", "application/x-www-form-urlencoded", "application/jsonx"):
            assert post_fix(port, None, {"Content-Type": kind}, raw=body)[0] == 415
        assert post_fix(port, fix_payload(session), {"Content-Type": "application/json; charset=utf-8"})[0] == 200


def test_oversize_body_413(tmp_path):
    session = session_for(tmp_path)
    with running(session) as (_, port):
        status, _ = post_fix(port, None, raw=b"{" + b" " * (64 * 1024 + 1) + b"}")
    assert status == 413
    assert not (tmp_path / "lib").exists()


def test_bad_json_400(tmp_path):
    session = session_for(tmp_path)
    with running(session) as (_, port):
        for raw in (b"{nope", b"[]", b'"x"', b"\xff\xfe", b""):
            assert post_fix(port, None, raw=raw)[0] == 400, raw


def test_missing_field_400(tmp_path):
    session = session_for(tmp_path)
    good = fix_payload(session)
    with running(session) as (_, port):
        for name in ("phrase_id", "after", "reviewer"):
            assert post_fix(port, {k: v for k, v in good.items() if k != name})[0] == 400, name
        assert post_fix(port, {**good, "reviewer": ""})[0] == 400
        assert post_fix(port, {**good, "reviewer": "  "})[0] == 400
        assert post_fix(port, {**good, "after": 5})[0] == 400
        assert post_fix(port, {**good, "comment": 5})[0] == 400
        # comment is optional
        assert post_fix(port, {k: v for k, v in good.items() if k != "comment"})[0] == 200


def test_foreign_origin_post_is_403_and_saves_nothing(tmp_path):
    session = session_for(tmp_path)
    original = session.string
    with running(session) as (_, port):
        assert post_fix(port, fix_payload(session), {"Origin": "http://evil.example"})[0] == 403
        assert post_fix(port, fix_payload(session), {"Origin": "null"})[0] == 403
        assert post_fix(port, fix_payload(session), {"Host": "evil.example"})[0] == 403
    assert not (tmp_path / "lib").exists()
    assert session.string == original


def test_other_methods_and_paths_on_fix(tmp_path):
    with running(session_for(tmp_path)) as (_, port):
        assert raw_get(port, "/fix")[0] in (404, 405)
        assert raw_request(port, "POST", "/other", {"Content-Type": "application/json"}, b"{}")[0] == 404


def test_coptic_text_through_json_is_saved_intact(tmp_path):
    session = session_for(tmp_path)
    after = ascii_fix_of(session.string)
    with running(session) as (_, port):
        status, answer = post_fix(port, fix_payload(session, comment="ⲗⲏ ⲁⲙⲏⲛ — ✓"), raw=None)
    assert status == 200 and "ⲗⲏ" in answer["notation"]
    record = Library(tmp_path / "lib").lookup(session.text).corrections[-1]
    assert record.comment == "ⲗⲏ ⲁⲙⲏⲛ — ✓" and record.after == after and "ⲗⲏ" in record.after


def test_two_posts_in_a_row_chain(tmp_path):
    session = session_for(tmp_path)
    first = ascii_fix_of(session.string)
    second = first[:-1] + "8"
    with running(session) as (_, port):
        assert post_fix(port, fix_payload(session))[0] == 200
        assert post_fix(port, {"phrase_id": "p1", "after": second, "comment": "", "reviewer": "r"})[0] == 200
    corrections = Library(tmp_path / "lib").lookup(session.text).corrections
    assert [c.after for c in corrections] == [first, second]
    assert corrections[1].before == corrections[0].after


def test_a_library_error_is_500_and_leaves_the_session_alone(tmp_path):
    session = session_for(tmp_path)
    (tmp_path / "lib").write_text("a file, not a folder")
    original = session.string
    with running(session) as (_, port):
        status, answer = post_fix(port, fix_payload(session))
    assert status == 500 and answer["error"]
    assert str(tmp_path) not in answer["error"]
    assert session.string == original


def test_concurrent_posts_both_land(tmp_path):
    from hymnstring.contracts.judgement import HymnString, PhraseString

    session = session_for(tmp_path)
    session.string = HymnString(
        format_version=1,
        phrases=(
            PhraseString(phrase_id="p1", direction="ltr", notation="2 ^ 2"),
            PhraseString(phrase_id="p2", direction="ltr", notation="3 ^ 3"),
        ),
    )
    results = {}

    def send(phrase_id, after, port):
        results[phrase_id] = post_fix(port, {"phrase_id": phrase_id, "after": after, "comment": "", "reviewer": "r"})[0]

    with running(session) as (_, port):
        threads = [
            threading.Thread(target=send, args=("p1", "2 ^ 4", port)),
            threading.Thread(target=send, args=("p2", "3 ^ 5", port)),
        ]
        for t in threads:
            t.start()
        for t in threads:
            t.join(10)
    assert results == {"p1": 200, "p2": 200}
    corrections = Library(tmp_path / "lib").lookup(session.text).corrections
    assert {c.phrase_id for c in corrections} == {"p1", "p2"}
    assert [p.notation for p in session.string.phrases] == ["2 ^ 4", "3 ^ 5"]


def test_a_fix_in_hazzat_signs_or_with_stray_spaces_is_saved_canonical(tmp_path):
    for variant in ("signs", "spaces"):
        session = session_for(tmp_path / variant)
        ascii_after = ascii_fix_of(session.string)
        if variant == "signs":
            sent = ascii_after.replace("#1[", "①[").replace(" ^ ", " ↑ ").replace(" v ", " ↓ ")
        else:
            sent = "  " + ascii_after.replace(" ", "   ") + "  "
        assert sent != ascii_after
        with running(session) as (_, port):
            status, answer = post_fix(port, fix_payload(session, after=sent))
        assert status == 200, answer
        assert answer["notation"] == ascii_after
        stored = Library(tmp_path / variant / "lib").lookup(session.text).corrections[-1]
        assert stored.after == ascii_after
        assert session.string.phrases[0].notation == ascii_after


def test_every_response_carries_the_isolation_headers(tmp_path):
    session, _ = wav_session(tmp_path)
    with running(session) as (_, port):
        for path, extra in (("/", {}), ("/audio", {}), ("/audio", {"Range": "bytes=0-3"}), ("/nope", {}), ("/", {"Host": "evil.example"})):
            headers = raw_get(port, path, extra)[1]
            assert headers["Cross-Origin-Resource-Policy"] == "same-origin", path
            assert headers["Content-Security-Policy"] == "frame-ancestors 'none'", path


from hymnstring.library import LibraryError
from hymnstring.review.fixes import FixRefused
from hymnstring.review.server import save_fix


def _entry_json(session):
    return (session.library_root / library_text().fingerprint.removeprefix("sha256:") / "entry.json").read_text("utf-8")


def test_save_fix_saves_what_the_page_saves(tmp_path):
    page, direct = session_for(tmp_path / "page"), session_for(tmp_path / "direct")
    with running(page) as (_, port):
        assert post_fix(port, fix_payload(page))[0] == 200
    record, notation = save_fix(direct, **fix_payload(direct))
    assert _entry_json(page) == _entry_json(direct)
    assert direct.string == page.string and notation == ascii_fix_of(fixture_string())
    assert record.reviewer == "Mark" and record.caused_by is None


def test_save_fix_refused_changes_nothing(tmp_path):
    session = session_for(tmp_path)
    original = session.string
    with pytest.raises(FixRefused):
        save_fix(session, phrase_id="p1", after="2 ^ (", comment="", reviewer="Mark")
    assert session.string == original and not (tmp_path / "lib").exists()


def test_save_fix_library_failure_keeps_the_string(tmp_path):
    (tmp_path / "lib").write_text("a file, not a folder", "utf-8")
    session = session_for(tmp_path)
    original = session.string
    with pytest.raises((LibraryError, OSError)):
        save_fix(session, **fix_payload(session))
    assert session.string == original


# ---- Slice D addendum, Task 9: the recording on fixes, and "Mark as right" ----

from hymnstring.review.fixes import FixRefused
from hymnstring.review.server import approve, save_fix

DIGEST = "ab" * 32


def post_to(port, path, payload, headers=None):
    sent = {"Content-Type": "application/json", **(headers or {})}
    status, _, answer = raw_request(port, "POST", path, sent, json.dumps(payload).encode("utf-8"))
    try:
        return status, json.loads(answer)
    except ValueError:
        return status, answer


def recorded_session(tmp_path):
    session = session_for(tmp_path)
    session.recording_sha256 = DIGEST
    return session


def test_save_fix_stores_the_recording(tmp_path):
    session = session_for(tmp_path)
    record, _ = save_fix(
        session, phrase_id="p1", after=ascii_fix_of(session.string), comment="", reviewer="Mark", recording=DIGEST
    )
    assert record.recording == DIGEST
    assert Library(tmp_path / "lib").lookup(session.text).corrections[-1].recording == DIGEST


def test_save_fix_without_a_recording_stores_none(tmp_path):
    session = session_for(tmp_path)
    record, _ = save_fix(session, phrase_id="p1", after=ascii_fix_of(session.string), comment="", reviewer="Mark")
    assert record.recording is None


def test_approve_stores_the_current_notation_with_the_recording(tmp_path):
    session = session_for(tmp_path)
    approval = approve(session, phrase_id="p1", reviewer="Mark", recording=DIGEST)
    assert approval.notation == session.string.phrases[0].notation
    assert approval.recording == DIGEST and approval.reviewer == "Mark"
    assert Library(tmp_path / "lib").lookup(session.text).approvals[-1] == approval


def test_approve_after_a_fix_stores_the_fixed_notation(tmp_path):
    session = session_for(tmp_path)
    after = ascii_fix_of(session.string)
    save_fix(session, phrase_id="p1", after=after, comment="", reviewer="Mark", recording=DIGEST)
    approval = approve(session, phrase_id="p1", reviewer="Mark", recording=DIGEST)
    assert approval.notation == after


def test_approve_refuses_an_unknown_phrase_and_a_session_without_a_library(tmp_path):
    session = session_for(tmp_path)
    with pytest.raises(FixRefused):
        approve(session, phrase_id="nope", reviewer="Mark", recording=DIGEST)
    session.library_root = None
    with pytest.raises(FixRefused):
        approve(session, phrase_id="p1", reviewer="Mark", recording=DIGEST)


def test_post_approve_works_and_a_post_fix_carries_the_recording(tmp_path):
    session = recorded_session(tmp_path)
    with running(session) as (_, port):
        status, answer = post_to(port, "/approve", {"phrase_id": "p1", "reviewer": "Mark"})
        assert status == 200 and answer["approved"] is True and answer["phrase_id"] == "p1"
        assert post_to(port, "/fix", fix_payload(session))[0] == 200
    entry = Library(tmp_path / "lib").lookup(session.text)
    assert entry.approvals[-1].recording == DIGEST
    assert entry.corrections[-1].recording == DIGEST


def test_post_approve_refuses_a_foreign_origin(tmp_path):
    session = recorded_session(tmp_path)
    with running(session) as (_, port):
        status, _ = post_to(port, "/approve", {"phrase_id": "p1", "reviewer": "Mark"}, {"Origin": "http://evil.example"})
        assert status == 403
    assert not (tmp_path / "lib").exists()


def test_post_approve_bad_bodies(tmp_path):
    session = recorded_session(tmp_path)
    with running(session) as (_, port):
        assert post_to(port, "/approve", {"phrase_id": "p1", "reviewer": " "})[0] == 400
        assert post_to(port, "/approve", {"phrase_id": 3, "reviewer": "Mark"})[0] == 400
        assert post_to(port, "/approve", {"phrase_id": "zz", "reviewer": "Mark"})[0] == 422


def test_without_a_recording_the_button_is_absent_and_approve_answers_400(tmp_path):
    session = session_for(tmp_path)
    with running(session) as (_, port):
        assert b'class="approve"' not in raw_get(port, "/")[2]
        status, answer = post_to(port, "/approve", {"phrase_id": "p1", "reviewer": "Mark"})
        assert status == 400 and answer["error"]
    assert not (tmp_path / "lib").exists()


def test_with_a_recording_the_page_has_a_button_per_phrase(tmp_path):
    session = recorded_session(tmp_path)
    with running(session) as (_, port):
        page = raw_get(port, "/")[2].decode("utf-8")
    assert page.count('class="approve"') == len(session.string.phrases) and "Mark as right" in page


def test_a_failed_approve_says_the_phrase_could_not_be_marked_and_a_failed_fix_says_fix(tmp_path, monkeypatch):
    import hymnstring.review.server as server_module

    def boom(*args, **kwargs):
        raise RuntimeError("boom")

    monkeypatch.setattr(server_module, "approve", boom)
    monkeypatch.setattr(server_module, "save_fix", boom)
    session = recorded_session(tmp_path)
    with running(session) as (_, port):
        status, answer = post_to(port, "/approve", {"phrase_id": "p1", "reviewer": "Mark"})
        assert status == 500 and answer["error"] == "the phrase could not be marked as right"
        status, answer = post_to(port, "/fix", {"phrase_id": "p1", "after": "x", "comment": "", "reviewer": "Mark"})
        assert status == 500 and answer["error"] == "the fix could not be saved"
