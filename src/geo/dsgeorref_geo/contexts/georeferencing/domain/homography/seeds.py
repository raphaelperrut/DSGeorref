"""Hierarchical seeds (REQ-SDR-001): an attempt's seed derives from what defines it.

The seed of a pair is a pure function of the profile's base seed and the SHA-256 of the
target, the reference and the profile, so the same inputs always draw the same random
sample in the robust estimator, and any change of input draws a new one. It fits in the
31-bit range every RNG in the stack accepts.
"""

import hashlib
import re

from .errors import GeoreferencingError

HEX64 = re.compile(r"^[a-f0-9]{64}$")
SEED_LIMIT = 2**31 - 1


def derive_seed(base: int, *hashes: str) -> int:
    if isinstance(base, bool) or not isinstance(base, int) or not 0 <= base <= SEED_LIMIT:
        raise GeoreferencingError("seed base fora de [0, 2^31 - 1]")
    if not hashes or not all(HEX64.match(h) for h in hashes):
        raise GeoreferencingError("seed exige SHA-256 dos insumos")
    digest = hashlib.sha256(":".join((str(base), *hashes)).encode()).digest()
    return int.from_bytes(digest[:8], "big") % SEED_LIMIT
