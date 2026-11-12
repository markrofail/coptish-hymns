import json
from pathlib import Path

from hymnstring.contracts.text import Sounds, SyllableSound

ROOT = Path(__file__).parent.parent


def sounds_of(*romanised):
    return Sounds(
        tradition="greco_bohairic",
        syllables=tuple(
            SyllableSound(syllable_index=i, sounds=("x",), romanised=text, silent=(), added=())
            for i, text in enumerate(romanised)
        ),
    )


def example_input():
    return json.loads((ROOT / "fixtures" / "contracts" / "aligner_input.json").read_text())
