"""The one error of the georeferencing domain (EPIC-023)."""


class GeoreferencingError(ValueError):
    """Malformed input or a broken invariant: nothing is produced from it (fail closed)."""


class ExternalMatcherFailed(GeoreferencingError):
    """An external (AI) matcher failed on one pair (EPIC-050): out of memory, a runtime
    error. The pair gets a problem; the batch goes on (never a crash of the whole run)."""
