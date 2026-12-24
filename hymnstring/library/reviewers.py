"""Who made a fix: a cantor, or a stand-in reader. No imports from `hymnstring`."""

STAND_IN = "stand-in (Claude readers A, B and C), not a cantor"


def is_stand_in(reviewer: str) -> bool:
    return reviewer.strip().lower().startswith("stand-in")
