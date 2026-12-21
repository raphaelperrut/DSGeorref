"""Which resampling kernel each band gets (EPIC-097, ADR-042, REQ-RAS-004).

One rule for the whole output, by band, content scale and mask semantics:

- imagery at full resolution: the profile's kernel (`imagery_resampling`). The output keeps
  the photo's own resolution (REQ-OUT-001, reduction within the profile's limit), so a point
  kernel sees about one photo pixel per output pixel;
- imagery overviews (2x, 4x...): the profile's overview kernel, and `nearest` is refused:
  an overview pixel gathers many photo pixels, and averaging avoids aliasing;
- validity, at every scale: `nearest`. A mask is never averaged: it stays 0 or 255.

Rendering and COG writing read the kernels here, never a constant of their own.
"""

from dataclasses import dataclass

from .profile import OutputProfile


class KernelRefused(ValueError):
    """A profile whose kernels would alias the imagery or blur the validity mask."""


@dataclass(frozen=True)
class Kernels:
    imagery: str
    imagery_overviews: str
    validity: str
    validity_overviews: str


def kernels(profile: OutputProfile) -> Kernels:
    if profile.cog.overview_resampling == "nearest":
        raise KernelRefused("as overviews da imagem não podem usar nearest: o pixel de overview "
                            "junta vários pixels da foto")  # fmt: skip
    return Kernels(
        imagery=profile.imagery_resampling,
        imagery_overviews=profile.cog.overview_resampling,
        validity="nearest",
        validity_overviews="nearest",
    )
