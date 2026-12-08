"""Error codes of the Artifact Contract (SPEC-005 §40, EPIC-046)."""

CODES = (
    "ARTIFACT_KIND_UNKNOWN",
    "MEDIA_TYPE_MISMATCH",
    "PATH_UNSAFE",
    "HASH_MISMATCH",
    "SIZE_MISMATCH",
    "GEOSPATIAL_METADATA_MISMATCH",
    "VALIDATION_HARD_FAIL",
    "MANIFEST_INVALID",
    "LINEAGE_CYCLE",
    "STAGING_FAILED",
    "FSYNC_FAILED",
    "PUBLICATION_CONFLICT",
    "UNSUPPORTED_MANIFEST_VERSION",
    "ARTIFACT_NOT_AUTHORIZED",
)


class ArtifactSetError(ValueError):
    """A manifest, a path or a bundle that breaks the Artifact Contract (fail closed)."""

    def __init__(self, code: str, message: str) -> None:
        if code not in CODES:
            raise ValueError(f"código de erro desconhecido: {code}")
        super().__init__(f"{code}: {message}")
        self.code = code
        self.message = message
