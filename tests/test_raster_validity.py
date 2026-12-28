"""Regression cases for finite-value masks and nodata normalization."""

from types import SimpleNamespace

import numpy as np
import pytest
import rasterio
from pyproj import CRS
from rasterio.transform import from_origin
from transformez.grid.engine import GridEngine


@pytest.mark.parametrize("nodata", [-9999.0, np.nan, None])
def test_raster_shift_nonfinite_values(tmp_path, nodata):
    data = np.full((32, 32), 10, dtype=np.float32)
    shift = np.full_like(data, 2)
    shift[0, 1] = 0
    shift[0, 2:5] = [np.nan, np.inf, -np.inf]
    data[0, 5:8] = [np.nan, np.inf, -np.inf]
    data[0, 8] = -9999
    if nodata is not None:
        data[0, 9] = nodata
    # Entirely missing block, with a declared finite sentinel in one case.
    data[16:, 16:] = np.nan
    transform = from_origin(-124, 45, 0.01, 0.01)
    source = tmp_path / "source.tif"
    destination = tmp_path / "shifted.tif"
    with rasterio.open(
        source,
        "w",
        driver="GTiff",
        width=32,
        height=32,
        count=1,
        dtype="float32",
        crs="EPSG:4326",
        transform=transform,
        nodata=nodata,
        tiled=True,
        blockxsize=16,
        blockysize=16,
    ) as dst:
        dst.write(data, 1)
    grid = SimpleNamespace(
        array=shift,
        shape=shift.shape,
        crs=CRS.from_epsg(4326),
        transform=transform,
        provenance={},
    )
    assert GridEngine.apply_vertical_shift(source, grid, destination) is True
    expected_nodata = -9999.0 if nodata is None else nodata
    valid = np.isfinite(data) & np.isfinite(shift)
    if nodata is not None and np.isfinite(nodata):
        valid &= data != nodata
    expected = np.full_like(data, expected_nodata)
    expected[valid] = data[valid] + shift[valid]
    with rasterio.open(destination) as src:
        actual = src.read(1)
        if np.isnan(expected_nodata):
            assert np.isnan(src.nodata)
        else:
            assert src.nodata == expected_nodata
            assert np.isfinite(actual).all()
        np.testing.assert_array_equal(actual, expected)
        assert actual[0, 0] == 12
        assert actual[0, 1] == 10
        if nodata is None:
            assert actual[0, 8] == -9997
