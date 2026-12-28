"""Regression tests for targeted and full regional prefetch."""

import logging
from types import SimpleNamespace
from unittest.mock import Mock
from collections import Counter

import numpy as np
import pytest
from fetchez.spatial import Region
from pyproj import CRS

from transformez import api
from transformez.reference import prefetch as pf
from transformez.reference import executor, planner, parser, resolver
from transformez.reference.fetcher import MissingGridError


@pytest.fixture
def region():
    r = Region(178.25, 178.65, -18.30, -17.95)
    r.srs = 4326
    return r


@pytest.fixture
def targeted(monkeypatch, region):
    source = SimpleNamespace(vertical=object(), horizontal=CRS.from_epsg(4326))
    target = SimpleNamespace(vertical=object(), horizontal=CRS.from_epsg(4326))
    parse = Mock(side_effect=[source, target])
    resolve = Mock(side_effect=lambda ref, **kw: ref)
    plan = SimpleNamespace(steps=[object()])
    build = Mock(return_value=plan)
    normalize = Mock(return_value=region)
    context = Mock(return_value=object())
    engine = Mock()
    engine.execute.return_value = SimpleNamespace(
        shift=np.zeros((10, 10)), trace=["global:mss"]
    )
    factory = Mock(return_value=engine)
    monkeypatch.setattr(parser, "parse_reference", parse)
    monkeypatch.setattr(resolver, "resolve_reference", resolve)
    monkeypatch.setattr(planner.TransformationPlanner, "build_plan", build)
    monkeypatch.setattr(pf, "_normalize_region", normalize)
    monkeypatch.setattr(executor, "ExecutionContext", context)
    monkeypatch.setattr(executor, "TransformationExecutor", factory)
    return SimpleNamespace(
        source=source,
        target=target,
        region=region,
        normalize=normalize,
        context=context,
        factory=factory,
        engine=engine,
        build=build,
        plan=plan,
    )


def test_targeted_prefetch_uses_executor(targeted, tmp_path, caplog):
    with caplog.at_level(logging.INFO):
        assert pf.prefetch_transformation("region", "msl", "4979", tmp_path)
    targeted.normalize.assert_called_once_with(
        "region", fallback_crs=targeted.source.horizontal
    )
    targeted.context.assert_called_once_with(
        region=targeted.region, nx=10, ny=10, cache_dir=tmp_path, verbose=True
    )
    targeted.factory.assert_called_once_with(context=targeted.context.return_value)
    targeted.build.assert_called_once_with(targeted.source, targeted.target)
    targeted.engine.execute.assert_called_once_with(targeted.plan)
    assert "global:mss" in caplog.text
    assert "100/100 cells" in caplog.text


def test_targeted_identity(targeted, tmp_path):
    targeted.plan.steps = []
    assert pf.prefetch_transformation("region", "msl", "msl", tmp_path)
    targeted.factory.assert_not_called()


@pytest.mark.parametrize("value", [np.nan, np.inf, -np.inf])
def test_targeted_no_valid_coverage(targeted, tmp_path, value):
    targeted.engine.execute.return_value.shift[:] = value
    assert not pf.prefetch_transformation("region", "msl", "4979", tmp_path)


def test_targeted_partial_coverage(targeted, tmp_path, caplog):
    targeted.engine.execute.return_value.shift[0, :] = np.nan
    assert pf.prefetch_transformation("region", "msl", "4979", tmp_path)
    assert "partial sample coverage" in caplog.text


def test_targeted_execution_failure(targeted, tmp_path):
    targeted.engine.execute.side_effect = MissingGridError("download failed")
    assert not api.prefetch_region("region", "msl", "4979", cache_dir=tmp_path)


def test_targeted_requires_vertical_reference(targeted, tmp_path):
    targeted.source.vertical = None
    with pytest.raises(ValueError, match="vertical reference"):
        pf.prefetch_transformation("region", "4326", "4979", tmp_path)
    targeted.factory.assert_not_called()


def test_normalize_projected_region():
    r = Region(400000, 401000, 4900000, 4901000)
    r.srs = 32610
    normalized = pf._normalize_region(r)
    assert CRS.from_user_input(normalized.srs) == CRS.from_epsg(4326)
    assert -126 < normalized.xmin < -123
    assert 43 < normalized.ymin < 46
    assert r.xmin == 400000


@pytest.fixture
def inventory(monkeypatch):
    resources = (
        pf.PrefetchResource("dist2coast", "dist2coast", {"variant": "base"}),
        pf.PrefetchResource(
            "vdatum:xgeoid17b",
            "vdatum",
            {"model_name": "xgeoid17b"},
            True,
            "vdatum_model",
        ),
        pf.PrefetchResource("proj:g2018", "proj", {"datatype": "g2018"}, True),
        pf.PrefetchResource("mss", "dtu-subset"),
    )
    fetcher = Mock()
    factory = Mock(return_value=fetcher)
    monkeypatch.setattr(pf, "PREFETCH_RESOURCES", resources)
    monkeypatch.setattr(pf, "GridFetcher", factory)
    return fetcher, factory


