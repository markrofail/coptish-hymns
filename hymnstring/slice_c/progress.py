"""Progress events for the Slice C command: one JSON object per line in a file, for a program that watches a run.

Events: `{"event": "start", "stage": S}` before stage S and `{"event": "done", "stage": S, "reused": bool}` after
it (a failed stage has no `done`); `{"event": "write", "stage": "hazzat_interpreter", "phrase": id, "try": n}` each
time the interpreter's writer is asked for a phrase. Each line also has `"t"`, the time in seconds.
"""

import json
import time
from collections.abc import Callable
from pathlib import Path

from hymnstring.nodes.hazzat_interpreter.loop import Writer
from hymnstring.nodes.hazzat_interpreter.prompt import PhraseRequest

STAGES: tuple[str, ...] = (
    "text_prep", "pronunciation", "separation", "pitch_contour", "lyric_aligner", "note_onsets", "pulse_unit",
    "step_size", "pattern_miner", "hazzat_interpreter", "round_trip_check", "render")

Progress = Callable[[dict], None]


def file_progress(path: Path) -> Progress:
    """A `Progress` that appends each event to `path` as a line of JSON, flushed and closed per event."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)

    def emit(event: dict) -> None:
        line = json.dumps({**event, "t": round(time.time(), 3)}, ensure_ascii=False)
        with path.open("a", encoding="utf-8") as handle:
            handle.write(line + "\n")

    return emit


class ProgressWriter:
    """A `Writer` that reports each request, then passes it to the writer it wraps."""

    def __init__(self, inner: Writer, progress: Progress):
        self.inner = inner
        self.progress = progress

    def write(self, request: PhraseRequest) -> str:
        self.progress({"event": "write", "stage": "hazzat_interpreter", "phrase": request.evidence.phrase_id,
                       "try": len(request.tries) + 1})
        return self.inner.write(request)
