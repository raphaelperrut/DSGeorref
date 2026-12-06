"""The one error of the georeferencing domain (EPIC-023)."""


class GeoreferencingError(ValueError):
    """Malformed input or a broken invariant: nothing is produced from it (fail closed)."""
