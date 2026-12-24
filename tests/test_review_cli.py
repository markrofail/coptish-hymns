import json
import re
import signal
import subprocess
import sys
import urllib.request
from pathlib import Path

from hymnstring.library import Library

from review_helpers import fixture_text, library_text

ROOT = Path(__file__).parent.parent
FIXTURES = ROOT / "fixtures" / "contracts"


def run_cli(*args, **kwargs):
    return subprocess.Popen(
        [sys.executable, "-m", "hymnstring.review", *map(str, args)],
        cwd=ROOT,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        **kwargs,
    )


def run_once(*args):
    """Runs a command that must exit by itself; subprocess.run kills the child on timeout."""
    return subprocess.run(
        [sys.executable, "-m", "hymnstring.review", *map(str, args)],
        cwd=ROOT, capture_output=True, text=True, timeout=20,
    )


def files(tmp_path):
    wav = tmp_path / "rec.wav"
    wav.write_bytes(b"RIFFxxxx")
    data = json.loads((FIXTURES / "render_input.json").read_text("utf-8"))
    data["out_path"] = str(tmp_path / "out" / "page.html")
    data["recording"] = {"path": str(wav)}
    (tmp_path / "in.json").write_text(json.dumps(data), "utf-8")
    (tmp_path / "text.json").write_text(library_text().model_dump_json(), "utf-8")
    return tmp_path / "in.json", tmp_path / "text.json"


def test_serves_prints_one_url_line_and_stops_on_ctrl_c(tmp_path):
    in_path, text_path = files(tmp_path)
    proc = run_cli("--in", in_path, "--text", text_path, "--library", tmp_path / "lib")
    try:
        line = proc.stdout.readline()
        assert re.fullmatch(r"http://127\.0\.0\.1:\d+/\n", line), line
        with urllib.request.urlopen(line.strip(), timeout=5) as response:
            assert response.status == 200 and b'data-phrase="p1"' in response.read()
        assert (tmp_path / "out" / "page.html").is_file()  # the local file is written too
        proc.send_signal(signal.SIGINT)
        assert proc.wait(10) == 0
        assert "Traceback" not in proc.stderr.read()
    finally:
        if proc.poll() is None:
            proc.kill()
            proc.wait()
        proc.stdout.close()
        proc.stderr.close()


def test_a_fix_made_through_the_cli_server_is_found_by_the_next_lookup(tmp_path):
    in_path, text_path = files(tmp_path)
    lib = tmp_path / "lib"
    proc = run_cli("--in", in_path, "--text", text_path, "--library", lib)
    try:
        url = proc.stdout.readline().strip()
        notation = json.loads(in_path.read_text("utf-8"))["string"]["phrases"][0]["notation"]
        after = notation[:-1] + "6"
        request = urllib.request.Request(
            url + "fix",
            data=json.dumps({"phrase_id": "p1", "after": after, "comment": "", "reviewer": "Mark"}).encode(),
            headers={"Content-Type": "application/json"},
        )
        with urllib.request.urlopen(request, timeout=5) as response:
            assert json.load(response)["saved"] is True
        proc.send_signal(signal.SIGINT)
        proc.wait(10)
    finally:
        if proc.poll() is None:
            proc.kill()
            proc.wait()
        proc.stdout.close()
        proc.stderr.close()
    assert Library(lib).lookup(library_text()).corrections[-1].after == after


def test_a_bad_file_exits_2_with_one_line(tmp_path):
    in_path, text_path = files(tmp_path)
    for bad, args in (
        (in_path, ("--in", tmp_path / "missing.json", "--text", text_path)),
        (in_path, ("--in", text_path, "--text", text_path)),  # not a RenderInput
        (in_path, ("--in", in_path, "--text", in_path)),  # not a PreparedText
    ):
        proc = run_once(*args, "--library", tmp_path / "lib")
        out, err = proc.stdout, proc.stderr
        assert proc.returncode == 2 and out == ""
        assert len(err.strip().splitlines()) == 1, err


