#!/usr/bin/env python
# -*- coding: utf-8 -*-

"""
transformez.reference.executor
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~

Execute a resolved TransformationPlan and accumulate the execution trace.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, replace
from pathlib import Path

import numpy as np
from fetchez.spatial import Region

from .fetcher import GridFetcher
from .planner import (
    FrameOperation,
    GridOperation,
    PlanOperation,
    TransformationPlan,
    TransformationPlanner,
)
from transformez.engines.htdp import HTDP, HTDPExecutionError

from .parser import parse_reference
from .resolver import resolve_reference

logger = logging.getLogger(__name__)


class ExecutionError(RuntimeError):
    """Base error raised when a planned transformation cannot be executed."""


class UnsupportedOperationError(ExecutionError):
    """Raised when the executor cannot execute a planned operation."""


class NoCoverageError(ExecutionError):
    """A transformation or planned operation has no usable coverage."""

    def __init__(
        self,
        operation: GridOperation | None = None,
        *,
        message: str | None = None,
    ) -> None:
        self.operation = operation

        if message is None:
            if operation is not None:
                message = (
                    f"No geographic coverage for {operation.reference.reference.id!r}."
                )
            else:
                message = "No valid transformation coverage."

        super().__init__(message)


@dataclass(frozen=True, slots=True)
class ExecutionContext:
    """Runtime information required to execute a transformation plan."""

    region: Region
    nx: int
    ny: int
    cache_dir: Path

    decay_pixels: int = 100
    decay_distance_m: float | None = None
    buffer_distance_m: float = 0.0
    max_vdatum_extension_m: float | None = None
    extrapolate_inland: bool = False
    use_stations: bool = False

    verbose: bool = False


@dataclass(frozen=True, slots=True)
class ExecutionResult:
    """Result produced by executing a TransformationPlan."""

    shift: np.ndarray
    plan: TransformationPlan
    trace: list[str]  # Stores the human-readable trace of executed steps

    requested_plan: TransformationPlan | None = None

    @property
    def shape(self) -> tuple[int, ...]:
        return self.shift.shape


class TransformationExecutor:
    """Execute transformation operations produced by TransformationPlanner."""

    def __init__(
        self,
        context: ExecutionContext,
        fetcher: GridFetcher | None = None,
        htdp: HTDP | None = None,
    ):
        self.context = context

        self.fetcher = fetcher or GridFetcher(
            region=context.region,
            nx=context.nx,
            ny=context.ny,
            cache_dir=context.cache_dir,
            decay_pixels=context.decay_pixels,
            decay_distance_m=context.decay_distance_m,
            buffer_distance_m=context.buffer_distance_m,
            max_vdatum_extension_m=context.max_vdatum_extension_m,
            extrapolate_inland=context.extrapolate_inland,
            use_stations=context.use_stations,
            verbose=context.verbose,
        )

        self.htdp = htdp or HTDP(verbose=context.verbose)

    def _replan_with_fallback(
        self,
        plan: TransformationPlan,
        operation: GridOperation,
    ) -> TransformationPlan:
        """Rebuild a plan using a declared fallback realization."""

        fallback_id = operation.binding.global_proxy

        if fallback_id is None:
            raise NoCoverageError(operation)

        if operation.direction == "to_native":
            endpoint = plan.source
        else:
            endpoint = plan.target

        fallback = resolve_reference(
            parse_reference(fallback_id),
            inherited_horizontal=endpoint.horizontal,
            default_epoch=endpoint.coordinate_epoch,
        )

        if fallback.vertical is None:
            raise ExecutionError(f"Fallback {fallback_id!r} has no vertical reference.")

        effective_endpoint = replace(
            endpoint,
            vertical=fallback.vertical,
        )

        logger.warning(
            "No regional coverage for %s; using global proxy %s.",
            operation.reference.reference.id,
            fallback_id,
        )

        if operation.direction == "to_native":
            source = effective_endpoint
            target = plan.target
        else:
            source = plan.source
            target = effective_endpoint

        return TransformationPlanner.build_plan(source, target)

    def execute(
        self,
        plan: TransformationPlan,
    ) -> ExecutionResult:
        """Execute a plan, applying declared coverage fallbacks."""

        effective_plan = plan
        fallback_trace: list[str] = []
        attempted: set[tuple[str, str]] = set()

        while True:
            try:
                result = self._execute_plan(effective_plan)

                return replace(
                    result,
                    requested_plan=plan,
                    trace=fallback_trace + result.trace,
                )

            except NoCoverageError as exc:
                operation = exc.operation
                if operation is None:
                    raise

                reference_id = operation.reference.reference.id
                fallback_id = operation.binding.global_proxy

                key = (reference_id, operation.direction)

                if fallback_id is None or key in attempted:
                    raise

                attempted.add(key)

                effective_plan = self._replan_with_fallback(
                    effective_plan,
                    operation,
                )

                fallback_trace.append(
                    f"Fallback: {reference_id} -> {fallback_id} (no regional coverage)"
                )

    def _execute_plan(self, plan: TransformationPlan) -> ExecutionResult:
        """Execute all vertical operations in a transformation plan."""

        shift = np.zeros(
            (self.context.ny, self.context.nx),
            dtype=np.float32,
        )

        trace = []

        for step in plan.steps:
            component, desc = self.execute_step(step)

            if component.shape != shift.shape:
                raise ExecutionError(
                    "Operation returned an unexpected grid shape: "
                    f"{component.shape} != {shift.shape}"
                )

            shift += component.astype(np.float32, copy=False)

            # Format the direction cleanly for the log
            if isinstance(step, GridOperation):
                op_sign = "+" if step.direction == "to_native" else "-"
            else:
                op_sign = "+"

            trace.append(f"{op_sign} [{desc}]")

        return ExecutionResult(
            shift=shift,
            plan=plan,
            trace=trace,
        )

    def execute_step(self, operation: PlanOperation) -> tuple[np.ndarray, str]:
        """Execute a single planned operation, returning the array and its description."""

        if isinstance(operation, GridOperation):
            return self._execute_grid_operation(operation)

        if isinstance(operation, FrameOperation):
            return self._execute_frame_operation(operation)

        raise UnsupportedOperationError(
            f"Unsupported plan operation: {type(operation).__name__}"
        )

    def _execute_grid_operation(
        self,
        operation: GridOperation,
    ) -> tuple[np.ndarray, str]:
        """Execute a vertical reference <-> native-frame operation."""

        engine = operation.binding.engine

        if engine == "vdatum_grid":
            shift, desc = self._execute_vdatum_grid(operation)
        elif engine == "geoid_grid":
            shift, desc = self._execute_geoid_grid(operation)
        elif engine == "global_model":
            shift, desc = self._execute_global_model(operation)
        elif engine == "proj":
            shift, desc = self._execute_proj_grid(operation)
        else:
            raise UnsupportedOperationError(
                f"Grid engine {engine!r} is not supported by the executor."
            )

        return self._apply_direction(shift, operation.direction), desc

    def _execute_vdatum_grid(
        self,
        operation: GridOperation,
    ) -> tuple[np.ndarray, str]:
        """Generate the native-frame shift for a VDatum reference."""

        datum_name = operation.binding.provider_datum

        if datum_name is None:
            raise ExecutionError(
                f"VDatum binding {operation.binding.reference_id!r} "
                "does not define provider_datum."
            )

        shift, source_desc = self.fetcher.fetch_vdatum_chain(
            datum_name,
            operation.reference.model,
        )

        if shift is None:
            raise NoCoverageError(operation)
            # raise ExecutionError(
            #     f"Unable to build VDatum shift for "
            #     f"{operation.reference.reference.id!r}."
            # )

        return shift, f"VDatum({datum_name}) -> {source_desc}"

    def _execute_global_model(
        self,
        operation: GridOperation,
    ) -> tuple[np.ndarray, str]:
        """Generate a global-model <-> ellipsoid shift."""

        datum_name = operation.binding.provider_datum

        if datum_name is None:
            raise ExecutionError(
                f"Global-model binding {operation.binding.reference_id!r} "
                "does not define provider_datum."
            )

        model = operation.binding.provider

        shift, source_desc = self.fetcher.fetch_global_chain(
            datum_name,
            model=model,
        )

        return shift, f"GlobalModel({model}:{datum_name}) -> {source_desc}"

    def _execute_geoid_grid(
        self,
        operation: GridOperation,
    ) -> tuple[np.ndarray, str]:
        """Generate a geoid-backed reference <-> ellipsoid shift."""

        model = operation.reference.model or operation.binding.default_model

        if model is None:
            raise ExecutionError(
                f"Reference {operation.reference.reference.id!r} "
                "does not define a geoid model."
            )

        shift, source_desc = self.fetcher.fetch_geoid(model)

        return shift, f"Geoid({source_desc})"

    def _execute_proj_grid(
        self,
        operation: GridOperation,
    ) -> tuple[np.ndarray, str]:
        """Temporary compatibility path for PROJ/CDN-backed vertical grids."""

        model = operation.reference.model or operation.binding.default_model

        if model is None:
            raise ExecutionError(
                f"PROJ-backed reference {operation.reference.reference.id!r} "
                "does not define an executable model."
            )

        shift, source_desc = self.fetcher.fetch_geoid(model)

        return shift, f"Geoid({source_desc})"

    def _execute_frame_operation(
        self,
        operation: FrameOperation,
    ) -> tuple[np.ndarray, str]:
        """Execute an HTDP frame and/or epoch transformation."""

        if operation.epoch_in is None or operation.epoch_out is None:
            raise ExecutionError(
                "HTDP FrameOperation requires concrete input and output epochs."
            )

        try:
            shift = self.htdp.run_grid(
                region=self.context.region,
                nx=self.context.nx,
                ny=self.context.ny,
                frame_id_in=operation.source_id,
                frame_id_out=operation.target_id,
                epoch_in=str(operation.epoch_in),
                epoch_out=str(operation.epoch_out),
            )
        except HTDPExecutionError as exc:
            raise ExecutionError(
                f"HTDP frame transformation failed: "
                f"ID:{operation.source_id}@{operation.epoch_in} -> "
                f"ID:{operation.target_id}@{operation.epoch_out}: "
                f"{exc}"
            ) from exc

        if not np.isfinite(shift).all():
            raise ExecutionError(
                "HTDP frame transformation returned non-finite shifts."
            )

        desc = f"HTDP(ID:{operation.source_id}@{operation.epoch_in} -> ID:{operation.target_id}@{operation.epoch_out})"
        return shift, desc

    @staticmethod
    def _apply_direction(
        shift: np.ndarray,
        direction: str,
    ) -> np.ndarray:
        """Apply traversal direction to a native-reference shift."""

        if direction == "to_native":
            return shift

        if direction == "from_native":
            return -shift

        raise UnsupportedOperationError(
            f"Unknown grid-operation direction: {direction!r}"
        )