@pytest.mark.parametrize("mode", ["success", "absent", "failed", "required_empty"])
def test_full_prefetch(inventory, region, tmp_path, caplog, mode):
    fetcher, factory = inventory

    def acquire(module, **kwargs):
        if module == "dist2coast" and mode == "required_empty":
            return []
        if module == "proj" and mode == "absent":
            return []
        return [tmp_path / "grid.tif"]

    fetcher.fetch_grid.side_effect = acquire
    fetcher.fetch_vdatum_model_paths.return_value = (
        [] if mode == "absent" else [tmp_path / "xgeoid.gtx"]
    )
    if mode == "failed":
        fetcher.fetch_vdatum_model_paths.side_effect = MissingGridError("bad archive")
    with caplog.at_level(logging.INFO):
        assert pf.prefetch_all_resources(region, tmp_path) is (
            mode in {"success", "absent"}
        )
    fetcher.fetch_vdatum_model_paths.assert_called_once_with(model_name="xgeoid17b")
    assert fetcher.fetch_grid.call_count == 3
    assert fetcher.fetch_grid.call_args_list[-1].args == ("dtu-subset",)
    assert factory.call_args.kwargs["nx"] == 10
    if mode == "absent":
        assert "2 acquired, 2 unavailable, 0 failed" in caplog.text
    if mode in {"failed", "required_empty"}:
        assert "1 failed" in caplog.text


def test_resource_inventory():
    resources = {r.name: r for r in pf.PREFETCH_RESOURCES}
    counts = Counter(resource.name for resource in pf.PREFETCH_RESOURCES)

    duplicates = {name: count for name, count in counts.items() if count > 1}

    assert not duplicates, f"Duplicate prefetch resources: {duplicates}"
    assert len(resources) == len(pf.PREFETCH_RESOURCES)
    assert {
        "dist2coast",
        "dtu25-mss",
        "global-tidal-lat",
        "proj:g2018",
        "proj:g2012b",
        "proj:geoid09",
        "vdatum:tss",
        "vdatum:xgeoid17b",
        "vdatum:xgeoid20b",
    } <= resources.keys()
    for model in ("xgeoid17b", "xgeoid20b"):
        r = resources[f"vdatum:{model}"]
        assert r.allow_empty and r.acquisition == "vdatum_model"
        assert r.options == {"model_name": model}
    assert resources["vdatum:tss"].options["extract_names"] == ["tss", ".met", ".inf"]


@pytest.mark.parametrize(
    "source,target,all_flag,expected",
    [
        (None, None, False, "full"),
        ("msl", "4979", True, "full"),
        ("msl", "4979", False, "targeted"),
        ("msl", None, False, "invalid"),
        (None, "4979", False, "invalid"),
    ],
)
def test_api_mode_selection(monkeypatch, tmp_path, source, target, all_flag, expected):
    full = Mock(return_value=True)
    targeted = Mock(return_value=True)
    monkeypatch.setattr(pf, "prefetch_all_resources", full)
    monkeypatch.setattr(pf, "prefetch_transformation", targeted)
    assert api.prefetch_region(
        "region", source, target, fetch_all=all_flag, cache_dir=tmp_path
    ) is (expected != "invalid")
    assert full.call_count == int(expected == "full")
    assert targeted.call_count == int(expected == "targeted")


def test_invalid_region(monkeypatch, tmp_path):
    monkeypatch.setattr(pf, "parse_region", lambda region: [])
    assert not api.prefetch_region("invalid", fetch_all=True, cache_dir=tmp_path)


def test_xgeoid_resource_inventory():
    from transformez.reference.bindings import OPERATION_BINDINGS
    from transformez.reference.prefetch import PREFETCH_RESOURCES
    from transformez.reference.vdatum import VDATUM_TSS_REFERENCES

    expected_models = {
        binding.provider_datum.casefold()
        for binding in OPERATION_BINDINGS.values()
        if (
            binding.provider == "vdatum"
            and binding.provider_datum is not None
            and binding.provider_datum.casefold().startswith("xgeoid")
        )
    }

    expected_models.update(
        reference.split(":")[-1].casefold()
        for reference in VDATUM_TSS_REFERENCES.values()
        if reference.casefold().startswith("vdatum:xgeoid")
    )

    resources = [
        resource
        for resource in PREFETCH_RESOURCES
        if resource.name.startswith("vdatum:xgeoid")
    ]

    assert len(resources) == len(expected_models)

    assert {resource.name for resource in resources} == {
        f"vdatum:{model}" for model in expected_models
    }

    for resource in resources:
        model = resource.name.split(":")[-1]

        assert resource.module == "vdatum"
        assert resource.acquisition == "vdatum_model"
        assert resource.options == {"model_name": model}
        assert resource.allow_empty is True
