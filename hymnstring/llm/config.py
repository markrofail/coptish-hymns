"""The one place the model is named. Change it here and nowhere else."""

MODEL = "claude-opus-5-5"
EFFORT = "high"
# Adaptive thinking at this effort spends from the same budget as the answer.
MAX_TOKENS = 32000
# How a call is made: "claude_code" (Claude Code's scripted mode, on the owner's Pro login) or "api".
# The key is the same for both, so a recording made by one is replayed by the other.
BACKEND = "claude_code"
CLAUDE_BIN = "claude"
CLAUDE_TIMEOUT_S = 900
# The settings of either backend in client.Recorder._call that are not named above (thinking, fallbacks,
# Claude Code's flags) are not in the recording key.
# Changing them must also add them to Recorder._request, or old recordings will be reused silently.
