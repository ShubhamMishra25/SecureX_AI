from app.services import normalization


def test_lowercases_and_removes_punctuation():
    assert normalization.normalize("Niraj Chaudhari") == "niraj chaudhari"


def test_removes_titles():
    assert normalization.normalize("Mr. Niraj Chaudhari") == "niraj chaudhari"
    assert normalization.normalize("Dr. Smith") == "smith"


def test_expands_abbreviations():
    assert normalization.normalize("Acct 123") == "account 123"


def test_collapses_whitespace():
    assert normalization.normalize("  Niraj   Chaudhari ") == "niraj chaudhari"


def test_handles_initials():
    assert normalization.normalize("N. Chaudhari") == "n chaudhari"
