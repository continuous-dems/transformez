"""PointTransformer coverage policies with real raster sampling."""

from unittest.mock import MagicMock

import numpy as np
import pytest
import rasterio
from pyproj import Transformer
from rasterio.transform import from_origin

from transformez.api import PointTransformer, TransformationComponents


@pytest.fixture
def make_transformer(tmp_path, monkeypatch):
    path = tmp_path / "shift.tif"
    data = np.array([[0.7, 0, -9999, np.inf, -np.inf, np.nan]], dtype="float32")
    with rasterio.open(
        path,
        "w",
        driver="GTiff",
        width=6,
        height=1,
        count=1,
        dtype=data.dtype,
        crs="EPSG:4326",
        nodata=-9999,
        transform=from_origin(-124, 45, 1, 1),
    ) as dst:
        dst.write(data, 1)
    vertical = MagicMock()
    vertical.write.return_value = path
    horizontal = Transformer.from_crs(4326, 32610, always_xy=True)
    monkeypatch.setattr(
        "transformez.api.build_components",
        lambda *a, **kw: TransformationComponents(horizontal, vertical),
    )

    def make(**kwargs):
        return PointTransformer(
            "EPSG:4326", "EPSG:32610", region=None, cache_dir=tmp_path, **kwargs
        )

    return make


@pytest.mark.parametrize("policy", [None, "nan", "preserve", "raise"])
def test_mixed_coverage(make_transformer, policy):
    pt = make_transformer(
        **({} if policy is None else {"handle_missing_coverage": policy})
    )
    x = np.arange(7) - 123.5
    y = np.full(7, 44.5)
    z = np.full(7, 10.0)
    if policy == "raise":
        with pytest.raises(ValueError, match="5/7 points"):
            pt.transform(x, y, z)
    else:
        xx, yy, zz = pt.transform(x, y, z)
        expected = 10.0 if policy == "preserve" else np.nan
        np.testing.assert_allclose(zz, [10.7, 10.0, *([expected] * 5)], equal_nan=True)
        ex, ey = Transformer.from_crs(4326, 32610, always_xy=True).transform(x, y)
        np.testing.assert_allclose(xx, ex)
        np.testing.assert_allclose(yy, ey)
    np.testing.assert_array_equal(z, np.full(7, 10.0))


@pytest.mark.parametrize("policy", ["nan", "preserve", "raise"])
def test_valid_zero_and_nonzero(make_transformer, policy):
    pt = make_transformer(handle_missing_coverage=policy)
    _, _, z = pt.transform(
        np.array([-123.5, -122.5]), np.array([44.5, 44.5]), np.array([10.0, 10.0])
    )
    np.testing.assert_allclose(z, [10.7, 10.0])


@pytest.mark.parametrize("policy", ["nan", "preserve", "raise"])
@pytest.mark.parametrize("x", [-121.5, -117.5])
def test_scalar_missing_coverage(make_transformer, policy, x):
    pt = make_transformer(handle_missing_coverage=policy)
    if policy == "raise":
        with pytest.raises(ValueError, match="1/1 points"):
            pt.transform(x, 44.5, 10.0)
    else:
        _, _, z = pt.transform(x, 44.5, 10.0)
        assert isinstance(z, float)
        assert np.isnan(z) if policy == "nan" else z == 10.0


def test_preserve_still_converts_units(make_transformer):
    pt = make_transformer(
        handle_missing_coverage="preserve", z_unit_in="m", z_unit_out="ft"
    )
    _, _, z = pt.transform(
        np.array([-123.5, -121.5]), np.array([44.5] * 2), np.array([10.0] * 2)
    )
    np.testing.assert_allclose(z, np.array([10.7, 10.0]) / 0.3048)


@pytest.mark.parametrize("policy", ["nan", "preserve", "raise"])
def test_defensive_nonfinite_sampler(make_transformer, monkeypatch, policy):
    pt = make_transformer(handle_missing_coverage=policy)
    sampled = np.array([0.0, np.inf, -np.inf, np.nan])
    monkeypatch.setattr(pt.raster_query, "query", lambda x, y: sampled)
    args = (np.full(4, -123.5), np.full(4, 44.5), np.full(4, 10.0))
    if policy == "raise":
        with pytest.raises(ValueError, match="3/4 points"):
            pt.transform(*args)
    else:
        _, _, z = pt.transform(*args)
        expected = np.nan if policy == "nan" else 10.0
        np.testing.assert_allclose(
            z, [10.0, expected, expected, expected], equal_nan=True
        )
    np.testing.assert_array_equal(sampled, [0.0, np.inf, -np.inf, np.nan])


def test_invalid_policy_fails_before_build(monkeypatch):
    build = MagicMock(side_effect=AssertionError("must not build"))
    monkeypatch.setattr("transformez.api.build_components", build)
    with pytest.raises(ValueError, match="Invalid missing coverage policy"):
        PointTransformer(
            "EPSG:4326", "EPSG:32610", region=None, handle_missing_coverage="typo"
        )
    build.assert_not_called()


@pytest.mark.parametrize("policy", ["nan", "preserve", "raise"])
def test_horizontal_only_policy_independent(monkeypatch, policy):
    horizontal = Transformer.from_crs(4326, 32610, always_xy=True)
    monkeypatch.setattr(
        "transformez.api.build_components",
        lambda *a, **kw: TransformationComponents(horizontal, None),
    )
    pt = PointTransformer(
        "EPSG:4326",
        "EPSG:32610",
        region=None,
        handle_missing_coverage=policy,
        z_unit_in="ft",
        z_unit_out="m",
    )
    assert pt.raster_query is None
    x, y, z = pt.transform(-124.0, 44.0, 10.0)
    assert (x, y) == pytest.approx(horizontal.transform(-124.0, 44.0))
    assert z == pytest.approx(3.048)
