"""The lyric aligner scored against syllable starts tapped by hand on the tap page.

Judged on `config.BACKEND`'s score over every tapped syllable: median error at most 100 ms and at least
90% of starts within 250 ms. The `split` baseline and the word-initial syllables are printed for reference.
The settings are fixed before the taps are read and are never tuned on them. The CLI exits 0 on PASS,
1 on FAIL and 2 on bad input.
"""

import argparse
import json
import sys
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

import numpy as np

from hymnstring.contracts import AlignerInput, HymnText, PreparedText, Recording, SeparationInput, SyllableTimes
from hymnstring.harness import ContractError
from hymnstring.nodes import pronunciation, separation
from hymnstring.nodes.lyric_aligner import align, config
from hymnstring.text import prepare

MEDIAN_LIMIT_S = 0.100
WITHIN_LIMIT = 0.90
WINDOW_S = 0.250


@dataclass(frozen=True)
class StartScore:
    count: int  # tapped syllables the error is taken over
    median_error_s: float  # median of |predicted start - tap|
    signed_median_s: float  # median of predicted start - tap; positive is late
    p90_error_s: float
    within_250: float  # share with |error| <= 250 ms


def score_starts(times: SyllableTimes, taps: Sequence[float | None]) -> StartScore:
    """Predicted start minus tap, for every syllable that has a tap."""
    if len(times.syllables) != len(taps):
        raise ValueError(f"the aligner gave {len(times.syllables)} syllables but {len(taps)} taps were given")
    errors = np.array([s.start_s - t for s, t in zip(times.syllables, taps) if t is not None], dtype=np.float64)
    if errors.size == 0:
        raise ValueError("no tap is left to score against")
    size = np.abs(errors)
    return StartScore(
        count=int(errors.size),
        median_error_s=float(np.median(size)),
        signed_median_s=float(np.median(errors)),
        p90_error_s=float(np.percentile(size, 90)),
        within_250=float(np.mean(np.round(size, 9) <= WINDOW_S)),
    )


def passes(score: StartScore) -> bool:
    return score.median_error_s <= MEDIAN_LIMIT_S and score.within_250 >= WITHIN_LIMIT


def read_taps(path: str | Path, text: PreparedText) -> list[float | None]:
    """The tap page's document as one time per syllable; an unsung or untapped syllable is None."""
    document = json.loads(Path(path).read_text(encoding="utf-8"))
    if not isinstance(document, dict):
        raise ValueError("the taps file is not a JSON object")
    for key in ("fingerprint", "taps"):
        if key not in document:
            raise ValueError(f"the taps file has no {key!r}")
    if document["fingerprint"] != text.fingerprint:
        raise ValueError("the taps are for a different text: the fingerprint does not match")
    taps = document["taps"]
    if not isinstance(taps, list):
        raise ValueError("'taps' must be a list")
    if len(taps) != len(text.syllables):
        raise ValueError(f"the text has {len(text.syllables)} syllables but the file has {len(taps)} taps")
    if "syllables" in document and document["syllables"] != len(text.syllables):
        raise ValueError(f"'syllables' says {document['syllables']} but the text has {len(text.syllables)}")
    result: list[float | None] = []
    for index, tap in enumerate(taps):
        if tap is not None and (isinstance(tap, bool) or not isinstance(tap, (int, float))):
            raise ValueError(f"tap {index} is not a number: {tap!r}")
        result.append(None if tap is None else float(tap))
    not_sung = document.get("not_sung", [])
    if not isinstance(not_sung, list) or not all(
        isinstance(i, int) and not isinstance(i, bool) and 0 <= i < len(result) for i in not_sung
    ):
        raise ValueError("'not_sung' must be a list of syllable indices")
    for index in not_sung:
        result[index] = None
    return result


def _line(label: str, score: StartScore) -> str:
    return (
        f"{label}: {score.count} syllables, median {score.median_error_s * 1000:.0f} ms, "
        f"signed median {score.signed_median_s * 1000:+.0f} ms, p90 {score.p90_error_s * 1000:.0f} ms, "
        f"within 250 ms {score.within_250:.3f}"
    )


def _fail(message: str) -> int:
    print(message, file=sys.stderr)
    return 2


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="hymnstring.nodes.lyric_aligner.evaluate")
    parser.add_argument("--text", required=True, type=Path, help="a HymnText JSON file")
    parser.add_argument("--recording", required=True, type=Path)
    parser.add_argument("--taps", required=True, type=Path, help="the tap page's saved document")
    parser.add_argument("--out", type=Path, help="write the aligner's SyllableTimes here")
    args = parser.parse_args(argv)

    try:
        text = prepare(HymnText.model_validate_json(args.text.read_text(encoding="utf-8")))
        taps = read_taps(args.taps, text)
        made_on = json.loads(args.taps.read_text(encoding="utf-8")).get("recording")
        if made_on and made_on != args.recording.name:
            print(f"evaluate: warning: the taps were made on {made_on!r} but the recording is {args.recording.name!r}",
                  file=sys.stderr)
        sounds = pronunciation.run(text)
        voice = separation.run(SeparationInput(recording=Recording(path=str(args.recording)), backend="bypass"))
        backend = config.BACKEND
        got = align.run(AlignerInput(voice=voice, sounds=sounds))
        baseline = align.split(voice.duration_s, len(sounds.syllables))
        starts = [i == 0 or text.syllables[i].word_index != text.syllables[i - 1].word_index
                  for i in range(len(text.syllables))]
        initial = [t if first else None for t, first in zip(taps, starts)]
        score = score_starts(got, taps)
        reports = [
            _line(backend, score),
            _line("split baseline", score_starts(baseline, taps)),
            _line(f"{backend}, word-initial syllables only", score_starts(got, initial)),
        ]
        if args.out:
            args.out.parent.mkdir(parents=True, exist_ok=True)
            args.out.write_text(got.model_dump_json(indent=2) + "\n", encoding="utf-8")
    except (OSError, ValueError, ContractError) as error:  # ValueError covers bad JSON and pydantic errors
        return _fail(f"evaluate: {error}".replace("\n", " "))
    print("\n".join(reports))
    ok = passes(score)
    print(f"median at most {MEDIAN_LIMIT_S * 1000:.0f} ms and within 250 ms at least {WITHIN_LIMIT:.2f}: "
          f"{'PASS' if ok else 'FAIL'}")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
