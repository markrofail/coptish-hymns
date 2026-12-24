"""The stand-in review (owner's decision, 2026-12-23: no cantor is available).

Claude readers A, B and C stand in for a cantor. Everything they produce is labelled `STAND_IN` and is never
counted as a cantor's approval. Tasks 5-8 of the Slice C plan build the method (D9-D11): readers' files
(`readings`), pictures and packets, settling and corrections, and tracing a correction to a node.

Figures on the Conclusion of the Doxologies (2026-12-24; stand-in, not a cantor): the Done-when holds. 13 phrases pass
the round trip and 3 are flagged; 13 corrections, all traced (note_onsets 8, lyric_aligner 2, pulse_unit 2, step_size
1); acceptance 3/16 phrases, 52/158 syllables, 258/498 tokens; pilot F1 0.992, unit ratio 1.027, step ratio 1.059; C
chose A 4, B 8, the chain 3, its own 1. The stand-in string's round trip is 5/16 joined against the chain's 13/16,
8/16 against 14/16 with joins dropped and 10/16 against 13/16 redrawn with the readers' own step: not like for like.
Limits: the readers' half-note grid doubles across verses (all 3 accepted phrases and the pulse blame on p15 and p16
depend on it), 7 of 13 references are marked "not sure", and readers read the same pitch track the chain used.
"""

from hymnstring.slice_c.standin.readings import STAND_IN

__all__ = ["STAND_IN"]
