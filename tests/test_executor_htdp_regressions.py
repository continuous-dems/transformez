"""HTDP engine errors must never become successful reference executions."""

from types import SimpleNamespace
from unittest.mock import Mock

import numpy as np
import pytest

from transformez.engines.htdp import HTDP, HTDPExecutionError
from transformez.reference.executor import (
    ExecutionContext,
    ExecutionError,
    TransformationExecutor,
)
from transformez.reference.planner import FrameOperation
from transformez.reference.fetcher import GridFetcher


@pytest.fixture
def setup_executor(tmp_path):
    context = ExecutionContext(region=Mock(), nx=3, ny=2, cache_dir=tmp_path)
    engine = Mock(spec=HTDP)
    executor = TransformationExecutor(
        context, fetcher=Mock(spec=GridFetcher), htdp=engine
    )
    # Spec mocks satisfy the executor's isinstance dispatch without depending
    # on unrelated planner constructor fields.
    operation = Mock(spec=FrameOperation)
    operation.source_id = 1
    operation.target_id = 10
    operation.epoch_in = 2010.0
    operation.epoch_out = 2020.0
    plan = SimpleNamespace(steps=[operation])
    return executor, engine, plan


def test_htdp_failure_aborts_plan(setup_executor, monkeypatch):
    executor, engine, plan = setup_executor
    failure = HTDPExecutionError("HTDP produced no output")
    engine.run_grid.side_effect = failure
    fallback = Mock()
    monkeypatch.setattr(executor, "_replan_with_fallback", fallback)
    with pytest.raises(ExecutionError, match="HTDP frame transformation failed") as exc:
        executor.execute(plan)
    assert exc.value.__cause__ is failure
    assert "ID:1@2010.0" in str(exc.value)
    assert "ID:10@2020.0" in str(exc.value)
    fallback.assert_not_called()
    engine.run_grid.assert_called_once()


@pytest.mark.parametrize("value", [np.nan, np.inf, -np.inf])
def test_nonfinite_htdp_grid_aborts_plan(setup_executor, value):
    executor, engine, plan = setup_executor
    grid = np.zeros((2, 3), dtype=np.float32)
    grid[0, 0] = value
    engine.run_grid.return_value = grid
    with pytest.raises(ExecutionError, match="non-finite shifts"):
        executor.execute(plan)


def test_wrong_htdp_shape_aborts_plan(setup_executor):
    executor, engine, plan = setup_executor
    engine.run_grid.return_value = np.zeros((3, 2))
    with pytest.raises(ExecutionError, match="unexpected grid shape"):
        executor.execute(plan)


@pytest.mark.parametrize("height", [0.0, 0.7])
def test_valid_htdp_grid_completes_plan(setup_executor, height):
    executor, engine, plan = setup_executor
    engine.run_grid.return_value = np.full((2, 3), height)
    result = executor.execute(plan)
    np.testing.assert_allclose(result.shift, height)
    assert result.requested_plan is plan
    assert len(result.trace) == 1
    assert "HTDP" in result.trace[0]
