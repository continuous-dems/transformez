"""Atomic publication regressions for GridWriter and GridEngine.

Use real GeoTIFFs and the real Fetchez atomic_output context manager;
only inject failures at the Rasterio writer boundary.
"""

from contextlib import contextmanager
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest
import rasterio
from rasterio.transform import from_origin
from pyproj import CRS
from fetchez.spatial import Region
from transformez.grid.io import GridWriter
from transformez.grid.engine import GridEngine


TRANSFORM = from_origin(-124, 45, 0.01, 0.01)
NODATA = -9999.0


class InjectedFailure(OSError):
    pass


def write_dem(path, data):
    with rasterio.open(
        path,
        "w",
        driver="GTiff",
        height=data.shape[0],
        width=data.shape[1],
        count=1,
        dtype="float32",
        crs="EPSG:4326",
        transform=TRANSFORM,
        nodata=NODATA,
        tiled=True,
        blockxsize=16,
        blockysize=16,
    ) as dst:
        dst.write(data, 1)


@pytest.fixture
def raster_case(tmp_path):
    data = np.full((32, 32), 10, dtype=np.float32)
    data[0, 0] = NODATA
    shift = np.full_like(data, 0.75)
    shift[0, 1] = np.nan
    shift[0, 2] = 0
    src = tmp_path / "source.tif"
    write_dem(src, data)
    grid = SimpleNamespace(
        array=shift,
        shape=shift.shape,
        crs=CRS.from_epsg(4326),
        transform=TRANSFORM,
        provenance={"operation": "atomic-test"},
    )
    return src, data, grid


def write_grid(path, data):
    return GridWriter.write(
        path,
        data,
        Region(-124, -123.68, 44.68, 45),
        transform=TRANSFORM,
        nodata=NODATA,
        tags={"operation": "atomic-test"},
    )


def assert_raster(path, expected):
    with rasterio.open(path) as src:
        np.testing.assert_allclose(src.read(1), expected)
        assert src.crs.to_epsg() == 4326
        assert src.transform.almost_equals(TRANSFORM)
        assert src.nodata == NODATA
        assert src.dtypes == ("float32",)
        assert src.tags()["operation"] == "atomic-test"


@pytest.mark.parametrize("existing", [False, True])
def test_grid_writer_success(tmp_path, existing):
    destination = tmp_path / "nested" / "grid.tif"
    data = np.arange(32 * 32, dtype=np.float32).reshape(32, 32)
    if existing:
        destination.parent.mkdir()
        write_dem(destination, np.zeros_like(data))
    assert write_grid(destination, data) == destination
    assert_raster(destination, data)
    assert set(destination.parent.iterdir()) == {destination}


@pytest.mark.parametrize("existing", [False, True])
def test_vertical_shift_success(tmp_path, raster_case, existing):
    src, data, grid = raster_case
    destination = tmp_path / "nested" / "shifted.tif"
    if existing:
        destination.parent.mkdir()
        write_dem(destination, np.zeros_like(data))
    source_bytes = src.read_bytes()
    assert GridEngine.apply_vertical_shift(src, grid, destination) is True
    expected = data + grid.array
    expected[(data == NODATA) | np.isnan(grid.array)] = NODATA
    assert_raster(destination, expected)
    assert src.read_bytes() == source_bytes
    assert set(destination.parent.iterdir()) == {destination}


