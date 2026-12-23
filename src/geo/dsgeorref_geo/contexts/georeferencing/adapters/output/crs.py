"""CRS transforms of the output grids (EPIC-044), with pyproj: the homography's map CRS
(UTM, easting and northing in metres) and the delivery CRS (EPSG:4674, longitude and
latitude in degrees). Axis order is always x first (easting, longitude): `always_xy`.

With a profile whose `technical_crs` is `sirgas2000-utm` (EPIC-112 Lote 3), the technical
grid is in SIRGAS 2000 / UTM, in the zone of the map CRS and the hemisphere the photo is in:
Landsat comes in the northern zone all over the world, with negative northings in the south.
Within a zone the change is only the false northing, so no resolution is lost. A map CRS that
is not a UTM of WGS 84 or SIRGAS 2000, or a zone SIRGAS 2000 does not have, is kept."""

from dataclasses import replace

import numpy as np
from pyproj import CRS, Transformer

from ...domain.homography import Homography
from ...domain.output import OutputProfile, Technical, Transforms, to_map
from ...domain.output.grid import Array, Transform
from ...domain.output.profile import SIRGAS_UTM

NORTH = {zone: 31965 + zone - 11 for zone in range(11, 23)}  # SIRGAS 2000 / UTM 11N..22N
SOUTH = {zone: 31977 + zone - 17 for zone in range(17, 26)}  # 17S..25S


def _between(source: CRS, target: CRS) -> Transform:
    transformer = Transformer.from_crs(source, target, always_xy=True)

    def move(x: Array, y: Array) -> tuple[Array, Array]:
        a, b = transformer.transform(np.asarray(x, float), np.asarray(y, float))
        return np.asarray(a, float), np.asarray(b, float)

    return move


def sirgas_utm(crs: str, latitude: float) -> str:
    """The SIRGAS 2000 / UTM of the CRS's zone, in the hemisphere of the latitude."""
    source = CRS.from_user_input(crs)
    zone = source.utm_zone
    base = source.geodetic_crs
    if zone is None or base is None or base.to_epsg() not in (4326, 4674):
        return crs
    codes = SOUTH if latitude < 0 else NORTH
    code = codes.get(int(zone[:-1]))
    return crs if code is None else f"EPSG:{code}"


def transforms(technical: str, delivery: str) -> Transforms:
    source, target = CRS.from_user_input(technical), CRS.from_user_input(delivery)
    return Transforms(_between(source, target), _between(target, source))


def output_transforms(
    homography: Homography, size: tuple[int, int], profile: OutputProfile
) -> Transforms:
    """The transforms of the outputs of a photo of `size` by this homography."""
    crs = homography.frame.crs
    found = transforms(crs, profile.delivery_crs)
    if profile.technical_crs != SIRGAS_UTM:
        return found
    centre = to_map(homography, np.array([size[0] / 2]), np.array([size[1] / 2]))
    wanted = sirgas_utm(crs, float(found.to_delivery(*centre)[1][0]))
    if wanted == crs:
        return found
    source, target = CRS.from_user_input(crs), CRS.from_user_input(wanted)
    technical = Technical(wanted, _between(source, target), _between(target, source))
    return replace(found, technical=technical)
