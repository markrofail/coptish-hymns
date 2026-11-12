"""The pitch_contour node's settings, in one place."""

BACKEND = "rmvpe"  # the setting a lighter fallback would hide behind
VOICING_THRESHOLD = 0.35  # a frame is voiced when its peak salience is over this
THREADS = 4  # onnxruntime intra-op threads
WINDOW_S = 60  # audio per pass through the graph, so memory doesn't grow with length
CONTEXT_S = 2  # audio either side of a window that is run but not kept
RATE_HZ = 16000
HOP = 160  # samples between frames: 10 ms
