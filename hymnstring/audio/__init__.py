"""Reading audio files.

Paths in contracts pass through exactly as given; a relative path is relative to the working
directory the node runs in. No node rewrites a path it passes on.
"""

from hymnstring.audio.files import AudioError, AudioInfo, decoded_duration, load, probe

__all__ = ["AudioError", "AudioInfo", "decoded_duration", "load", "probe"]
