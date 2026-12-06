"""The one error of the reference discovery domain (EPIC-022)."""


class SearchError(ValueError):
    """Malformed input or a broken invariant: nothing is searched from it (fail closed)."""
