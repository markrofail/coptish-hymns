"""A demo session for the review page, made from synthetic audio only.

    python -m hymnstring.review demo [--out work/review-demo]

Sings the fixture string, writes the inputs the page needs and an empty library, and prints the command
that serves them. Everything lands under --out, which is git-ignored by default (work/)."""

import argparse
import hashlib
import shlex
import sys
from pathlib import Path

from hymnstring.contracts import RenderInput, SynthSettings
from hymnstring.contracts.audio import Recording
from hymnstring.contracts.judgement import HymnString, PhraseCheck, RoundTripReport, StepCheck
from hymnstring.contracts.synth import SynthSection
from hymnstring.contracts.text import PreparedText
from hymnstring.synth import SynthError, synthesise
from hymnstring.synth.voice import write_wav

_FIXTURES = Path(__file__).resolve().parents[2] / "fixtures" / "contracts"


def build(out: Path) -> str:
    """Writes the session under `out` and returns the serve command."""
    try:
        string = HymnString.model_validate_json((_FIXTURES / "hymn_string.json").read_text("utf-8"))
        fixture_text = PreparedText.model_validate_json((_FIXTURES / "prepared_text.json").read_text("utf-8"))
    except OSError as error:
        raise OSError(f"cannot read the fixtures in {_FIXTURES}: {error}") from error
    # The fixture's fingerprint is a placeholder; the library needs a real-looking one to name a folder.
    digest = hashlib.sha256(fixture_text.model_dump_json().encode("utf-8")).hexdigest()
    text = fixture_text.model_copy(update={"fingerprint": f"sha256:{digest}"})

    settings = SynthSettings(seed=1, sections=(SynthSection(first_phrase=0, half_note_s=0.5, step_cents=200.0),))
    try:
        sung = synthesise(string, settings)
    except SynthError as error:
        raise OSError(f"the demo string cannot be sung: {error}") from error

    out.mkdir(parents=True, exist_ok=True)
    (out / "library").mkdir(exist_ok=True)
    wav = out / "string.wav"
    write_wav(wav, sung.samples, sung.sample_rate_hz)
    duration = len(sung.samples) / sung.sample_rate_hz
    report = RoundTripReport(
        steps=(StepCheck(start_s=0.0, end_s=duration, estimated_cents=200.0, drift_cents=4.0),),
        phrases=(
            PhraseCheck(
                phrase_id="p1",
                passed=False,
                pitch_error_cents=120.0,
                errors=("demo: planted failure, to see a failed phrase flagged",),
            ),
        ),
    )
    given = RenderInput(
        string=string,
        out_path=str(out / "string.html"),
        report=report,
        recording=Recording(path=str(wav)),
        syllable_times=sung.truth.syllable_times,
    )
    (out / "render_input.json").write_text(given.model_dump_json(indent=2) + "\n", "utf-8")
    (out / "prepared_text.json").write_text(text.model_dump_json(indent=2, ensure_ascii=False) + "\n", "utf-8")
    return (
        f"{shlex.quote(sys.executable)} -m hymnstring.review --in {shlex.quote(str(out / 'render_input.json'))}"
        f" --text {shlex.quote(str(out / 'prepared_text.json'))} --library {shlex.quote(str(out / 'library'))}"
    )


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(prog="hymnstring.review demo", description=__doc__.split("\n\n")[0])
    parser.add_argument("--out", type=Path, default=Path("work/review-demo"), help="the folder to write (default: work/review-demo)")
    args = parser.parse_args(argv)
    try:
        command = build(args.out)
    except (OSError, ValueError) as error:
        print(" ".join(str(error).split()), file=sys.stderr)
        return 2
    print(f"demo written to {args.out}")
    print("serve it with:")
    print(command)
    return 0
