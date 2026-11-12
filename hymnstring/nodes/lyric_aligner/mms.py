"""Character emissions every 20 ms from Meta's MMS forced-alignment model, through onnxruntime."""

import functools

import numpy as np
import onnxruntime

from hymnstring.models import MMS_FA, ModelError, weights_path
from hymnstring.nodes.lyric_aligner import config
from hymnstring.nodes.lyric_aligner.ctc import AlignError

LABELS = "-aienoutsrmklgdhybpwcvjzf'qx"  # torchaudio's MMS_FA dictionary, less the star
BLANK = 0
STAR = 28  # the column of zeros that matches any audio
FRAME_S = config.HOP / config.RATE_HZ
_MIN_TAIL_FRAMES = 50  # a shorter tail is folded into the window before it
_KEPT = [0, *range(4, 31)]  # columns 1-3 are <pad>, </s> and <unk>


@functools.cache
def _session() -> onnxruntime.InferenceSession:
    options = onnxruntime.SessionOptions()
    options.intra_op_num_threads = config.THREADS
    path = weights_path(MMS_FA)
    try:
        return onnxruntime.InferenceSession(str(path), options, providers=["CPUExecutionProvider"])
    except Exception as error:  # onnxruntime's own errors derive straight from Exception
        raise ModelError(
            f"mms_fa weights at {path} cannot be loaded ({error}); "
            f"fetch them again with: python -m hymnstring.models fetch mms_fa"
        ) from error


def frames(samples: int) -> int:
    """How many 20 ms frames the model gives for this many samples."""
    if samples < config.FIRST_FRAME:
        return 0
    return (samples - config.FIRST_FRAME) // config.HOP + 1


def _windows(count: int, window: int) -> list[tuple[int, int]]:
    """Frame ranges that tile [0, count); a tail under a second joins the window before it."""
    edges = list(range(0, count, window))
    if len(edges) > 1 and count - edges[-1] < _MIN_TAIL_FRAMES:
        edges.pop()
    return list(zip(edges, [*edges[1:], count]))


def _log_softmax(logits: np.ndarray) -> np.ndarray:
    kept = logits[:, _KEPT].astype(np.float64)
    kept -= kept.max(axis=1, keepdims=True)
    kept -= np.log(np.exp(kept).sum(axis=1, keepdims=True))
    return kept


def emissions(samples: np.ndarray, window_s: float | None = None) -> np.ndarray:
    """16 kHz mono samples to float32 [frames, 29] log-probabilities, run in windows with context."""
    samples = np.ascontiguousarray(samples, dtype=np.float32).reshape(-1)
    count = frames(len(samples))
    if count == 0:
        raise AlignError("too short to align: under 25 ms")
    window = round((config.WINDOW_S if window_s is None else window_s) * config.RATE_HZ) // config.HOP
    context = config.CONTEXT_S * config.RATE_HZ
    session = _session()
    out = np.zeros((count, STAR + 1), dtype=np.float32)
    for first, end in _windows(count, max(window, 1)):
        start = max(0, config.HOP * first - context)
        stop = min(len(samples), config.HOP * (end - 1) + config.FIRST_FRAME + context)
        chunk = samples[start:stop].astype(np.float64)
        chunk = ((chunk - chunk.mean()) / np.sqrt(chunk.var() + 1e-7)).astype(np.float32)
        logits = session.run(None, {"input_values": chunk[None]})[0][0]
        skip = first - start // config.HOP
        out[first:end, :STAR] = _log_softmax(logits[skip : skip + end - first])
    return out
