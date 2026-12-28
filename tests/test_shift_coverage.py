"""Regression tests for shift-grid coverage and execution diagnostics."""

import logging
from types import SimpleNamespace
from unittest.mock import patch

import numpy as np
import pytest
from fetchez.spatial import Region
from pyproj import CRS
from rasterio.transform import from_bounds

from transformez.grid.shift import ShiftGrid, build_shift_grid
from transformez.reference.executor import TransformationExecutor
from transformez.reference.parser import parse_reference
from transformez.reference.planner import TransformationPlanner
from transformez.reference.executor import (
    NoCoverageError,
)


@pytest.fixture
def make_grid(tmp_path):
    def factory(array):
        region = Region(-124, -122, 36, 38)
        region.srs = 4326
        return ShiftGrid(
            array=array,
            region=region,
            crs=CRS.from_epsg(4326),
            transform=from_bounds(-124, 36, -122, 38, 2, 2),
            source_reference=parse_reference("vdatum:mllw"),
            target_reference=parse_reference("epsg:5703"),
            epoch_in="2010.0",
            epoch_out="2010.0",
            provenance={},
            generation_key="test-coverage",
            trace=[],
            cache_dir=tmp_path,
        )

    return factory


@pytest.mark.parametrize(
    "values, expected_mask, count, coverage",
    [
        ([np.nan] * 4, [False] * 4, 0, 0.0),
        ([0.0] * 4, [True] * 4, 4, 1.0),
        ([0, np.nan, 0, np.nan], [True, False, True, False], 2, 0.5),
        ([1, np.nan, -1, 0], [True, False, True, True], 3, 0.75),
        ([0, np.inf, -np.inf, np.nan], [True, False, False, False], 1, 0.25),
    ],
)
def test_coverage_properties(make_grid, values, expected_mask, count, coverage):
    array = np.array(values, dtype=np.float32).reshape(2, 2)
    original = array.copy()
    grid = make_grid(array)
    np.testing.assert_array_equal(
        grid.valid_mask, np.array(expected_mask).reshape(2, 2)
    )
    assert grid.valid_mask.dtype == np.bool_
    assert grid.valid_count == count
    assert grid.coverage == pytest.approx(coverage)
    assert grid.has_coverage is (count > 0)
    np.testing.assert_array_equal(grid.array, original)


def test_empty_array_coverage(make_grid):
    # Defensive property test, not a supported geographic grid request.
    grid = make_grid(np.empty((0, 0), dtype=np.float32))
    assert grid.valid_count == 0
    assert grid.coverage == 0.0
    assert grid.has_coverage is False
    assert grid.valid_mask.size == 0


def test_reprojected_grid_coverage(make_grid):
    grid = make_grid(np.zeros((2, 2), dtype=np.float32))
    region = Region(-124, -120, 36, 38)
    region.srs = 4326
    expanded = grid.reproject("EPSG:4326", dst_region=region, dst_shape=(2, 4))
    assert grid.coverage == 1.0
    assert expanded.coverage == 0.5
    assert expanded.valid_count == 4
    np.testing.assert_array_equal(expanded.array[:, :2], np.zeros((2, 2)))
    assert np.isnan(expanded.array[:, 2:]).all()


