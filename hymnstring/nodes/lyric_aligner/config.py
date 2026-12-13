"""The lyric_aligner node's settings, in one place."""

BACKEND = "mms"  # the setting a lighter fallback would hide behind
THREADS = 4  # onnxruntime intra-op threads
WINDOW_S = 30  # audio per pass through the graph, so memory doesn't grow with length
CONTEXT_S = 2  # audio either side of a window that is run but not kept
RATE_HZ = 16000
HOP = 320  # samples between frames: 20 ms
FIRST_FRAME = 400  # samples the first frame reads, and the least the graph accepts
# frames times path states the aligner may hold: 1 byte per cell of int8 back-pointers, about 27 minutes of
# dense text; the emissions are finished by then, so it stays below the inference peak
MAX_CELLS = 1_000_000_000
HOLD_DB = 20.0  # how far below the last syllable's loud level a frame may fall and still be its held vowel
HOLD_MAX_S = 8.0  # the longest a final vowel is held past the closing star's start
