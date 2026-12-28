"""Protect the distinction between empty discovery and failed acquisition."""

from unittest.mock import Mock

import pytest
from fetchez.spatial import Region
from transformez.reference import fetcher as fm
from transformez.reference import prefetch as pf


@pytest.fixture
def fetcher(tmp_path):
    return fm.GridFetcher(
        region=Region(178.25, 178.65, -18.30, -17.95),
        nx=10,
        ny=10,
        cache_dir=tmp_path,
        htdp_tool=Mock(),
        verbose=False,
    )


def test_generic_empty_discovery(fetcher, monkeypatch):
    get = Mock(return_value=[])
    monkeypatch.setattr(fm.fetchez.api, "get", get)
    assert fetcher.fetch_grid("proj", datatype="g2018") == []
    assert get.call_args.kwargs["ignore_failures"] is False


@pytest.mark.parametrize("kind", ["missing", "unsupported", "empty_archive"])
def test_generic_unusable_resources(fetcher, monkeypatch, tmp_path, kind):
    path = (
        tmp_path
        / {
            "missing": "missing.tif",
            "unsupported": "file.txt",
            "empty_archive": "file.zip",
        }[kind]
    )
    if kind != "missing":
        path.touch()
    monkeypatch.setattr(fm.fetchez.api, "get", Mock(return_value=[str(path)]))
    monkeypatch.setattr(fm, "p_f_extract", Mock(return_value=[]))
    with pytest.raises(fm.MissingGridError, match="no usable raster"):
        fetcher.fetch_grid("proj")


def test_generic_download_failure(fetcher, monkeypatch):
    monkeypatch.setattr(fm.fetchez.api, "get", Mock(side_effect=OSError("network")))
    with pytest.raises(OSError, match="network"):
        fetcher.fetch_grid("proj")


def test_vdatum_empty_discovery(fetcher, monkeypatch):
    module = Mock()
    module.results = []
    run = Mock()
    monkeypatch.setattr(fm, "VDatum", Mock(return_value=module))
    monkeypatch.setattr(fm, "run_fetchez", run)
    assert fetcher.fetch_vdatum_model_paths("xgeoid17b") == []
    run.assert_not_called()
    with pytest.raises(fm.MissingGridError, match="unavailable"):
        fetcher._fetch_vdatum_model_grid("xgeoid17b")


@pytest.mark.parametrize("kind", ["empty", "status", "no_path", "missing_path"])
def test_vdatum_failed_acquisition(fetcher, monkeypatch, tmp_path, kind):
    module = Mock()
    module.results = [{"url": "example"}]
    entries = {
        "empty": [],
        "status": [(module, {"status": 1, "url": "example"})],
        "no_path": [(module, {"status": 0})],
        "missing_path": [
            (module, {"status": 0, "dst_fn": str(tmp_path / "missing.gtx")})
        ],
    }[kind]
    monkeypatch.setattr(fm, "VDatum", Mock(return_value=module))
    monkeypatch.setattr(fm, "run_fetchez", Mock(return_value=entries))
    with pytest.raises(fm.MissingGridError):
        fetcher.fetch_vdatum_model_paths("xgeoid20b")


@pytest.mark.parametrize("nested", [False, True])
def test_vdatum_archive_member(fetcher, monkeypatch, tmp_path, nested):
    archive = tmp_path / "model.zip"
    archive.touch()
    grid = tmp_path / "xgeoid.gtx"
    grid.touch()
    member = "native/xgeoid.gtx"
    entry = {"dst_fn": str(archive)}
    if nested:
        entry["metadata"] = {"archive_member": member}
    else:
        entry["archive_member"] = member
    monkeypatch.setattr(fetcher, "_fetch_vdatum_entries", Mock(return_value=[entry]))
    extract = Mock(return_value=[grid])
    monkeypatch.setattr(fm, "p_f_extract", extract)
    assert fetcher.fetch_vdatum_model_paths("xgeoid20b") == [grid]
    extract.assert_called_once_with(archive, outdir=tmp_path, members=[member])


@pytest.mark.parametrize("kind", ["no_member", "empty_extraction", "exception"])
def test_vdatum_model_extraction_failure(fetcher, monkeypatch, tmp_path, kind):
    archive = tmp_path / "model.zip"
    archive.touch()
    entry = {"dst_fn": str(archive)}
    if kind != "no_member":
        entry["archive_member"] = "xgeoid.gtx"
    monkeypatch.setattr(fetcher, "_fetch_vdatum_entries", Mock(return_value=[entry]))
    extract = Mock(return_value=[])
    if kind == "exception":
        extract.side_effect = OSError("bad archive")
    monkeypatch.setattr(fm, "p_f_extract", extract)
    with pytest.raises(OSError if kind == "exception" else fm.MissingGridError):
        fetcher.fetch_vdatum_model_paths("xgeoid17b")


def test_full_prefetch_empty_regional_discovery(fetcher, monkeypatch, tmp_path):
    # Exercise actual fetcher methods through the full prefetch loop.
    global_grid = tmp_path / "global.nc"
    global_grid.touch()
    monkeypatch.setattr(
        fm.fetchez.api,
        "get",
        lambda **kw: (
            [str(global_grid)]
            if kw["module"] in {"dist2coast", "dtu-subset", "seanoe"}
            else []
        ),
    )
    module = Mock()
    module.results = []
    monkeypatch.setattr(fm, "VDatum", Mock(return_value=module))
    monkeypatch.setattr(pf, "GridFetcher", Mock(return_value=fetcher))
    assert pf.prefetch_all_resources(fetcher.region, tmp_path)
