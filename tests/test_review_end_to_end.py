"""The review page's Done-when: a fix made on the page appears in the next run's library lookup.

The server and the lookup are separate processes, so nothing is shared but the library folder."""

import json
import signal
import subprocess
import sys
import urllib.error
import urllib.request
from contextlib import contextmanager
from pathlib import Path

from review_helpers import ascii_fix_of, fixture_string, library_text

ROOT = Path(__file__).parent.parent
FIXTURES = ROOT / "fixtures" / "contracts"


def make_inputs(tmp_path):
    wav = tmp_path / "tiny.wav"
    wav.write_bytes(b"RIFFxxxx")
    data = json.loads((FIXTURES / "render_input.json").read_text("utf-8"))
    data["out_path"] = str(tmp_path / "out" / "page.html")
    data["recording"] = {"path": str(wav)}
    (tmp_path / "in.json").write_text(json.dumps(data), "utf-8")
    (tmp_path / "text.json").write_text(library_text().model_dump_json(), "utf-8")
    return tmp_path / "in.json", tmp_path / "text.json"


@contextmanager
def server(tmp_path, library):
    in_path, text_path = make_inputs(tmp_path)
    proc = subprocess.Popen(
        [sys.executable, "-m", "hymnstring.review", "--in", str(in_path), "--text", str(text_path),
         "--library", str(library), "--port", "0"],
        cwd=ROOT, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
    )
    try:
        url = proc.stdout.readline().strip()
        assert url.startswith("http://127.0.0.1:"), proc.stderr.read() if proc.poll() is not None else url
        yield url
    finally:
        if proc.poll() is None:
            proc.send_signal(signal.SIGINT)
            try:
                proc.wait(10)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait()
        proc.stdout.close()
        proc.stderr.close()


def post(url, after, reviewer="Mark", comment="held longer"):
    request = urllib.request.Request(
        url + "fix",
        data=json.dumps({"phrase_id": "p1", "after": after, "comment": comment, "reviewer": reviewer}).encode(),
        headers={"Content-Type": "application/json", "Origin": url.rstrip("/")},
    )
    try:
        with urllib.request.urlopen(request, timeout=10) as response:
            return response.status, json.load(response)
    except urllib.error.HTTPError as error:
        return error.code, json.load(error)


def lookup(tmp_path, library):
    """A fresh process, as the next run would be."""
    done = subprocess.run(
        [sys.executable, "-m", "hymnstring.library", "lookup", "--text", str(tmp_path / "text.json"),
         "--library", str(library)],
        cwd=ROOT, capture_output=True, text=True, timeout=60,
    )
    assert done.returncode == 0, done.stderr
    return json.loads(done.stdout)


def test_a_fix_made_on_the_page_appears_in_the_next_runs_library_lookup(tmp_path):
    library = tmp_path / "lib"
    after = ascii_fix_of(fixture_string())
    with server(tmp_path, library) as url:
        status, answer = post(url, after)
        assert status == 200 and answer["saved"] is True
    entry = lookup(tmp_path, library)
    assert [(c["phrase_id"], c["after"], c["reviewer"]) for c in entry["corrections"]] == [("p1", after, "Mark")]


def test_an_invalid_fix_leaves_the_next_lookup_empty(tmp_path):
    library = tmp_path / "lib"
    with server(tmp_path, library) as url:
        status, answer = post(url, "2 ^ (")
        assert status == 422 and answer["error"]
    assert lookup(tmp_path, library) is None


def test_a_second_run_sees_the_first_runs_fix(tmp_path):
    library = tmp_path / "lib"
    first = ascii_fix_of(fixture_string())
    with server(tmp_path, library) as url:
        assert post(url, first, reviewer="Mark")[0] == 200
    second = first[:-1] + "8"
    with server(tmp_path, library) as url:  # a restart: the page starts again from the original string
        assert post(url, second, reviewer="Mina")[0] == 200
    entry = lookup(tmp_path, library)
    assert [(c["after"], c["reviewer"]) for c in entry["corrections"]] == [(first, "Mark"), (second, "Mina")]
