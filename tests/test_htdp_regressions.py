"""Regression tests for HTDP workspace isolation and fail-closed execution."""

from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock
import subprocess
import tempfile

import numpy as np
import pytest

from transformez.engines import htdp as htdp_module
from transformez.engines.htdp import HTDP, HTDPExecutionError


@pytest.fixture
def engine(monkeypatch, tmp_path):
    binary = tmp_path / "htdp"
    # No actual executable is needed: subprocess.run is mocked below.
    monkeypatch.setattr(htdp_module.shutil, "which", lambda _: str(binary))
    return HTDP(htdp_bin=str(binary))


@pytest.fixture
def grid_args():
    return dict(
        region=SimpleNamespace(xmin=-124.0, xmax=-123.0, ymin=45.0, ymax=46.0),
        nx=3,
        ny=2,
        frame_id_in=1,
        frame_id_out=10,
        epoch_in="2010.0",
        epoch_out="2010.0",
    )


def test_default_executable_resolution(monkeypatch, tmp_path):
    binary = tmp_path / "htdp"
    resolve = Mock(return_value=binary)
    monkeypatch.setattr(htdp_module, "resolve_htdp_path", resolve)
    engine = HTDP()
    assert engine.htdp_bin == binary
    assert engine.has_htdp
    resolve.assert_called_once_with(engine.version)


def test_missing_executable_raises(monkeypatch, grid_args):
    monkeypatch.setattr(htdp_module, "resolve_htdp_path", lambda _: None)
    engine = HTDP()
    assert not engine.has_htdp
    with pytest.raises(HTDPExecutionError, match="HTDP is required"):
        engine.run_grid(**grid_args)


@pytest.mark.parametrize("explicit", ["htdp", "bin/htdp"])
def test_explicit_executable_resolution(monkeypatch, tmp_path, explicit):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(htdp_module.shutil, "which", lambda _: explicit)
    assert HTDP(htdp_bin=explicit).htdp_bin == (tmp_path / explicit).resolve()


@pytest.mark.parametrize("height", [0.0, 0.7])
@pytest.mark.parametrize("dimensions", [(3, 2), (73, 61)])
def test_long_workspace(engine, monkeypatch, tmp_path, grid_args, height, dimensions):
    root = tmp_path / ("long_directory_" * 7)
    root.mkdir()
    monkeypatch.setattr(tempfile, "tempdir", str(root))
    original_cwd = Path.cwd()
    grid_args.update(nx=dimensions[0], ny=dimensions[1])
    workspaces = []

    def fake_run(args, **kwargs):
        cwd = Path(kwargs["cwd"])
        workspaces.append(cwd)
        assert cwd.parent == root
        assert Path(args[0]).is_absolute()
        assert kwargs["check"] is True
        control = kwargs["stdin"].read().splitlines()
        assert control[1] == "htdp_out.txt"
        assert control[9] == "htdp_in.txt"
        assert str(root) not in "\n".join(control)
        input_path = cwd / control[9]
        output_path = cwd / control[1]
        assert len(str(input_path)) > 80
        assert len(str(output_path)) > 80
        rows = input_path.read_text().splitlines()
        assert len(rows) == min(dimensions[0], 50) * min(dimensions[1], 50)
        output = []
        for row in reversed(rows):
            lat, lon, _, tag = row.split()
            output.append(f"{lat} {lon} {height} {tag}\n")
        output_path.write_text("".join(output))
        return subprocess.CompletedProcess(args, 0, stdout="", stderr="")

    monkeypatch.setattr(htdp_module.subprocess, "run", fake_run)
    for _ in range(2):
        grid = engine.run_grid(**grid_args)
        assert grid.shape == (dimensions[1], dimensions[0])
        np.testing.assert_allclose(grid, height, atol=1e-7)
        assert Path.cwd() == original_cwd
    assert workspaces[0] != workspaces[1]
    assert all(not path.exists() for path in workspaces)


@pytest.mark.parametrize(
    "overrides, message",
    [
        ({"frame_id_in": None}, "frame_id_in or epsg_in"),
        ({"frame_id_out": None}, "frame_id_out or epsg_out"),
        ({"frame_id_in": None, "epsg_in": -1}, "EPSG -1"),
        ({"frame_id_out": None, "epsg_out": -1}, "EPSG -1"),
    ],
)
def test_invalid_frame_raises(engine, monkeypatch, grid_args, overrides, message):
    run = Mock()
    monkeypatch.setattr(engine, "run_cmd", run)
    grid_args.update(overrides)
    with pytest.raises(HTDPExecutionError, match=message):
        engine.run_grid(**grid_args)
    run.assert_not_called()


def test_missing_output_raises(engine, monkeypatch, grid_args):
    monkeypatch.setattr(engine, "run_cmd", Mock(return_value=True))
    with pytest.raises(HTDPExecutionError, match="produced no output"):
        engine.run_grid(**grid_args)


@pytest.mark.parametrize("stderr, stdout", [("HTDP failed", ""), ("", "HTDP failed")])
def test_subprocess_failure(engine, monkeypatch, grid_args, caplog, stderr, stdout):
    def fail(args, **kwargs):
        raise subprocess.CalledProcessError(1, args, output=stdout, stderr=stderr)

    monkeypatch.setattr(htdp_module.subprocess, "run", fail)
    with pytest.raises(HTDPExecutionError, match="execution failed"):
        engine.run_grid(**grid_args)
    assert "HTDP failed" in caplog.text


ROWS = [
    '45 123 0.7 "PNT_0_0"\n',
    '45 124 0.8 "PNT_1_0"\n',
    '46 123 0.9 "PNT_0_1"\n',
    '46 124 1.0 "PNT_1_1"\n',
]


@pytest.mark.parametrize(
    "rows",
    [
        [],
        ROWS[:1],
        ROWS[:-1],
        ROWS[:-1] + [ROWS[0]],
        ROWS[:-1] + ['46 124 nan "PNT_1_1"\n'],
        ROWS[:-1] + ['46 124 inf "PNT_1_1"\n'],
        ROWS[:-1] + ['46 124 invalid "PNT_1_1"\n'],
        ROWS[:-1] + ['46 124 1.0 "PNT_9_9"\n'],
        ROWS[:-1] + ["PNT_1_1 outside of the modeled region\n"],
    ],
    ids=[
        "empty",
        "one-point",
        "truncated",
        "duplicate-with-missing",
        "nan",
        "inf",
        "malformed",
        "out-of-bounds",
        "outside-region",
    ],
)
def test_incomplete_output_raises(engine, tmp_path, rows):
    output = tmp_path / "out.txt"
    output.write_text("".join(rows))
    with pytest.raises(HTDPExecutionError):
        engine._read_grid(output, (2, 2))


def test_complete_output_maps_point_ids(engine, tmp_path):
    output = tmp_path / "out.txt"
    output.write_text("header\n" + "".join(reversed(ROWS)))
    np.testing.assert_allclose(
        engine._read_grid(output, (2, 2)), [[0.7, 0.8], [0.9, 1.0]]
    )


def test_duplicate_complete_output_raises(engine, tmp_path):
    output = tmp_path / "out.txt"
    output.write_text("".join(ROWS + [ROWS[0]]))
    with pytest.raises(HTDPExecutionError, match="[Dd]uplicate"):
        engine._read_grid(output, (2, 2))
