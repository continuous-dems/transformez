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
    root = (tmp_path / ("long_directory_" * 7)).resolve()
    root.mkdir()
    monkeypatch.setattr(tempfile, "tempdir", str(root))
    original_cwd = Path.cwd()
    grid_args.update(nx=dimensions[0], ny=dimensions[1])
    workspaces = []

    def fake_run(args, **kwargs):
        cwd = Path(kwargs["cwd"])
        workspaces.append(cwd)
        assert cwd.parent.resolve() == root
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


@pytest.mark.parametrize(
    "stderr, stdout",
    [
        ("HTDP failed", ""),
        ("", "HTDP failed"),
    ],
)
def test_subprocess_failure(
    engine,
    monkeypatch,
    grid_args,
    caplog,
    stderr,
    stdout,
):
    def fail(args, **kwargs):
        raise subprocess.CalledProcessError(
            1,
            args,
            output=stdout,
            stderr=stderr,
        )

    monkeypatch.setattr(htdp_module.subprocess, "run", fail)

    with pytest.raises(
        HTDPExecutionError,
        match="execution failed",
    ) as caught:
        engine.run_grid(**grid_args)

    assert "HTDP failed" in str(caught.value)
    assert "HTDP failed" in caplog.text
    assert "status 1" in str(caught.value)


def test_run_cmd_preserves_unexpected_exception(
    engine,
    monkeypatch,
    tmp_path,
):
    control = tmp_path / "htdp.inp"
    control.write_text("test control input\n")

    error = RuntimeError("Unexpected internal failure")

    monkeypatch.setattr(
        htdp_module.subprocess,
        "run",
        Mock(side_effect=error),
    )

    with pytest.raises(RuntimeError) as caught:
        engine.run_cmd(control)

    assert caught.value is error


@pytest.mark.parametrize("path_kind", ["path", "string", "relative-string"])
def test_run_cmd_success(engine, monkeypatch, tmp_path, path_kind):
    control = tmp_path / "htdp.inp"
    control.write_text("control input\n")
    monkeypatch.chdir(tmp_path.parent)
    argument = {
        "path": control,
        "string": str(control),
        "relative-string": str(control.relative_to(tmp_path.parent)),
    }[path_kind]

    def run(args, **kwargs):
        assert Path(args[0]).is_absolute()
        assert kwargs["cwd"] == tmp_path.resolve()
        assert kwargs["stdin"].read() == "control input\n"
        assert kwargs["capture_output"] is True
        assert kwargs["text"] is True
        assert kwargs["check"] is True
        return subprocess.CompletedProcess(args, 0, "Normal completion", "")

    mock = Mock(side_effect=run)
    monkeypatch.setattr(htdp_module.subprocess, "run", mock)
    assert engine.run_cmd(argument) is True
    mock.assert_called_once()
    assert Path.cwd() == tmp_path.parent


@pytest.mark.parametrize("stream", ["stdout", "stderr"])
@pytest.mark.parametrize("marker", ["ABNORMAL TERMINATION", "Abnormal termination"])
def test_run_grid_abnormal_termination(engine, monkeypatch, grid_args, stream, marker):
    def run(args, **kwargs):
        # Even a complete output file must not override an explicit failure.
        cwd = Path(kwargs["cwd"])
        rows = (cwd / "htdp_in.txt").read_text().splitlines()
        (cwd / "htdp_out.txt").write_text("\n".join(rows) + "\n")
        output = {"stdout": "", "stderr": ""}
        output[stream] = f"Invalid reference frame ID\n{marker}\n"
        return subprocess.CompletedProcess(args, 0, **output)

    monkeypatch.setattr(htdp_module.subprocess, "run", run)
    with pytest.raises(HTDPExecutionError, match="execution failed") as caught:
        engine.run_grid(**grid_args)
    message = str(caught.value)
    assert "exit status 0" in message
    assert "Invalid reference frame ID" in message
    assert marker in message
    assert f"HTDP {stream} (tail):" in message


@pytest.mark.parametrize("output_kind", ["missing", "incomplete", "duplicate"])
def test_run_grid_output_failure_diagnostics(
    engine, monkeypatch, grid_args, output_kind
):
    def run(args, **kwargs):
        cwd = Path(kwargs["cwd"])
        if output_kind != "missing":
            rows = (cwd / "htdp_in.txt").read_text().splitlines()
            rows = rows[:1] if output_kind == "incomplete" else rows + rows[:1]
            (cwd / "htdp_out.txt").write_text("\n".join(rows) + "\n")
        return subprocess.CompletedProcess(
            args, 0, "Diagnostic stdout", "Diagnostic stderr"
        )

    monkeypatch.setattr(htdp_module.subprocess, "run", run)
    expected = {
        "missing": "produced no output",
        "incomplete": "incomplete transformation grid",
        "duplicate": "Duplicate HTDP output point",
    }
    with pytest.raises(HTDPExecutionError, match=expected[output_kind]) as caught:
        engine.run_grid(**grid_args)
    assert "Diagnostic stdout" in str(caught.value)
    assert "Diagnostic stderr" in str(caught.value)
    if output_kind != "missing":
        assert isinstance(caught.value.__cause__, HTDPExecutionError)


