"""Offline regression tests for coverage-dependent transformation replanning."""

from dataclasses import replace
from unittest.mock import Mock

import numpy as np
import pytest

from transformez.reference.bindings import OPERATION_BINDINGS
from transformez.reference.executor import (
    ExecutionContext,
    NoCoverageError,
    TransformationExecutor,
)
from transformez.reference.fetcher import GridFetcher, MissingGridError
from transformez.reference.parser import parse_reference
from transformez.reference.planner import FrameOperation, TransformationPlanner
from transformez.reference.resolver import resolve_reference
from fetchez.spatial import parse_region


def grid(value):
    return np.full((2, 3), value, dtype=np.float32)


def plan(source, target):
    return TransformationPlanner.build_plan(
        resolve_reference(parse_reference(source), default_epoch=2010.0),
        resolve_reference(parse_reference(target), default_epoch=2010.0),
    )


@pytest.fixture
def engine(tmp_path):
    context = ExecutionContext(
        region=parse_region("178.25/178.65/-18.30/-17.95")[0],
        nx=3,
        ny=2,
        cache_dir=tmp_path,
    )
    fetcher = Mock(spec=GridFetcher)
    fetcher.fetch_vdatum_chain.return_value = (None, "No VDatum Coverage")
    fetcher.fetch_global_chain.side_effect = lambda datum, **kw: (
        grid({"mss": 20, "lat": 18, "hat": 22}[datum]),
        datum,
    )
    fetcher.fetch_geoid.return_value = (grid(15), "egm2008")
    htdp = Mock()
    htdp.run_grid.return_value = grid(100)
    return TransformationExecutor(context, fetcher=fetcher, htdp=htdp)


def test_source_fallback_matches_explicit_proxy(engine):
    requested = plan("vdatum:msl", "epsg:3855")
    result = engine.execute(requested)
    explicit = engine.execute(plan("global:mss", "epsg:3855"))
    np.testing.assert_array_equal(result.shift, explicit.shift)
    np.testing.assert_array_equal(result.shift, grid(5))
    assert result.requested_plan is requested
    assert result.plan.source.vertical.reference.id == "global:mss"
    assert result.plan.source.coordinate_epoch == requested.source.coordinate_epoch
    assert result.plan.source.horizontal == requested.source.horizontal
    assert not any(isinstance(s, FrameOperation) for s in result.plan.steps)
    assert any("vdatum:msl -> global:mss" in s for s in result.trace)
    engine.htdp.run_grid.assert_not_called()


def test_target_fallback_discards_abandoned_components(engine):
    result = engine.execute(plan("epsg:3855", "vdatum:msl"))
    np.testing.assert_array_equal(result.shift, grid(-5))
    assert result.plan.target.vertical.reference.id == "global:mss"
    assert not any(isinstance(s, FrameOperation) for s in result.plan.steps)
    assert not any("HTDP" in s for s in result.trace)


@pytest.mark.xfail(
    strict=True,
    raises=RuntimeError,
    reason="Target coverage is currently discovered after HTDP; preflight follow-up",
)
def test_target_fallback_does_not_require_htdp(engine):
    """Desired contract: discover absent target coverage before a frame shift."""
    engine.htdp.run_grid.side_effect = RuntimeError("HTDP unavailable")
    result = engine.execute(plan("epsg:3855", "vdatum:msl"))
    np.testing.assert_array_equal(result.shift, grid(-5))
    engine.htdp.run_grid.assert_not_called()


def test_both_endpoints_fallback(engine):
    requested = plan("vdatum:mllw", "vdatum:mhw")
    result = engine.execute(requested)

    np.testing.assert_array_equal(result.shift, grid(-4))

    assert result.requested_plan is requested
    assert result.plan.source.vertical.reference.id == "global:lat"
    assert result.plan.target.vertical.reference.id == "global:hat"

    assert sum("Fallback:" in s for s in result.trace) == 2

    # The effective plan must not contain a frame operation.
    assert not any(isinstance(s, FrameOperation) for s in result.plan.steps)

    # Abandoned frame operations must not appear in the
    # successful execution trace.
    assert not any("HTDP" in s for s in result.trace)


def test_same_effective_proxy_is_identity(engine):
    result = engine.execute(plan("vdatum:msl", "global:mss"))
    np.testing.assert_array_equal(result.shift, grid(0))
    assert not result.plan.steps


@pytest.mark.parametrize("value", [0, 30])
def test_regional_result_retains_nominal_plan(engine, value):
    engine.fetcher.fetch_vdatum_chain.return_value = (grid(value), "regional")
    requested = plan("vdatum:msl", "epsg:3855")
    result = engine.execute(requested)
    np.testing.assert_array_equal(result.shift, grid(value + 100 - 15))
    assert result.plan is requested
    engine.fetcher.fetch_global_chain.assert_not_called()
    engine.htdp.run_grid.assert_called_once()


def test_regional_acquisition_failure_is_not_fallback(engine):
    engine.fetcher.fetch_vdatum_chain.side_effect = MissingGridError("corrupt grid")
    with pytest.raises(MissingGridError, match="corrupt grid"):
        engine.execute(plan("vdatum:msl", "epsg:3855"))
    engine.fetcher.fetch_global_chain.assert_not_called()


def test_failed_global_proxy_propagates(engine):
    engine.fetcher.fetch_global_chain.side_effect = MissingGridError("DTU unavailable")
    with pytest.raises(MissingGridError, match="DTU unavailable"):
        engine.execute(plan("vdatum:msl", "epsg:3855"))


def test_reference_without_proxy_fails(engine):
    with pytest.raises(NoCoverageError):
        engine.execute(plan("vdatum:xgeoid20b", "epsg:3855"))
    engine.fetcher.fetch_global_chain.assert_not_called()


def test_circular_proxy_terminates(engine, monkeypatch):
    for key, proxy in [("vdatum:msl", "vdatum:mllw"), ("vdatum:mllw", "vdatum:msl")]:
        monkeypatch.setitem(
            OPERATION_BINDINGS,
            key,
            replace(OPERATION_BINDINGS[key], global_proxy=proxy),
        )
    with pytest.raises(NoCoverageError):
        engine.execute(plan("vdatum:msl", "epsg:3855"))
    assert engine.fetcher.fetch_vdatum_chain.call_count == 3


# def test_operationless_coverage_error_does_not_trigger_fallback(
#     executor,
#     plan,
#     monkeypatch,
# ):
#     error = NoCoverageError(
#         message="No valid transformation coverage."
#     )

#     execute_plan = Mock(side_effect=error)
#     replan = Mock()

#     monkeypatch.setattr(executor, "_execute_plan", execute_plan)
#     monkeypatch.setattr(executor, "_replan_with_fallback", replan)

#     with pytest.raises(NoCoverageError) as caught:
#         executor.execute(plan)

#     assert caught.value is error
#     execute_plan.assert_called_once()
#     replan.assert_not_called()
