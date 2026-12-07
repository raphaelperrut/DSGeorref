"""The public outcome of a refused BC-004 call: one of the codes of API-004."""

CODES = frozenset({"validation_failed", "not_found", "conflict", "internal_error"})


class ApiError(Exception):
    def __init__(self, code: str, detail: str | None = None) -> None:
        super().__init__(code)
        self.code = code if code in CODES else "internal_error"
        self.detail = detail