def test_run_grid_diagnostic_tails_are_bounded(engine, monkeypatch, grid_args):
    stdout = (
        "OLD STDOUT\n"
        + "\n".join(f"line {i}" for i in range(30))
        + "\n"
        + "x" * 5000
        + "STDOUT END"
    )
    stderr = (
        "OLD STDERR\n"
        + "\n".join(f"warning {i}" for i in range(30))
        + "\n"
        + "y" * 5000
        + "STDERR END"
    )
    monkeypatch.setattr(
        htdp_module.subprocess,
        "run",
        Mock(return_value=subprocess.CompletedProcess([], 0, stdout, stderr)),
    )
    with pytest.raises(HTDPExecutionError, match="produced no output") as caught:
        engine.run_grid(**grid_args)
    message = str(caught.value)
    assert "OLD STDOUT" not in message
    assert "OLD STDERR" not in message
    assert "STDOUT END" in message
    assert "STDERR END" in message
    for label in ("stdout", "stderr"):
        tail = message.split(f"HTDP {label} (tail):\n", 1)[1].split(
            "\nHTDP stderr (tail):", 1
        )[0]
        assert len(tail) <= 2000
        assert len(tail.splitlines()) <= 10


def test_run_grid_diagnostic_line_limit(engine, monkeypatch, grid_args):
    stdout = "\n".join(f"diagnostic {i:02d}" for i in range(30))
    monkeypatch.setattr(
        htdp_module.subprocess,
        "run",
        Mock(return_value=subprocess.CompletedProcess([], 0, stdout, "")),
    )
    with pytest.raises(HTDPExecutionError) as caught:
        engine.run_grid(**grid_args)
    tail = str(caught.value).split("HTDP stdout (tail):\n", 1)[1]
    assert tail.splitlines() == [f"diagnostic {i:02d}" for i in range(20, 30)]


def test_run_grid_resets_diagnostics(engine, monkeypatch, grid_args):
    run = Mock(
        side_effect=[
            subprocess.CompletedProcess(
                [], 0, "OLD STDOUT\nABNORMAL TERMINATION", "OLD STDERR"
            ),
            subprocess.CompletedProcess([], 0, "NEW STDOUT", ""),
            OSError("launch failed"),
        ]
    )
    monkeypatch.setattr(htdp_module.subprocess, "run", run)
    with pytest.raises(HTDPExecutionError, match="abnormal termination"):
        engine.run_grid(**grid_args)
    with pytest.raises(HTDPExecutionError, match="produced no output") as caught:
        engine.run_grid(**grid_args)
    assert "NEW STDOUT" in str(caught.value)
    assert "OLD STDOUT" not in str(caught.value)
    assert "OLD STDERR" not in str(caught.value)
    assert "abnormal termination" not in str(caught.value).lower()
    with pytest.raises(HTDPExecutionError, match="launch failed") as caught:
        engine.run_grid(**grid_args)
    assert "NEW STDOUT" not in str(caught.value)
    assert "OLD STDERR" not in str(caught.value)


def test_run_cmd_missing_binary_diagnostic(engine, monkeypatch):
    engine.htdp_bin = None
    run = Mock()
    monkeypatch.setattr(htdp_module.subprocess, "run", run)
    assert engine.run_cmd() is False
    assert "No HTDP binary available" in str(
        engine._execution_error("Execution failed")
    )
    run.assert_not_called()


def test_run_cmd_missing_control_file(engine, monkeypatch, tmp_path):
    run = Mock()
    monkeypatch.setattr(htdp_module.subprocess, "run", run)
    assert engine.run_cmd(str(tmp_path / "missing.inp")) is False
    assert "missing.inp" in str(engine._execution_error("Execution failed"))
    run.assert_not_called()


@pytest.mark.parametrize("success", [True, False])
def test_run_cmd_interactive(engine, monkeypatch, success):
    run = Mock(return_value=subprocess.CompletedProcess([], 0))
    if not success:
        run.side_effect = subprocess.CalledProcessError(1, [engine.htdp_bin])
    monkeypatch.setattr(htdp_module.subprocess, "run", run)
    assert engine.run_cmd() is success
    run.assert_called_once_with(
        [engine.htdp_bin], stdin=htdp_module.sys.stdin, check=True
    )
    if not success:
        assert "status 1" in str(engine._execution_error("Execution failed"))
