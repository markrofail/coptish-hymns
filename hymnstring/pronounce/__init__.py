"""Pronunciation: the sounds sung for each syllable, in Greco-Bohairic."""

from hymnstring.pronounce.letters import INVENTORY, letter_sounds, romanise, word_sounds
from hymnstring.pronounce.pronounce import PronounceError, pronounce

__all__ = ["INVENTORY", "PronounceError", "letter_sounds", "pronounce", "romanise", "word_sounds"]
