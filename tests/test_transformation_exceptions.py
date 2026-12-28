"""Public API and CLI error contracts; no downloads or HTDP execution."""

from types import SimpleNamespace
from unittest.mock import Mock

import numpy as np
import pytest
import rasterio
from click.testing import CliRunner
from rasterio.transform import from_origin
from transformez import api
from transformez.grid.engine import GridCorruptionError
from transformez.reference.executor import ExecutionError, NoCoverageError
from transformez.reference.fetcher import MissingGridError
from transformez.cli.build import build as build_command
from transformez.cli.shift import transform_raster as shift_command


@pytest.mark.parametrize(
    "error", [ExecutionError, NoCoverageError, MissingGridError, GridCorruptionError]
)
def test_transformation_errors_are_runtime_errors(error):
    # Callers that catch RuntimeError must keep catching failed transformations.
    assert issubclass(error, RuntimeError)


@pytest.mark.parametrize("stage", ["build", "write"])
def test_generate_grid_preserves_exception(monkeypatch, tmp_path, stage):
    error = (
        ExecutionError("injected failure")
        if stage == "build"
        else OSError("write failure")
    )
    grid = Mock()
    factory = Mock(return_value=grid)
    if stage == "build":
        factory.side_effect = error
    else:
        grid.write.side_effect = error
    monkeypatch.setattr(api, "build_shift_grid", factory)
    with pytest.raises(type(error)) as caught:
        api.generate_grid(
            [0, 1, 0, 1],
            "3s",
            "5703",
            "4979",
            out_fn=tmp_path / "grid.tif",
            cache_dir=tmp_path,
        )
    assert caught.value is error
    if stage == "build":
        grid.write.assert_not_called()


@pytest.fixture
def raster_api(monkeypatch, tmp_path):
    source = tmp_path / "input.tif"
    with rasterio.open(
        source,
        "w",
        driver="GTiff",
        width=4,
        height=4,
        count=1,
        dtype="float32",
        crs="EPSG:4326",
        transform=from_origin(-124, 45, 0.01, 0.01),
    ) as dst:
        dst.write(np.ones((4, 4), dtype=np.float32), 1)
    grid = Mock()
    grid.source_reference.vertical.unit_name = "m"
    grid.target_reference.vertical.unit_name = "m"
    aligned = grid.reproject.return_value
    aligned.has_coverage = True
    factory = Mock(return_value=grid)
    apply = Mock(return_value=True)
    monkeypatch.setattr(api, "build_shift_grid", factory)
    monkeypatch.setattr(api.GridEngine, "apply_vertical_shift", apply)
    output = tmp_path / "output.tif"

    def run(**kwargs):
        options = dict(
            input_raster=source,
            datum_in="EPSG:4326+5703",
            datum_out="EPSG:4979",
            output_raster=output,
            cache_dir=tmp_path,
            save_shift=True,
        )
        options.update(kwargs)
        return api.transform_raster(**options)

    return SimpleNamespace(
        run=run, factory=factory, grid=grid, aligned=aligned, apply=apply, output=output
    )


@pytest.mark.parametrize("stage", ["build", "align", "apply", "save_shift"])
def test_transform_raster_preserves_exception(raster_api, stage):
    case = raster_api
    error = OSError(f"injected {stage} failure")
    target = {
        "build": case.factory,
        "align": case.grid.reproject,
        "apply": case.apply,
        "save_shift": case.aligned.write,
    }[stage]
    target.side_effect = error
    with pytest.raises(OSError) as caught:
        case.run()
    assert caught.value is error
    if stage in ("build", "align"):
        case.apply.assert_not_called()
    if stage != "save_shift":
        case.aligned.write.assert_not_called()
    else:
        case.apply.assert_called_once()


def test_no_aligned_coverage(raster_api):
    raster_api.aligned.has_coverage = False
    with pytest.raises(NoCoverageError):
        raster_api.run()
    raster_api.apply.assert_not_called()
    raster_api.aligned.write.assert_not_called()
    assert not raster_api.output.exists()


def test_transform_raster_returns_path(raster_api):
    assert raster_api.run() == str(raster_api.output)
    raster_api.apply.assert_called_once()
    raster_api.aligned.write.assert_called_once_with(
        raster_api.output.with_name("output_shiftgrid.tif")
    )


@pytest.mark.parametrize("command", ["build", "shift"])
def test_cli_failure_reports_reason(monkeypatch, tmp_path, command):
    error = OSError("injected filesystem failure")
    if command == "build":
        monkeypatch.setattr(api, "generate_grid", Mock(side_effect=error))
        cmd = build_command
        args = ["-R", "0/1/0/1", "-E", "3s", "-I", "5703", "-O", "4979"]
    else:
        source = tmp_path / "input.tif"
        source.touch()
        monkeypatch.setattr(api, "transform_raster", Mock(side_effect=error))
        cmd = shift_command
        args = [str(source), "-I", "5703", "-O", "4979"]
    result = CliRunner().invoke(cmd, args)
    assert result.exit_code == 1, result.output
    assert "injected filesystem failure" in result.output
    assert "Successfully" not in result.output


def test_preview_failure_does_not_invalidate_build(monkeypatch):
    monkeypatch.setattr(api, "generate_grid", Mock(return_value=np.zeros((2, 2))))
    monkeypatch.setattr(
        api, "plot_grid", Mock(side_effect=RuntimeError("preview failure"))
    )
    result = CliRunner().invoke(
        build_command,
        ["-R", "0/1/0/1", "-E", "3s", "-I", "5703", "-O", "4979", "--preview"],
    )
    assert result.exit_code == 0, result.output
    assert "Successfully" in result.output
    assert "preview failure" in result.output
