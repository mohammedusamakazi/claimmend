from claimmend.keys import fit


def test_long_keys_fit_and_stay_distinct() -> None:
    a, b = "writeoff:1:" + "x" * 200, "writeoff:1:" + "x" * 199 + "y"
    assert len(fit(a, 80)) == 80
    assert fit(a, 80) != fit(b, 80)
    assert fit(a, 80) == fit(a, 80)
    assert fit("short", 80) == "short"
