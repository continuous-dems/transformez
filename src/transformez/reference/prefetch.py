#!/usr/bin/env python
# -*- coding: utf-8 -*-

"""
transformez.reference.prefetch
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~

Fetch and cache the necessary transformation resources.

:copyright: (c) 2010-2026 Regents of the University of Colorado
:license: MIT, see LICENSE for more details.
"""

from dataclasses import dataclass, field
from typing import Any, Literal
import logging

import numpy as np
from pyproj import CRS

from fetchez.spatial import Region, parse_region

from transformez.reference.fetcher import GridFetcher, MissingGridError
from transformez.grid.shift import _region_to_wgs84
from transformez.reference.bindings import OPERATION_BINDINGS
from transformez.reference.vdatum import VDATUM_TSS_REFERENCES

logger = logging.getLogger(__name__)


PREFETCH_GRID_SIZE = 10


@dataclass(frozen=True, slots=True)
class PrefetchResource:
    """A downloadable transformation resource."""

    name: str
    module: str
    options: dict[str, Any] = field(default_factory=dict)
    allow_empty: bool = False

    acquisition: Literal[
        "grid",
        "vdatum_model",
    ] = "grid"


_GLOBAL_RESOURCES = (
    PrefetchResource(
        name="dist2coast",
        module="dist2coast",
        options={"variant": "base"},
    ),
    PrefetchResource(
        name="dtu25-mss",
        module="dtu-subset",
    ),
    PrefetchResource(
        name="global-tidal-lat",
        module="seanoe",
        options={
            "datatype": "lat",
            "query": "lat",
        },
    ),
)


def _proj_resource(model: str) -> PrefetchResource:
    return PrefetchResource(
        name=f"proj:{model}",
        module="proj",
        options={
            "datatype": model,
            "query": model,
        },
        allow_empty=True,
    )


def _proj_models() -> tuple[str, ...]:
    models = {
        "g2018",
        "g2012b",
        "geoid09",
    }

    for binding in OPERATION_BINDINGS.values():
        if binding.provider != "proj":
            continue

        if binding.engine not in {"geoid_grid", "proj"}:
            continue

        for model in (
            binding.default_model,
            binding.provider_datum,
        ):
            if model:
                models.add(model.split(":")[-1].casefold())

    return tuple(sorted(models))


_PROJ_RESOURCES = tuple(_proj_resource(model) for model in _proj_models())


def _vdatum_resources() -> tuple[PrefetchResource, ...]:
    datums = {
        binding.provider_datum.casefold()
        for binding in OPERATION_BINDINGS.values()
        if (
            binding.engine == "vdatum_grid"
            and binding.provider == "vdatum"
            and binding.provider_datum is not None
            and not binding.provider_datum.casefold().startswith("xgeoid")
        )
    }

    # MSL transformations use the TSS surface directly.
    datums.difference_update({"msl", "lmsl", "5714"})
    datums.add("tss")

    return tuple(
        PrefetchResource(
            name=f"vdatum:{datum}",
            module="vdatum",
            options={
                "datatype": datum,
                "query": datum,
                "extract_names": (
                    ["tss", ".met", ".inf"]
                    if datum == "tss"
                    else [datum, "tss", ".met", ".inf"]
                ),
            },
            allow_empty=True,
        )
        for datum in sorted(datums)
    )


def _xgeoid_resources() -> tuple[PrefetchResource, ...]:
    """Enumerate supported VDatum xGEOID models."""

    # Models required by regional VDatum TSS normalization.
    models = {
        reference.split(":")[-1].casefold()
        for reference in VDATUM_TSS_REFERENCES.values()
        if reference.casefold().startswith("vdatum:xgeoid")
    }

    # Additional explicitly supported xGEOID references.
    models.update(
        binding.provider_datum.casefold()
        for binding in OPERATION_BINDINGS.values()
        if (
            binding.provider == "vdatum"
            and binding.provider_datum is not None
            and binding.provider_datum.casefold().startswith("xgeoid")
        )
    )

    return tuple(
        PrefetchResource(
            name=f"vdatum:{model}",
            module="vdatum",
            options={"model_name": model},
            allow_empty=True,
            acquisition="vdatum_model",
        )
        for model in sorted(models)
    )


