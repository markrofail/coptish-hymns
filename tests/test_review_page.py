import json
import re

from hymnstring.contracts.audio import Recording, SyllableTime, SyllableTimes
from hymnstring.contracts.judgement import HymnString, PhraseCheck, PhraseString, RoundTripReport
from hymnstring.notation import parse_hymn, render_hymn
from hymnstring.review.page import build_page

from review_helpers import fixture_string


def times(n):
    return SyllableTimes(
        syllables=tuple(
            SyllableTime(start_s=i, end_s=i + 0.9, syllable_index=i, confidence=0.9) for i in range(n)
        ),
        catch_all=(),
    )


def session_of(page):
    raw = re.search(r'<script type="application/json" id="session">(.*?)</script>', page, re.S).group(1)
    return json.loads(raw)


def page_for(string=None, *, report=None, path="/tmp/rec.flac", n=5):
    return build_page(
        string or fixture_string(), report=report, recording=Recording(path=path), syllable_times=times(n)
    )


def test_page_has_audio_timeline_and_fix_form():
    page = page_for()
    session = session_of(page)

    assert '<audio id="player" controls' in page
    assert len(session["timeline"]["syllables"]) == 5
    assert session["audio_file_url"].startswith("file://")
    assert session["phrases"]["p1"]["notation"] == fixture_string().phrases[0].notation
    assert 'class="fixbutton"' in page and "<textarea" in page
    assert 'class="comment"' in page and 'class="reviewer"' in page and 'class="save"' in page
    assert "/fix" in page and "application/json" in page and "localStorage" in page
    assert "open this page through the review server to save" in page
    assert 'data-phrase="p1"' in page


def test_embedded_json_cannot_close_the_script_tag():
    report = RoundTripReport(
        steps=(),
        phrases=(PhraseCheck(phrase_id="p1", passed=False, pitch_error_cents=None, errors=("a </script><b> & c",)),),
    )
    page = page_for(report=report, path="/tmp/x</script><script>alert(1)</script>.flac")
    start = page.index('id="session">') + len('id="session">')
    body = page[start : page.index("</script>", start)]

    assert "<" not in body and ">" not in body and "&" not in body
    assert "</script><script>alert(1)" not in page
    assert session_of(page)["phrases"]["p1"]["errors"] == ["a </script><b> & c"]
    assert "a &lt;/script&gt;&lt;b&gt; &amp; c" in page


def test_failed_phrases_are_flagged_with_their_errors():
    string = HymnString(
        format_version=1,
        phrases=(
            fixture_string().phrases[0],
            PhraseString(phrase_id="p2", direction="ltr", notation="a:2 ^ b:2"),
        ),
    )
    report = RoundTripReport(
        steps=(),
        phrases=(
            PhraseCheck(phrase_id="p1", passed=True, pitch_error_cents=3.0, errors=()),
            PhraseCheck(phrase_id="p2", passed=False, pitch_error_cents=None, errors=("step too long",)),
        ),
    )
    page = build_page(string, report=report, recording=Recording(path="r.flac"), syllable_times=times(7))
    figures = re.findall(r"<figure.*?</figure>", page, re.S)

    assert len(figures) == 2
    assert "failed" not in figures[0].split(">")[0]
    assert 'class="failed"' in figures[1].split(">")[0]
    assert "<li>step too long</li>" in figures[1]
    assert session_of(page)["phrases"]["p1"]["passed"] is True
    assert session_of(page)["phrases"]["p2"]["passed"] is False


def test_timeline_warnings_show_in_a_banner():
    page = page_for(n=2)

    assert 'id="banner"' in page
    assert "the times hold 2 syllables but the string has 5" in page
    assert 'id="banner"' not in page_for(n=5)


def test_no_pitch_or_tempo_words():
    text = page_for()
    for word in ("Hz", "BPM", "cents", "semitone"):
        assert word not in text, word


def test_page_without_recording_keeps_the_figures_only():
    string = fixture_string()
    page = build_page(string, report=None, recording=None, syllable_times=None)

    assert page.count("<figure") == 1
    assert session_of(page)["audio_file_url"] is None
    assert session_of(page)["timeline"]["syllables"] == []
    assert 'id="banner"' not in page
    assert render_hymn(parse_hymn(string.text), hooks=True).count('class="bead"') == page.count('class="bead"')


def test_rtl_figures_keep_their_direction():
    string = HymnString(
        format_version=1, phrases=(PhraseString(phrase_id="p1", direction="rtl", notation="a:2 ^ b:2"),)
    )
    page = build_page(string, report=None, recording=None, syllable_times=None)

    assert '<figure dir="rtl" data-phrase="p1"' in page


def test_every_phrase_gets_a_fix_form_rtl_included():
    string = HymnString(
        format_version=1,
        phrases=(
            PhraseString(phrase_id="p1", direction="ltr", notation="a:2 ^ b:2"),
            PhraseString(phrase_id="p2", direction="rtl", notation="a:2 ^ b:2"),
            PhraseString(phrase_id="p3", direction="ltr", notation="a:3 ^ b:1"),
        ),
    )
    page = build_page(string, report=None, recording=None, syllable_times=None)
    assert page.count('class="fixbutton"') == len(string.phrases) == 3
