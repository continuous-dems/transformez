"""Validate shift-grid construction without acquiring transformation resources."""

from types import SimpleNamespace
from unittest.mock import Mock

import numpy as np
import pytest
from fetchez.spatial import Region
from transformez.grid.shift import build_shift_grid
from transformez.grid.io import GridWriter
from transformez.reference import executor
from transformez.reference.fetcher import MissingGridError


@pytest.fixture
def fake_executor(monkeypatch):
    """Keep real parsing, planning, spatial calculations and grid construction."""
    factory = Mock()
    factory.return_value.execute.side_effect = lambda plan: SimpleNamespace(
        shift=np.zeros(
            (
                factory.call_args.kwargs["context"].ny,
                factory.call_args.kwargs["context"].nx,
            ),
            dtype=np.float32,
        ),
        trace=["test execution"],
    )
    monkeypatch.setattr(executor, "TransformationExecutor", factory)
    return factory


@pytest.fixture
def build(tmp_path, fake_executor):
    def run(**kwargs):
        options = dict(
            region=Region(0, 0.125, 0, 0.0625, srs=4326),
            increment=0.015625,
            datum_in="EPSG:4326+5703",
            datum_out="EPSG:4326+5703",
            cache_dir=tmp_path,
        )
        options.update(kwargs)
        return build_shift_grid(**options)

    return run


@pytest.mark.parametrize(
    "error_type", [executor.ExecutionError, MissingGridError, OSError]
)
def test_build_preserves_exception(build, fake_executor, error_type):
    error = error_type("injected executor failure")
    fake_executor.return_value.execute.side_effect = error
    with pytest.raises(error_type) as caught:
        build()
    assert caught.value is error


@pytest.mark.parametrize(
    "increment",
    [0, -1, "0s", "-3s", "nan", "inf", "invalid", "1s//3s", "1s/2s/3s", "(1/0)s", 1],
)
def test_invalid_increment_fails_before_execution(build, fake_executor, increment):
    with pytest.raises(ValueError):
        build(increment=increment)
    fake_executor.assert_not_called()


@pytest.mark.parametrize(
    "region",
    [Region(), Region(1, 0, 0, 1), Region(0, 0, 0, 1), Region(0, float("inf"), 0, 1)],
)
def test_invalid_region_fails_before_execution(build, fake_executor, region):
    with pytest.raises(ValueError):
        build(region=region)
    fake_executor.assert_not_called()


@pytest.mark.parametrize(
    "increment,shape",
    [
        (0.015625, (4, 8)),
        ("0.015625", (4, 8)),
        ("225s", (1, 2)),
        ("225s/112.5s", (2, 2)),
        ("(225/2)s", (2, 4)),
    ],
)
def test_increment_controls_grid_geometry(build, fake_executor, increment, shape):
    grid = build(increment=increment)
    context = fake_executor.call_args.kwargs["context"]
    assert (context.ny, context.nx) == shape
    assert grid.shape == shape
    assert grid.transform.a == pytest.approx(0.125 / shape[1])
    assert grid.transform.e == pytest.approx(-0.0625 / shape[0])


def test_linear_increment_uses_region_center_and_both_axes(build, fake_executor):
    region = Region(-150, -149.875, 60, 60.0625, srs=4326)
    # Compare against the shared Fetchez conversion, not a second parser.
    dx, dy = region.increment_pair("1000e")
    assert dx > dy
    grid = build(region=region, increment="1000e")
    assert grid.shape == (int(region.height / dy), int(region.width / dx))
    assert grid.width < int(region.width / dy)


@pytest.mark.parametrize("verbose", [False, True])
@pytest.mark.parametrize("value", [np.nan, np.inf, -np.inf])
def test_no_coverage_raises(build, fake_executor, verbose, value):
    fake_executor.return_value.execute.side_effect = None
    fake_executor.return_value.execute.return_value = SimpleNamespace(
        shift=np.full((4, 8), value), trace=[]
    )
    with pytest.raises(executor.NoCoverageError):
        build(verbose=verbose)


def test_zero_is_valid_coverage(build):
    grid = build()
    assert grid.has_coverage
    assert grid.coverage == 1
    np.testing.assert_array_equal(grid.array, np.zeros((4, 8)))


def test_partial_coverage_is_valid(build, fake_executor):
    values = np.full((4, 8), np.nan)
    values[0, 0] = 0
    fake_executor.return_value.execute.side_effect = None
    fake_executor.return_value.execute.return_value = SimpleNamespace(
        shift=values, trace=[]
    )
    grid = build()
    assert grid.valid_count == 1
    np.testing.assert_array_equal(grid.array, values)


def test_executor_shape_mismatch(build, fake_executor):
    fake_executor.return_value.execute.side_effect = None
    fake_executor.return_value.execute.return_value = SimpleNamespace(
        shift=np.zeros((8, 4)), trace=[]
    )
    with pytest.raises(ValueError, match="shape"):
        build()


def test_write_returns_actual_path(build, tmp_path):
    path = build().write(tmp_path / "grid.gtx")
    assert path == tmp_path / "grid.tif"
    assert path.is_file()


def test_write_preserves_exception(build, monkeypatch, tmp_path):
    error = OSError("injected grid writer failure")
    monkeypatch.setattr(GridWriter, "write", Mock(side_effect=error))
    with pytest.raises(OSError) as caught:
        build().write(tmp_path / "grid.tif")
    assert caught.value is error
