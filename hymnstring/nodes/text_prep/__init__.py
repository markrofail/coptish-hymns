"""Text prep: normalises the text, splits syllables, finds repeated lines."""

from hymnstring.contracts import HymnText, PreparedText
from hymnstring.harness import ContractError, Node
from hymnstring.text import TextError, prepare


def run(given: HymnText) -> PreparedText:
    try:
        return prepare(given)
    except TextError as error:
        raise ContractError(f"text_prep: {error}") from error


NODE = Node("text_prep", HymnText, PreparedText, run)
