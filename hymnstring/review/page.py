"""The review page: the figures, the recording's player and a fix form per phrase, in one HTML file.

Times are seconds of the recording. The page shows no pitch and no tempo.
"""

import json
import re
from html import escape
from pathlib import Path

from hymnstring.contracts.audio import Recording, SyllableTimes
from hymnstring.contracts.judgement import HymnString, RoundTripReport
from hymnstring.notation import parse_hymn, render_hymn
from hymnstring.review.timeline import build_timeline

_STATIC = Path(__file__).parent / "static"
_FIGURE = re.compile(r'<figure[^>]*? data-phrase="([^"]*)"[^>]*>.*?</figure>', re.S)

_FORM = (
    '<button type="button" class="fixbutton">Fix</button>\n'
    '<div class="fixform">\n'
    '<label>Notation <textarea class="after" dir="ltr" spellcheck="false"></textarea></label>\n'
    '<label>Comment <input class="comment" type="text"></label>\n'
    '<label>Name <input class="reviewer" type="text"></label>\n'
    '<button type="button" class="save">Save</button>\n'
    '<span class="hint"></span><span class="msg" role="alert"></span>\n'
    "</div>\n"
)
_APPROVE = (
    '<button type="button" class="approve">Mark as right</button>'
    '<span class="approvemsg" role="status"></span>\n'
)


def _json_for_script(value) -> str:
    """JSON that cannot close or open a script tag, whatever text it holds."""
    text = json.dumps(value, ensure_ascii=False)
    return text.replace("<", "\\u003c").replace(">", "\\u003e").replace("&", "\\u0026")


def build_page(
    string: HymnString,
    *,
    report: RoundTripReport | None,
    recording: Recording | None,
    syllable_times: SyllableTimes | None,
    over_http: bool = False,
    can_approve: bool = False,
) -> str:
    """With over_http the page takes its audio from /audio and the file path is left out.
    With can_approve each phrase also has a "Mark as right" button (needs the served page, a library and a recording)."""
    hymn = parse_hymn(string.text)
    timeline = build_timeline(hymn, syllable_times)
    checks = {check.phrase_id: check for check in report.phrases} if report else {}
    phrases = {
        p.phrase_id: {
            "notation": p.notation,
            "direction": p.direction,
            "passed": checks[p.phrase_id].passed if p.phrase_id in checks else None,
            "errors": list(checks[p.phrase_id].errors) if p.phrase_id in checks else [],
        }
        for p in string.phrases
    }
    audio_url = Path(recording.path).resolve().as_uri() if recording and not over_http else None
    session = {"timeline": timeline.to_json(), "audio_file_url": audio_url, "phrases": phrases}

    def decorate(match: re.Match) -> str:
        block, phrase_id = match.group(0), match.group(1)
        info = phrases.get(_unescape(phrase_id), {})
        if info.get("passed") is False:
            block = block.replace("<figure", '<figure class="failed"', 1)
            items = "".join(f"<li>{escape(error)}</li>" for error in info["errors"])
            block = block[: -len("</figure>")] + f'<ul class="errors">{items}</ul>\n</figure>'
        return block[: -len("</figure>")] + _FORM + (_APPROVE if can_approve else "") + "</figure>"

    page = render_hymn(hymn, hooks=True)
    page = _FIGURE.sub(decorate, page)
    top = ""
    if timeline.warnings:
        top += '<div id="banner" role="alert">' + "".join(f"<p>{escape(w)}</p>" for w in timeline.warnings) + "</div>\n"
    top += '<audio id="player" controls preload="metadata"></audio>\n'
    top += f'<script type="application/json" id="session">{_json_for_script(session)}</script>\n'
    css = (_STATIC / "review.css").read_text(encoding="utf-8")
    js = (_STATIC / "player.js").read_text(encoding="utf-8")
    page = page.replace("</style>", css + "</style>", 1)
    page = page.replace("<body>\n", "<body>\n" + top, 1)
    return page.replace("</body>", f"<script>\n{js}</script>\n</body>", 1)


def _unescape(text: str) -> str:
    return text.replace("&quot;", '"').replace("&lt;", "<").replace("&gt;", ">").replace("&amp;", "&")
