"""Shared by the pronunciation tests: a small literal text, Claude's literal answer, and a recording of it."""

import hashlib
import json
from pathlib import Path

from hymnstring.contracts import HymnText, PreparedText
from hymnstring.llm import Recorder
from hymnstring.pronounce.agent import PROMPT, SCHEMA, _request, words_of
from hymnstring.text import prepare

ROOT = Path(__file__).parent.parent
RECORDED = ROOT / "fixtures/llm"


def _fifty_lines():
    """The 50 hand-counted lines, built exactly as the recording was made."""
    lines = json.loads((ROOT / "fixtures/text_prep/hand_counts.json").read_text("utf-8"))["lines"]
    return prepare(HymnText(text="\n".join(entry["line"] for entry in lines), tradition="greco_bohairic"))


FIFTY_LINES = _fifty_lines()

JINKIM = "̀"


def syl(index, text, word, greek=False, implied=None):
    return {"index": index, "text": text, "word_index": word, "is_greek": greek, "implied_vowel": implied}


# Four lines. Words: 0 ⲁ-ⲗⲏ, 1 ⲁ-ⲃⲣⲁ-ⲁⲙ, 2 ⲛ̀-ⲑⲟⲕ (a jinkim), 3 Ⲭⲉ-ⲣⲉ (Greek), 4 ⲁ-ⲗⲏ again,
# 5 ⲭⲉ (Coptic) and 6 ⲭⲉ (Greek): same letters, different flag; 7 is word 1 again.
TEXT = PreparedText.model_validate(
    {
        "fingerprint": "pronounce-test",
        "tradition": "greco_bohairic",
        "syllables": [
            syl(0, "ⲁ", 0), syl(1, "ⲗⲏ", 0),
            syl(2, "ⲁ", 1), syl(3, "ⲃⲣⲁ", 1), syl(4, "ⲁⲙ", 1),
            syl(5, "ⲛ" + JINKIM, 2, implied="e"), syl(6, "ⲑⲟⲕ", 2),
            syl(7, "Ⲭⲉ", 3, greek=True), syl(8, "ⲣⲉ", 3, greek=True),
            syl(9, "ⲁ", 4), syl(10, "ⲗⲏ", 4),
            syl(11, "ⲭⲉ", 5), syl(12, "ⲭⲉ", 6, greek=True),
            syl(13, "ⲁ", 7), syl(14, "ⲃⲣⲁ", 7), syl(15, "ⲁⲙ", 7),
        ],
        "lines": [
            {"index": 0, "verse_index": 0, "text": "ⲁⲗⲏ ⲁⲃⲣⲁⲁⲙ", "first_syllable": 0, "last_syllable": 4, "repeat_of": None},
            {"index": 1, "verse_index": 0, "text": "ⲛ̀ⲑⲟⲕ Ⲭⲉⲣⲉ", "first_syllable": 5, "last_syllable": 8, "repeat_of": None},
            {"index": 2, "verse_index": 0, "text": "ⲁⲗⲏ", "first_syllable": 9, "last_syllable": 10, "repeat_of": None},
            {"index": 3, "verse_index": 0, "text": "ⲭⲉ ⲭⲉ ⲁⲃⲣⲁⲁⲙ", "first_syllable": 11, "last_syllable": 15, "repeat_of": None},
        ],
    }
)

# Claude's literal answer: it corrects only word 1 (the name), with a red ⲛ in its first
# syllable and a gray final ⲙ; sounds are its own, not the table's. Keyed by the word's
# index in words_of(TEXT); every other word gets {"corrections": []}.
ANSWER = {
    1: {
        "corrections": [
            {
                "sounds": [["a"], ["b", "r", "a"], ["a"]],
                "silent": [{"syllable": 2, "position": 1, "letter": "ⲙ"}],
                "added": [{"syllable": 0, "position": 1, "letter": "ⲛ"}],
                "reason": "a name: ⲃ is b",
            }
        ]
    }
}


def _sha(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode("utf-8")).hexdigest()


def record(store, answer=ANSWER, text=TEXT):
    """Write the recordings Recorder would have made, one per word, as hymnstring/llm/client.py saves them."""
    recorder = Recorder(store, mode="replay")
    store.mkdir(parents=True, exist_ok=True)
    for index, word in enumerate(words_of(text)):
        user = _request(word)
        key = recorder.key(PROMPT, user, SCHEMA)
        request = recorder._request(PROMPT, user, SCHEMA)
        request["system_sha256"] = _sha(request.pop("system"))
        request["schema_sha256"] = _sha(request.pop("schema"))
        body = answer.get(index, {"corrections": []})
        recording = {
            "key": key,
            "request": request,
            "response": {"text": json.dumps(body, ensure_ascii=False), "stop_reason": "end_turn", "model": "hand", "usage": {}},
        }
        (store / f"pronunciation-{key[:16]}.json").write_text(json.dumps(recording, ensure_ascii=False, indent=2), encoding="utf-8")
    return Recorder(store, mode="replay")
