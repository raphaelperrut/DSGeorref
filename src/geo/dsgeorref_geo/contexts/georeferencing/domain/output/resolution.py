"""The native resolution of a photo (EPIC-044 Lote 1, ADR-042, REQ-OUT-001).

The ground sample distance of each part of the photo is measured on the homography itself:
at a photo position, the Jacobian J of photo pixel -> map metres says how much ground one
scanned pixel covers there, and the local GSD is sqrt(|det J|), the side of a square of
the same area. A photo scanned again at more DPI has smaller pixels, its homography says
so, and its output gets finer: nothing is tied to a fixed number.

Policy `native_median`: the output pixel is the median local GSD over a lattice of pixel
centres, rounded to the profile's quantum. Then, everywhere on the lattice:
- reduction = output pixel / local GSD (detail given up where the photo is finer);
- upsampling = local GSD / output pixel (pixels invented where the photo is coarser).
Either beyond the profile's limit refuses the output: it would not preserve the photo's
resolution without a justification.
"""

from dataclasses import dataclass

import numpy as np

from ..homography.spaces import Homography
from .grid import Array, OutputRefused, check_horizon
from .profile import Resolution


@dataclass(frozen=True)
class Measured:
    gsd_min: float
    gsd_median: float
    gsd_max: float
    pixel_m: float
    reduction_max: float
    upsampling_max: float


def lattice(size: tuple[int, int], samples: int) -> tuple[Array, Array]:
    """Pixel centres spread evenly over the whole photo, corners included."""
    width, height = size
    xs = np.linspace(0.5, width - 0.5, samples)
    ys = np.linspace(0.5, height - 0.5, samples)
    x, y = np.meshgrid(xs, ys)
    return x.ravel(), y.ravel()


def local_gsd(homography: Homography, x: Array, y: Array) -> Array:
    """sqrt(|det J|) of photo pixel -> map metres at each position."""
    (a, b, c), (d, e, f), (g, h, i) = homography.matrix
    w = g * x + h * y + i
    east, north = (a * x + b * y + c) / w, (d * x + e * y + f) / w
    det = ((a - g * east) * (e - h * north) - (b - h * east) * (d - g * north)) / w**2
    return np.asarray(np.sqrt(np.abs(det)))


def measure(homography: Homography, size: tuple[int, int], policy: Resolution) -> Measured:
    check_horizon(homography, size)
    gsd = local_gsd(homography, *lattice(size, policy.samples_per_side))
    median = float(np.median(gsd))
    quantum = policy.pixel_quantum_m
    pixel = round(max(round(median / quantum), 1) * quantum, 10)
    measured = Measured(
        gsd_min=float(np.min(gsd)),
        gsd_median=median,
        gsd_max=float(np.max(gsd)),
        pixel_m=pixel,
        reduction_max=float(np.max(pixel / gsd)),
        upsampling_max=float(np.max(gsd / pixel)),
    )
    if measured.reduction_max > policy.max_reduction_ratio:
        raise OutputRefused(
            f"a saída reduziria a resolução da foto {measured.reduction_max:.2f} vezes "
            f"(o perfil permite {policy.max_reduction_ratio})"
        )
    if measured.upsampling_max > policy.max_upsampling_ratio:
        raise OutputRefused(
            f"a saída superamostraria a foto {measured.upsampling_max:.2f} vezes "
            f"(o perfil permite {policy.max_upsampling_ratio})"
        )
    return measured
