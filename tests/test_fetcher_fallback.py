"""Coverage and model-failure contracts; no external data acquisition."""

from pathlib import Path
from unittest.mock import Mock

import numpy as np
import pytest
from fetchez.spatial import parse_region
from transformez.reference.fetcher import GridFetcher, MissingGridError, GridEngine


def grid(value):
    return np.full((2, 3), value, dtype=np.float32)


@pytest.fixture
def fetcher(tmp_path, monkeypatch):
    obj = GridFetcher(
        region=parse_region("178.25/178.65/-18.30/-17.95")[0],
        nx=3,
        ny=2,
        cache_dir=tmp_path,
        htdp_tool=Mock(),
    )
    monkeypatch.setattr(
        obj,
        "_fetch_vdatum_coverage_paths",
        Mock(return_value=[(None, Path("tss.gtx"))]),
    )
    monkeypatch.setattr(obj, "fetch_geoid", Mock(return_value=(grid(15), "g2018")))
    monkeypatch.setattr(obj, "_load_single_grid", Mock(return_value=grid(-2)))
    monkeypatch.setattr(obj, "_coverage_metadata", Mock(return_value={"horz": "NAD83"}))
    monkeypatch.setattr(obj, "_fetch_coastal_context", Mock())
    monkeypatch.setattr(
        obj, "fetch_global_chain", Mock(return_value=(grid(20), "DTU25"))
    )
    monkeypatch.setattr(obj, "_frame_shift_to_target", Mock(return_value=grid(3)))
    return obj


def test_no_packages_returns_none_before_geoid(fetcher):
    fetcher._fetch_vdatum_coverage_paths.return_value = []
    shift, _ = fetcher.fetch_vdatum_chain("msl", None)
    assert shift is None
    fetcher.fetch_geoid.assert_not_called()
    fetcher.fetch_global_chain.assert_not_called()


def test_empty_mosaic_returns_none(fetcher):
    fetcher._load_single_grid.return_value = grid(np.nan)
    shift, _ = fetcher.fetch_vdatum_chain("msl", None)
    assert shift is None
    fetcher._fetch_coastal_context.assert_not_called()
    fetcher.fetch_global_chain.assert_not_called()


@pytest.mark.parametrize("tss", [0, -2])
def test_full_coverage_including_valid_zero(fetcher, tss):
    fetcher._load_single_grid.return_value = grid(tss)
    shift, _ = fetcher.fetch_vdatum_chain("msl", None)
    np.testing.assert_array_equal(shift, grid(15 - tss))
    fetcher.fetch_global_chain.assert_not_called()


def test_partial_coverage_normalizes_proxy_to_regional_frame(fetcher, monkeypatch):
    regional = grid(-2)
    regional[0, 0] = np.nan
    fetcher._load_single_grid.return_value = regional

    def composite(**kwargs):
        return np.where(
            np.isfinite(kwargs["vdatum_grid"]),
            kwargs["vdatum_grid"],
            kwargs["global_grid"],
        )

    mock = Mock(side_effect=composite)
    monkeypatch.setattr(GridEngine, "coastal_aware_composite", mock)
    shift, _ = fetcher.fetch_vdatum_chain("msl", None)
    expected = grid(17)
    expected[0, 0] = 23
    np.testing.assert_array_equal(shift, expected)
    assert fetcher._frame_shift_to_target.call_args.args == ("EPSG:4979", "EPSG:6319")
    np.testing.assert_array_equal(mock.call_args.kwargs["global_grid"], grid(8))


@pytest.mark.parametrize("method", ["fetch_geoid", "_load_single_grid"])
def test_required_regional_failure_propagates(fetcher, method):
    getattr(fetcher, method).side_effect = MissingGridError("required resource failed")
    with pytest.raises(MissingGridError, match="required resource failed"):
        fetcher.fetch_vdatum_chain("msl", None)
    fetcher.fetch_global_chain.assert_not_called()


@pytest.fixture
def global_fetcher(tmp_path, monkeypatch):
    obj = GridFetcher(
        region=parse_region("178.25/178.65/-18.30/-17.95")[0],
        nx=3,
        ny=2,
        cache_dir=tmp_path,
        htdp_tool=Mock(),
    )

    def get_grid(provider, name=None):
        values = {
            ("dtu-subset", None): 20,
            ("seanoe", "lat"): -2,
        }
        return grid(values[(provider, name)])

    monkeypatch.setattr(
        obj,
        "_get_grid",
        Mock(side_effect=get_grid),
    )

    return obj


@pytest.mark.parametrize("datum,expected", [("mss", 20), ("lat", 18), ("hat", 22)])
def test_global_chain_signs(global_fetcher, datum, expected):
    shift, _ = global_fetcher.fetch_global_chain(datum)
    np.testing.assert_array_equal(shift, grid(expected))


@pytest.mark.parametrize(
    "datum,missing",
    [
        ("mss", ("dtu-subset", None)),
        ("lat", ("dtu-subset", None)),
        ("hat", ("dtu-subset", None)),
        ("lat", ("seanoe", "lat")),
        ("hat", ("seanoe", "lat")),
    ],
)
@pytest.mark.parametrize("failure", ["exception", "nan"])
def test_required_global_model_failure(global_fetcher, datum, missing, failure):
    def get_grid(provider, name=None):
        resource = (provider, name)

        if resource == missing:
            if failure == "exception":
                raise MissingGridError("model unavailable")

            return grid(np.nan)

        values = {
            ("dtu-subset", None): 20,
            ("seanoe", "lat"): -2,
        }
        return grid(values[resource])

    global_fetcher._get_grid.side_effect = get_grid

    with pytest.raises(MissingGridError):
        global_fetcher.fetch_global_chain(datum)


def test_global_valid_zero_is_not_failure(global_fetcher):
    global_fetcher._get_grid.side_effect = None
    global_fetcher._get_grid.return_value = grid(0)
    shift, _ = global_fetcher.fetch_global_chain("mss")
    np.testing.assert_array_equal(shift, grid(0))


def test_global_partial_nans_preserved(global_fetcher):
    values = grid(20)
    values[0, 0] = np.nan
    global_fetcher._get_grid.side_effect = None
    global_fetcher._get_grid.return_value = values
    shift, _ = global_fetcher.fetch_global_chain("mss")
    np.testing.assert_array_equal(shift, values)


def test_incomplete_package_is_not_no_coverage(tmp_path, monkeypatch):
    obj = GridFetcher(
        region=parse_region("178.25/178.65/-18.30/-17.95")[0],
        nx=3,
        ny=2,
        cache_dir=tmp_path,
        htdp_tool=Mock(),
    )
    monkeypatch.setattr(obj, "_vdatum_registry", Mock(return_value={}))
    monkeypatch.setattr(
        obj, "fetch_grid", Mock(return_value=[tmp_path / "coverage" / "tss.gtx"])
    )
    with pytest.raises(MissingGridError):
        obj._fetch_vdatum_coverage_paths("mllw")


def test_disjoint_global_components_fail(global_fetcher):
    mss = grid(np.nan)
    lat = grid(np.nan)

    mss[0, 0] = 20
    lat[1, 0] = -2

    resources = {
        ("dtu-subset", None): mss,
        ("seanoe", "lat"): lat,
    }

    global_fetcher._get_grid.side_effect = lambda provider, name=None: resources[
        (provider, name)
    ]

    with pytest.raises(
        MissingGridError,
        match="contains no valid shift cells",
    ):
        global_fetcher.fetch_global_chain("lat")
