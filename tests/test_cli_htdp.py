"""Tests for the ``transformez htdp`` commands, without a real HTDP build."""

import subprocess
import zipfile
from pathlib import Path

import pytest
from click.testing import CliRunner

from transformez.cli import transformez_cli
from transformez.engines import htdp as htdp_module


@pytest.mark.skipif(
    htdp_module.sys.platform == "win32", reason="HTDP is not compiled on Windows"
)
def test_install_builds_in_extracted_source(monkeypatch, tmp_path):
    def fake_download(url, filename):
        with zipfile.ZipFile(filename, "w") as archive:
            archive.writestr("HTDP-3.5.0/Makefile", "all:\n")
            archive.writestr("HTDP-3.5.0/input/example.txt", "example\n")

    def fake_make(args, *, cwd, **kwargs):
        assert (Path(cwd) / "Makefile").is_file()
        (Path(cwd) / "htdp").write_text("built")
        return subprocess.CompletedProcess(args, 0)

    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(htdp_module.urllib.request, "urlretrieve", fake_download)
    monkeypatch.setattr(htdp_module.shutil, "which", lambda name: f"/usr/bin/{name}")
    monkeypatch.setattr(htdp_module.subprocess, "run", fake_make)

    path = htdp_module.install_htdp_binary("3.5.0", scope="project")

    assert path == tmp_path / "transformez_cache" / "bin" / "htdp_3.5.0"
    assert path.read_text() == "built"


@pytest.fixture
def control(monkeypatch, tmp_path):
    monkeypatch.setattr(htdp_module, "resolve_htdp_path", lambda _: tmp_path / "htdp")
    path = tmp_path / "control.inp"
    path.write_text("4\nout.txt\n")
    return path


def test_run_passes_control_file_to_htdp(monkeypatch, control):
    received = []

    def fake_run(args, *, stdin, **kwargs):
        received.append(stdin.read())
        return subprocess.CompletedProcess(args, 0, stdout="", stderr="")

    monkeypatch.setattr(htdp_module.subprocess, "run", fake_run)
    result = CliRunner().invoke(
        transformez_cli, ["htdp", "run", "--control", str(control)]
    )

    assert result.exit_code == 0, result.output
    assert received == ["4\nout.txt\n"]


def test_run_exits_nonzero_when_htdp_fails(monkeypatch, control):
    def fake_run(args, **kwargs):
        raise subprocess.CalledProcessError(1, args)

    monkeypatch.setattr(htdp_module.subprocess, "run", fake_run)
    result = CliRunner().invoke(
        transformez_cli, ["htdp", "run", "--control", str(control)]
    )

    assert result.exit_code == 1
    assert "HTDP did not run successfully" in result.output


def test_run_rejects_missing_control_file(tmp_path):
    result = CliRunner().invoke(
        transformez_cli, ["htdp", "run", "--control", str(tmp_path / "missing.inp")]
    )

    assert result.exit_code == 2
    assert "does not exist" in result.output