@pytest.mark.parametrize(
    "values, percent, message, statistics",
    [
        ([0.0] * 4, "100.00%", "zero vertical shift", None),
        ([0, np.nan, 0, np.nan], "50.00%", "zero vertical shift", None),
        ([1, np.nan, -1, 0], "75.00%", "vertical shift", (0, -1, 1)),
        ([1, -1, 1, -1], "100.00%", "vertical shift", (0, -1, 1)),
        ([0, np.inf, -np.inf, np.nan], "25.00%", "zero vertical shift", None),
        ([1, np.inf, -np.inf, np.nan], "25.00%", "vertical shift", (1, 1, 1)),
        ([1e-6, 0, 0, 0], "100.00%", "vertical shift", (0, 0, 0)),
    ],
)
@pytest.mark.filterwarnings("error::RuntimeWarning")
def test_execution_coverage(caplog, tmp_path, values, percent, message, statistics):
    array = np.array(values, dtype=np.float32).reshape(2, 2)
    original = array.copy()
    result = SimpleNamespace(shift=array, trace=["+ [Mock operation]"])
    with patch.object(TransformationExecutor, "execute", return_value=result):
        with caplog.at_level(logging.INFO, logger="transformez.grid.shift"):
            grid = build_shift_grid(
                region=[-124, -122, 36, 38],
                increment=1.0,
                datum_in="vdatum:mllw",
                datum_out="epsg:5703",
                cache_dir=tmp_path,
                verbose=True,
            )
    log = caplog.text.lower()
    assert f"valid transformation coverage: {percent}".lower() in log
    assert message in log
    assert "identity" not in log
    if statistics is not None:
        mean, minimum, maximum = statistics
        assert "zero vertical shift" not in log
        assert f"mean: {mean:.3f}" in log
        assert f"min: {minimum:.3f}" in log
        assert f"max: {maximum:.3f}" in log
    else:
        assert "mean:" not in log

    assert grid.has_coverage

    np.testing.assert_array_equal(grid.array, original)
    np.testing.assert_array_equal(array, original)


@pytest.mark.parametrize("identity", [True, False])
def test_identity_depends_on_plan_not_trace(caplog, tmp_path, identity):
    # Both executor results have an empty trace and zero-valued shifts.
    # Only the plan with no operations may be called an identity.
    plan = SimpleNamespace(steps=[] if identity else [object()])
    result = SimpleNamespace(shift=np.zeros((2, 2)), trace=[])
    with patch.object(TransformationPlanner, "build_plan", return_value=plan):
        with patch.object(TransformationExecutor, "execute", return_value=result):
            with caplog.at_level(logging.INFO, logger="transformez.grid.shift"):
                build_shift_grid(
                    region=[-124, -122, 36, 38],
                    increment=1.0,
                    datum_in="epsg:5703",
                    datum_out="epsg:5703" if identity else "vdatum:mllw",
                    cache_dir=tmp_path,
                    verbose=True,
                )
    assert ("identity transformation" in caplog.text.lower()) is identity


def test_execution_exception_propagation(tmp_path):
    """Executor failures propagate without being wrapped."""

    error = ValueError("synthetic execution failure")

    with patch.object(
        TransformationExecutor,
        "execute",
        side_effect=error,
    ):
        with pytest.raises(
            ValueError,
            match="synthetic execution failure",
        ) as exc:
            build_shift_grid(
                region=[-124, -122, 36, 38],
                increment=1.0,
                datum_in="vdatum:mllw",
                datum_out="epsg:5703",
                cache_dir=tmp_path,
            )

    assert exc.value is error


@pytest.mark.parametrize("verbose", [True, False])
@pytest.mark.parametrize(
    "values",
    [
        [np.nan] * 4,
        [np.inf, -np.inf, np.nan, np.nan],
    ],
)
@pytest.mark.filterwarnings("error::RuntimeWarning")
def test_execution_no_coverage(tmp_path, values, verbose):
    """Entirely invalid grids must fail regardless of verbosity."""

    array = np.array(values, dtype=np.float32).reshape(2, 2)
    original = array.copy()

    result = SimpleNamespace(
        shift=array,
        trace=["+ [Mock operation]"],
    )

    with patch.object(
        TransformationExecutor,
        "execute",
        return_value=result,
    ):
        with pytest.raises(
            NoCoverageError,
            match="No valid vertical transformation coverage",
        ):
            build_shift_grid(
                region=[-124, -122, 36, 38],
                increment=1.0,
                datum_in="vdatum:mllw",
                datum_out="epsg:5703",
                cache_dir=tmp_path,
                verbose=verbose,
            )

    np.testing.assert_array_equal(array, original)
