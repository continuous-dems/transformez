"""Regression tests for raster sampling and missing coverage."""

import numpy as np
import pytest
import rasterio
from rasterio.transform import from_origin

from transformez.utils import RasterQuery


def write_raster(path, data, *, nodata=None, mask=None, west=-124, crs="EPSG:4326"):
    with rasterio.open(
        path,
        "w",
        driver="GTiff",
        width=data.shape[1],
        height=data.shape[0],
        count=1,
        dtype=data.dtype,
        crs=crs,
        transform=from_origin(west, 45, 1, 1),
        nodata=nodata,
    ) as dst:
        dst.write(data, 1)
        if mask is not None:
            dst.write_mask(mask.astype(np.uint8) * 255)
    return path


@pytest.mark.parametrize("default", [None, 0.0, -9999.0, np.nan])
def test_nodata_and_valid_zero(tmp_path, default):
    path = write_raster(
        tmp_path / "grid.tif",
        np.array([[0, 0.7, -9999, np.nan, np.inf, -np.inf]], dtype="float32"),
        nodata=-9999,
    )
    rq = (
        RasterQuery(path)
        if default is None
        else RasterQuery(path, default_nodata=default)
    )
    fill = 0.0 if default is None else default
    actual = rq.query(np.arange(7) - 123.5, np.full(7, 44.5))
    np.testing.assert_allclose(
        actual, [0, 0.7, fill, fill, fill, fill, fill], equal_nan=True
    )


@pytest.mark.parametrize("nodata", [-9999, np.nan])
def test_declared_nodata(tmp_path, nodata):
    path = write_raster(
        tmp_path / "grid.tif", np.array([[nodata, 0]], dtype="float32"), nodata=nodata
    )
    np.testing.assert_allclose(
        RasterQuery(path, np.nan).query([-123.5, -122.5], [44.5, 44.5]),
        [np.nan, 0],
        equal_nan=True,
    )


def test_integer_raster_nan_fill(tmp_path):
    path = write_raster(
        tmp_path / "grid.tif", np.array([[0, -9999, 7]], dtype="int16"), nodata=-9999
    )
    actual = RasterQuery(path, np.nan).query(
        [-123.5, -122.5, -121.5, -120.5], [44.5] * 4
    )
    np.testing.assert_allclose(actual, [0, np.nan, 7, np.nan], equal_nan=True)


def test_explicit_validity_mask(tmp_path):
    path = write_raster(
        tmp_path / "grid.tif",
        np.array([[0, 7]], dtype="float32"),
        mask=np.array([[True, False]]),
    )
    np.testing.assert_allclose(
        RasterQuery(path, np.nan).query([-123.5, -122.5], [44.5, 44.5]),
        [0, np.nan],
        equal_nan=True,
    )


def test_half_open_pixel_bounds(tmp_path):
    path = write_raster(
        tmp_path / "grid.tif", np.array([[1, 2], [3, 4]], dtype="float32")
    )
    actual = RasterQuery(path, np.nan).query(
        [-124, -122, -124, -124.01, -123.5, -122.5], [45, 45, 43, 44.5, 45.01, 43.5]
    )
    np.testing.assert_allclose(
        actual, [1, np.nan, np.nan, np.nan, np.nan, 4], equal_nan=True
    )


@pytest.mark.parametrize("west, longitude", [(-124, 236.5), (236, -123.5)])
def test_longitude_wrap(tmp_path, west, longitude):
    path = write_raster(
        tmp_path / "grid.tif", np.array([[0.7]], dtype="float32"), west=west
    )
    x = np.array([longitude])
    np.testing.assert_allclose(RasterQuery(path, np.nan).query(x, [44.5]), [0.7])
    np.testing.assert_array_equal(x, [longitude])


def test_empty_query(tmp_path):
    path = write_raster(tmp_path / "grid.tif", np.array([[1]], dtype="float32"))
    assert RasterQuery(path, np.nan).query(np.array([]), np.array([])).shape == (0,)


def test_nonfinite_coordinates(tmp_path):
    path = write_raster(tmp_path / "grid.tif", np.array([[1]], dtype="float32"))
    # Invalid coordinates must be rejected before integer index conversion.
    with np.errstate(invalid="raise", over="raise"):
        actual = RasterQuery(path, np.nan).query(
            [-123.5, np.nan, np.inf, -np.inf, -123.5, 1e100],
            [44.5, 44.5, 44.5, 44.5, np.nan, 44.5],
        )
    np.testing.assert_allclose(
        actual, [1, np.nan, np.nan, np.nan, np.nan, np.nan], equal_nan=True
    )
