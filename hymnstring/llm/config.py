"""The one place the model is named. Change it here and nowhere else."""

MODEL = "claude-opus-5-5"
EFFORT = "high"
# Adaptive thinking at this effort spends from the same budget as the answer.
MAX_TOKENS = 32000
# The thinking and fallback settings in client.Recorder._call are not in the recording key.
# Changing them must also add them to Recorder._request, or old recordings will be reused silently.