PREFETCH_RESOURCES = (
    *_GLOBAL_RESOURCES,
    *_PROJ_RESOURCES,
    *_vdatum_resources(),
    *_xgeoid_resources(),
)


def _normalize_region(
    region: list[float] | str | Region,
    fallback_crs: CRS | None = None,
) -> Region:
    """Normalize a prefetch region to the WGS84 working domain."""

    if isinstance(region, Region):
        region_obj = region
    else:
        regions = parse_region(region)
        if not regions:
            raise ValueError(f"Could not parse region: {region}")

        region_obj = regions[0]

    return _region_to_wgs84(region_obj, fallback_crs)


def prefetch_all_resources(
    region,
    cache_dir,
    verbose=True,
) -> bool:
    """Acquire all requested resources and report failures."""

    failures: dict[str, str] = {}
    acquired: list[str] = []
    unavailable: list[str] = []

    region_obj = _normalize_region(region)

    fetcher = GridFetcher(
        region=region_obj,
        nx=PREFETCH_GRID_SIZE,
        ny=PREFETCH_GRID_SIZE,
        cache_dir=cache_dir,
        verbose=verbose,
    )

    for resource in PREFETCH_RESOURCES:
        logger.info("Prefetching %s...", resource.name)

        try:
            if resource.acquisition == "vdatum_model":
                files = fetcher.fetch_vdatum_model_paths(
                    **resource.options,
                )
            else:
                files = fetcher.fetch_grid(
                    resource.module,
                    **resource.options,
                )

            if not files:
                if resource.allow_empty:
                    unavailable.append(resource.name)
                    logger.info(
                        "  No resources returned for %s.",
                        resource.name,
                    )
                    continue

                raise MissingGridError("No usable resources returned.")

            acquired.append(resource.name)

        except Exception as exc:
            failures[resource.name] = str(exc)

            logger.error(
                "Failed to acquire %s: %s",
                resource.name,
                exc,
            )

    logger.info(
        "Prefetch summary: %d acquired, %d unavailable, %d failed.",
        len(acquired),
        len(unavailable),
        len(failures),
    )

    for name, reason in failures.items():
        logger.error("  %s: %s", name, reason)

    return not failures


def prefetch_transformation(
    region,
    datum_in,
    datum_out,
    cache_dir,
    verbose=True,
) -> bool:
    """Acquire resources by executing a lightweight transformation."""

    from transformez.reference.executor import (
        ExecutionContext,
        TransformationExecutor,
    )
    from transformez.reference.planner import TransformationPlanner
    from transformez.reference.resolver import resolve_reference
    from transformez.reference.parser import parse_reference

    src_ref = parse_reference(datum_in)
    dst_ref = parse_reference(datum_out)

    if src_ref.vertical is None or dst_ref.vertical is None:
        raise ValueError("A vertical reference is required.")

    region_obj = _normalize_region(
        region,
        fallback_crs=src_ref.horizontal,
    )

    source = resolve_reference(
        src_ref,
        default_epoch=2010.0,
    )

    target = resolve_reference(
        dst_ref,
        default_epoch=2010.0,
    )

    plan = TransformationPlanner.build_plan(source, target)

    if not plan.steps:
        logger.info("Identity transformation; no resources required.")
        return True

    context = ExecutionContext(
        region=region_obj,
        nx=PREFETCH_GRID_SIZE,
        ny=PREFETCH_GRID_SIZE,
        cache_dir=cache_dir,
        verbose=verbose,
    )

    executor = TransformationExecutor(context=context)
    result = executor.execute(plan)

    logger.info("Prefetch transformation execution trace:")

    for step in result.trace:
        logger.info("  %s", step)

    valid_count = int(np.count_nonzero(np.isfinite(result.shift)))
    total_count = result.shift.size

    if valid_count == 0:
        logger.error("Prefetch transformation produced no valid coverage.")
        return False

    if valid_count < total_count:
        logger.warning(
            "Prefetch transformation has partial sample coverage. "
            "Production-resolution coverage may differ."
        )

    logger.info(
        "Prefetch sample coverage: %.2f%% (%d/%d cells).",
        100.0 * valid_count / total_count,
        valid_count,
        total_count,
    )

    return True
