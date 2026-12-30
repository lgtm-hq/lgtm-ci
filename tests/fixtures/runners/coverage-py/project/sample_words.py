"""The second sample module the coverage.py fixtures measure."""


def shout(word: str) -> str:
    """Return the word in capitals, with a mark when it has none."""
    if not word.endswith("!"):
        word += "!"
    return word.upper()


def first(words: list[str]) -> str:
    """Return the first word that is not empty."""
    for word in words:  # pragma: no branch
        if word:
            return word
    return ""  # pragma: no cover
