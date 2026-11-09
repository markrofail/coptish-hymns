import json
import subprocess
import sys


def run_text_prep(text, tradition="greco_bohairic"):
    return subprocess.run(
        [sys.executable, "-m", "hymnstring.nodes.text_prep"],
        input=json.dumps({"text": text, "tradition": tradition}),
        capture_output=True,
        text=True,
        encoding="utf-8",
    )


def test_a_hymn_comes_out_as_syllables():
    done = run_text_prep("Ⲁⲙⲏⲛ\nⲁⲗⲏ")

    assert done.returncode == 0, done.stderr
    result = json.loads(done.stdout)
    assert [s["text"] for s in result["syllables"]] == ["Ⲁ", "ⲙⲏⲛ", "ⲁ", "ⲗⲏ"]
    assert [l["verse_index"] for l in result["lines"]] == [0, 0]


def test_a_latin_letter_is_a_contract_error_naming_the_line():
    done = run_text_prep("Ⲁⲙⲏⲛ\nⲁx")

    assert done.returncode == 2
    assert "line 2" in done.stderr
    assert "Traceback" not in done.stderr


def test_an_unknown_abbreviation_is_a_contract_error():
    done = run_text_prep("Ⲁⲙⲏⲛ ⲁ̅ⲃ̅")

    assert done.returncode == 2
    assert "line 1" in done.stderr
    assert "ⲁ̅ⲃ̅" in done.stderr
    assert "Traceback" not in done.stderr


def test_a_syllable_error_after_a_byte_order_mark_is_a_contract_error():
    done = run_text_prep("\ufeffⲁⲙⲏⲛ\nⲛⲧ")

    assert done.returncode == 2
    assert "line 2" in done.stderr
    assert "Traceback" not in done.stderr


def test_a_text_with_no_words_is_a_contract_error():
    done = run_text_prep("+\n:")

    assert done.returncode == 2
    assert "the text has no words" in done.stderr
    assert "Traceback" not in done.stderr


def test_a_word_with_nothing_to_sing_is_a_contract_error_naming_the_line():
    done = run_text_prep("Ⲁⲙⲏⲛ\nⲛⲧ")

    assert done.returncode == 2
    assert "line 2" in done.stderr
    assert "ⲛⲧ" in done.stderr
    assert "Traceback" not in done.stderr