def test_a_fingerprint_the_library_would_refuse_exits_2_before_serving(tmp_path):
    in_path, text_path = files(tmp_path)
    bad = fixture_text()  # its fingerprint is "demo-fingerprint", which names no library folder
    (tmp_path / "bad.json").write_text(bad.model_dump_json(), "utf-8")
    proc = run_once("--in", in_path, "--text", tmp_path / "bad.json", "--library", tmp_path / "lib")
    out, err = proc.stdout, proc.stderr
    assert proc.returncode == 2 and out == ""
    assert len(err.strip().splitlines()) == 1 and "fingerprint" in err and "Traceback" not in err
    assert not (tmp_path / "lib").exists()


def test_an_unwritable_out_path_exits_2_with_one_line(tmp_path):
    in_path, text_path = files(tmp_path)
    blocker = tmp_path / "blocker"
    blocker.write_text("a file, not a folder", "utf-8")
    data = json.loads(in_path.read_text("utf-8"))
    data["out_path"] = str(blocker / "page.html")
    in_path.write_text(json.dumps(data), "utf-8")
    proc = run_once("--in", in_path, "--text", text_path, "--library", tmp_path / "lib")
    out, err = proc.stdout, proc.stderr
    assert proc.returncode == 2 and out == ""
    assert len(err.strip().splitlines()) == 1 and "Traceback" not in err


def test_a_privileged_port_exits_2_with_one_line(tmp_path):
    in_path, text_path = files(tmp_path)
    proc = run_once("--in", in_path, "--text", text_path, "--library", tmp_path / "lib", "--port", 80)
    assert proc.returncode == 2 and proc.stdout == ""
    assert len(proc.stderr.strip().splitlines()) == 1 and "1024" in proc.stderr


def test_a_malformed_recording_exits_2(tmp_path):
    in_path, text_path = files(tmp_path)
    for bad in ("xyz", "AB" * 32, "ab" * 31):
        done = run_once("--in", in_path, "--text", text_path, "--library", tmp_path / "lib", "--recording", bad)
        assert done.returncode == 2 and "--recording" in done.stderr


def _digest(path):
    import hashlib

    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def test_a_recording_digest_matching_the_served_audio_is_accepted(tmp_path):
    in_path, text_path = files(tmp_path)
    proc = run_cli("--in", in_path, "--text", text_path, "--library", tmp_path / "lib",
                   "--recording", _digest(tmp_path / "rec.wav"))
    try:
        line = proc.stdout.readline()
        assert re.fullmatch(r"http://127\.0\.0\.1:\d+/\n", line), line
        proc.send_signal(signal.SIGINT)
        assert proc.wait(10) == 0
    finally:
        if proc.poll() is None:
            proc.kill()
            proc.wait()
        proc.stdout.close()
        proc.stderr.close()


def test_a_recording_digest_of_other_audio_exits_2(tmp_path):
    in_path, text_path = files(tmp_path)
    done = run_once("--in", in_path, "--text", text_path, "--library", tmp_path / "lib", "--recording", "ab" * 32)
    assert done.returncode == 2 and done.stdout == ""
    assert len(done.stderr.strip().splitlines()) == 1 and "--recording" in done.stderr and "Traceback" not in done.stderr


def test_a_recording_digest_with_a_missing_audio_file_exits_2(tmp_path):
    in_path, text_path = files(tmp_path)
    digest = _digest(tmp_path / "rec.wav")
    (tmp_path / "rec.wav").unlink()
    done = run_once("--in", in_path, "--text", text_path, "--library", tmp_path / "lib", "--recording", digest)
    assert done.returncode == 2 and done.stdout == ""
    assert len(done.stderr.strip().splitlines()) == 1 and "--recording" in done.stderr and "Traceback" not in done.stderr
