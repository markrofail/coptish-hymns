from hymnstring.library import STAND_IN, is_stand_in


def test_is_stand_in():
    assert is_stand_in(STAND_IN) and is_stand_in("  Stand-in reader D ")
    assert not is_stand_in("Mark") and not is_stand_in("cantor")
