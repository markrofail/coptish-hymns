"""The stand-in review (owner's decision, 2026-12-23: no cantor is available).

Claude readers A, B and C stand in for a cantor. Everything they produce is labelled `STAND_IN` and is never
counted as a cantor's approval. Tasks 5-8 of the Slice C plan build the method (D9-D11): readers' files
(`readings`), pictures and packets, settling and corrections, and tracing a correction to a node.
"""

from hymnstring.slice_c.standin.readings import STAND_IN

__all__ = ["STAND_IN"]
