import re
import unicodedata

_TITLES = {"mr", "mrs", "ms", "miss", "dr", "prof", "sir", "madam", "jr", "sr", "st", "rev", "hon"}
_ABBREVIATIONS = {
    "dept": "department",
    "acct": "account",
    "corp": "corporation",
    "inc": "incorporated",
    "ltd": "limited",
}
_WORD_RE = re.compile(r"[^\w]+")


def normalize(text: str) -> str:
    text = unicodedata.normalize("NFKC", text)
    text = text.lower()
    for title in _TITLES:
        text = re.sub(rf"\b{re.escape(title)}\.?", " ", text)
    words = []
    for token in text.split():
        word = _WORD_RE.sub("", token)
        word = _ABBREVIATIONS.get(word, word)
        if word:
            words.append(word)
    return " ".join(words)
