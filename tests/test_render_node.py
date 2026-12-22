import json
import subprocess
import sys
from pathlib import Path

from hymnstring.contracts import HymnString

FIXTURE = Path(__file__).parent.parent / "fixtures" / "contracts" / "render_input.json"


def run_render(payload):
    return subprocess.run(
        [sys.executable, "-m", "hymnstring.nodes.render"],
        input=json.dumps(payload),
        capture_output=True,
        text=True,
        encoding="utf-8",
    )


def test_render_writes_the_page_and_returns_its_path(tmp_path):
    out = tmp_path / "not" / "yet" / "page.html"  # the folder doesn't exist
    payload = json.loads(FIXTURE.read_text(encoding="utf-8"))
    payload["out_path"] = str(out)

    done = run_render(payload)

    assert done.returncode == 0, done.stderr
    assert json.loads(done.stdout) == {"html_path": str(out)}
    page = out.read_text(encoding="utf-8")
    assert page.count('class="bead"') == 13
    assert "ⲗⲟⲩ" in page


def test_fixture_string_is_valid():
    payload = json.loads(FIXTURE.read_text(encoding="utf-8"))
    string = HymnString.model_validate(payload["string"])

    assert string.text.startswith("p1 ltr: #1[ⲁ:2")


def test_empty_out_path_is_a_contract_error():
    payload = json.loads(FIXTURE.read_text(encoding="utf-8"))
    payload["out_path"] = ""

    done = run_render(payload)

    assert done.returncode == 2
    assert "out_path" in done.stderr


def test_an_unwritable_out_path_is_a_contract_error_and_not_a_traceback(tmp_path):
    payload = json.loads(FIXTURE.read_text(encoding="utf-8"))
    payload["out_path"] = str(tmp_path)  # an existing folder

    done = run_render(payload)

    assert done.returncode == 2
    assert "Traceback" not in done.stderr
    assert str(tmp_path) in done.stderr


def test_without_a_recording_the_page_is_unchanged(tmp_path):
    from hymnstring.notation import parse_hymn, render_hymn

    payload = json.loads(FIXTURE.read_text(encoding="utf-8"))
    payload["out_path"] = str(tmp_path / "page.html")
    payload["recording"] = None
    payload["syllable_times"] = None

    done = run_render(payload)

    assert done.returncode == 0, done.stderr
    expected = render_hymn(parse_hymn(HymnString.model_validate(payload["string"]).text))
    assert (tmp_path / "page.html").read_text(encoding="utf-8") == expected


def test_with_a_recording_and_times_the_page_has_a_player(tmp_path):
    payload = json.loads(FIXTURE.read_text(encoding="utf-8"))
    payload["out_path"] = str(tmp_path / "page.html")

    done = run_render(payload)

    assert done.returncode == 0, done.stderr
    page = (tmp_path / "page.html").read_text(encoding="utf-8")
    assert '<audio id="player"' in page
    assert 'data-syllable="0"' in page
