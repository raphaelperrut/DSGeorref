"""CRS transforms of the output grids (EPIC-044), with pyproj: the homography's map CRS
(UTM, easting and northing in metres) and the delivery CRS (EPSG:4674, longitude and
latitude in degrees). Axis order is always x first (easting, longitude): `always_xy`."""

import numpy as np
from pyproj import CRS, Transformer

from ...domain.output import Transforms
from ...domain.output.grid import Array


def transforms(technical: str, delivery: str) -> Transforms:
    forward = Transformer.from_crs(CRS.from_user_input(technical), delivery, always_xy=True)
    backward = Transformer.from_crs(CRS.from_user_input(delivery), technical, always_xy=True)

    def to_delivery(x: Array, y: Array) -> tuple[Array, Array]:
        lon, lat = forward.transform(np.asarray(x, float), np.asarray(y, float))
        return np.asarray(lon, float), np.asarray(lat, float)

    def to_technical(x: Array, y: Array) -> tuple[Array, Array]:
        east, north = backward.transform(np.asarray(x, float), np.asarray(y, float))
        return np.asarray(east, float), np.asarray(north, float)

    return Transforms(to_delivery=to_delivery, to_technical=to_technical)