@pytest.fixture
def inject_writer(monkeypatch):
    """Wrap actual writers without replacing readers or atomic_output."""
    real_open = rasterio.open

    def install(destination, failure=None, fail_write=1):
        original = destination.read_bytes() if destination.exists() else None
        state = SimpleNamespace(writes=0, closed=False, temporary=None)

        def assert_unpublished():
            if original is None:
                assert not destination.exists()
            else:
                assert destination.read_bytes() == original

        class WriterProxy:
            def __init__(self, writer):
                self.writer = writer

            def __getattr__(self, name):
                return getattr(self.writer, name)

            def write(self, *args, **kwargs):
                self.writer.write(*args, **kwargs)
                state.writes += 1
                assert_unpublished()
                if failure == "write" and state.writes == fail_write:
                    raise InjectedFailure("injected write failure")

            def update_tags(self, *args, **kwargs):
                self.writer.update_tags(*args, **kwargs)
                if failure == "tags":
                    raise InjectedFailure("injected tags failure")

        @contextmanager
        def writer_context(path, mode, *args, **kwargs):
            state.temporary = Path(path)
            assert state.temporary != destination
            assert state.temporary.parent == destination.parent
            assert state.temporary.suffix == destination.suffix
            try:
                with real_open(path, mode, *args, **kwargs) as writer:
                    yield WriterProxy(writer)
            finally:
                state.closed = writer.closed
            assert_unpublished()
            if failure == "close":
                raise InjectedFailure("injected close failure")

        def patched_open(path, mode="r", *args, **kwargs):
            if mode == "w":
                return writer_context(path, mode, *args, **kwargs)
            return real_open(path, mode, *args, **kwargs)

        monkeypatch.setattr(rasterio, "open", patched_open)
        return state

    return install


@pytest.mark.parametrize("existing", [False, True])
@pytest.mark.parametrize("failure", ["write", "tags", "close"])
@pytest.mark.parametrize("operation", ["grid", "shift"])
def test_failed_output_is_not_published(
    tmp_path, raster_case, inject_writer, existing, failure, operation
):
    src, data, grid = raster_case
    destination = tmp_path / "output.tif"
    if existing:
        write_dem(destination, np.full_like(data, 99))
    before = destination.read_bytes() if existing else None
    source_before = src.read_bytes()
    files_before = set(tmp_path.iterdir())
    # Shift writes four 16x16 blocks; fail after the second actual write.
    fail_write = 2 if operation == "shift" else 1
    state = inject_writer(destination, failure, fail_write)
    with pytest.raises(InjectedFailure, match=f"injected {failure} failure"):
        if operation == "grid":
            write_grid(destination, data)
        else:
            GridEngine.apply_vertical_shift(src, grid, destination)
    assert state.closed
    assert state.temporary is not None and not state.temporary.exists()
    if failure == "write":
        assert state.writes == fail_write
    if failure == "close":
        assert state.writes == (4 if operation == "shift" else 1)
    if existing:
        assert destination.read_bytes() == before
    else:
        assert not destination.exists()
    assert src.read_bytes() == source_before
    assert set(tmp_path.iterdir()) == files_before


@pytest.mark.parametrize("operation", ["grid", "shift"])
def test_output_not_visible_until_writer_closed(
    tmp_path, raster_case, inject_writer, operation
):
    src, data, grid = raster_case
    destination = tmp_path / "output.tif"
    write_dem(destination, np.full_like(data, 99))
    state = inject_writer(destination)
    if operation == "grid":
        write_grid(destination, data)
        expected = data
    else:
        GridEngine.apply_vertical_shift(src, grid, destination)
        expected = data + grid.array
        expected[(data == NODATA) | np.isnan(grid.array)] = NODATA
    assert state.closed
    assert not state.temporary.exists()
    assert_raster(destination, expected)
    assert set(tmp_path.iterdir()) == {src, destination}


@pytest.mark.parametrize("existing", [False, True])
@pytest.mark.parametrize("mismatch", ["shape", "CRS", "transform"])
def test_shift_validation_failure(tmp_path, raster_case, existing, mismatch):
    src, data, grid = raster_case
    destination = tmp_path / "output.tif"
    if existing:
        write_dem(destination, np.full_like(data, 99))
    before = destination.read_bytes() if existing else None
    files_before = set(tmp_path.iterdir())
    if mismatch == "shape":
        grid.array = grid.array[:-1]
        grid.shape = grid.array.shape
    elif mismatch == "CRS":
        grid.crs = CRS.from_epsg(3857)
    else:
        grid.transform = from_origin(-123, 45, 0.01, 0.01)
    with pytest.raises(ValueError, match=mismatch):
        GridEngine.apply_vertical_shift(src, grid, destination)
    assert set(tmp_path.iterdir()) == files_before
    if existing:
        assert destination.read_bytes() == before
    else:
        assert not destination.exists()
