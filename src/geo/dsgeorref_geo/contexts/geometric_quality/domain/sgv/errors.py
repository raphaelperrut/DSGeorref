"""The SGV's error (fail closed), apart so every SGV module can raise it without cycles."""

from ..corpus.records import CorpusError


class SgvError(CorpusError):
    """Malformed SGV input or a broken SGV invariant (fail closed)."""
