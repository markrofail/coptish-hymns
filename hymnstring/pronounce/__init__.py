"""Pronunciation: the sounds sung for each syllable, in Greco-Bohairic."""

from hymnstring.pronounce.letters import INVENTORY, romanise, word_sounds
from hymnstring.pronounce.pronounce import PronounceError, pronounce

__all__ = ["INVENTORY", "PronounceError", "pronounce", "romanise", "word_sounds"]
