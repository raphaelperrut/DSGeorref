"""The source gateway's error (fail closed)."""


class SourceError(ValueError):
    """Malformed source contract or a request the gateway refuses."""
