#!/usr/bin/env python
# -*- coding: utf-8 -*-

"""
transformez.api
~~~~~~~~~~~~~~~
High-level Python Interface for Transformez.

Usage::

    import transformez

    # Generate a shift grid (returns a numpy array)
    shift_array = transformez.generate_grid(
        region=[-90, -89, 29, 30],
        increment="3s",
        datum_in="mllw",
        datum_out="5703",
    )

    # Transform an existing DEM directly
    out_file = transformez.transform_raster(
        input_raster="my_dem_mllw.tif",
        datum_in="mllw",
        datum_out="5703:g2012b",
        output_raster="my_dem_navd88.tif",
    )
"""

import logging
from pathlib import Path
import numpy as np
from typing import List, Union, Optional, Tuple, Any, Literal
from dataclasses import dataclass

from pyproj import Transformer, CRS

from transformez.utils import RasterQuery, UNITS
from transformez.progress import ProgressCallback
from transformez.grid.engine import GridEngine
from transformez.grid.engine import plot_grid as plot_grid
from transformez.reference.types import ReferenceInput
from transformez.reference.parser import parse_reference
from transformez.grid.shift import ShiftGrid, build_shift_grid

from fetchez.spatial import parse_region, Region

logger = logging.getLogger(__name__)


MissingCoveragePolicy = Literal["nan", "raise", "preserve"]


@dataclass(frozen=True, slots=True)
class TransformationComponents:
    horizontal: Transformer | None
    vertical: ShiftGrid | None


def generate_grid(
    region: Union[List[float], str, Region],
    increment: Union[str, float],
    datum_in: ReferenceInput,
    datum_out: ReferenceInput,
    epoch_in: str = "2010.0",
    epoch_out: str = "2010.0",
    decay_pixels: int = 100,
    decay_distance_m: Optional[float] = None,
    buffer_distance_m: Optional[float] = None,
    max_vdatum_extension_m: Optional[float] = None,
    extrapolate_inland: bool = False,
    out_fn: Optional[str | Path] = None,
    cache_dir: Optional[str | Path] = None,
    use_stations: bool = False,
    verbose: bool = False,
    progress_callback: ProgressCallback | None = None,
) -> np.ndarray:
    """Generate a vertical shift grid for a specific region.

    Args:
        region: Bounds as [W, E, S, N], a 'loc:' string, or a Region object.
        increment: Resolution (e.g., '3s' or 0.0008333).
        datum_in: Source datum (e.g., 'mllw', '5703').
        datum_out: Target datum (e.g., '4979', '6319').
        epoch_in: Source epoch (e.g., '2010.0').
        epoch_out: Target epoch (e.g., '2010.0').
        decay_pixels: Legacy pixel-based inland decay distance.
        decay_distance_m: Inland decay distance in meters. When set,
            this takes precedence over ``decay_pixels``.
        buffer_distance_m: Distance inland, in meters, to retain the full coastal
            shift before inland decay begins.
        max_vdatum_extension_m: Optional maximum inland distance where VDatum
            coverage may extend the effective water domain.
        extrapolate_inland: No decay will be performed and the shift values
             will be extrapolated for the entire region.
        out_fn: If provided, saves the grid to this file (.tif).
        cache_dir: Path to store downloaded grids.
        use_stations: Force RBF interpolation using live tide stations.
        verbose: Enable debug logging.
        progress_callback: Callback for progress reporting.

    Returns:
        Two-dimensional array of vertical corrections in meters.

    Raises:
        Exception: Grid generation or output writing failures
        propagate to the caller.
    """

    cache_dir = (
        Path(cache_dir) if cache_dir is not None else Path.cwd() / "transformez_cache"
    )
    shift_grid = build_shift_grid(
        region,
        increment,
        datum_in,
        datum_out,
        epoch_in,
        epoch_out,
        decay_pixels,
        decay_distance_m,
        buffer_distance_m or 0.0,
        max_vdatum_extension_m,
        extrapolate_inland,
        cache_dir,
        use_stations,
        verbose,
        progress_callback,
    )

    if out_fn is not None:
        written_path = shift_grid.write(out_fn)
        logger.info("Saved shift grid to %s", written_path)

    return shift_grid.array


def build_components(
    src_srs: str,
    dst_srs: str,
    region: Region | str | list[float] | None = None,
    increment: str | float = "3s",
    cache_dir: str | Path | None = None,
    **vertical_options: Any,
) -> TransformationComponents:
    source = parse_reference(src_srs)
    target = parse_reference(dst_srs)

    cache_dir = Path(cache_dir) if cache_dir else None

    if isinstance(region, Region):
        region_obj = region
    else:
        regions = parse_region(region)
        if not regions:
            raise ValueError(f"Could not parse region: {region}")
        region_obj = regions[0]

    horizontal = None
    if source.horizontal and target.horizontal:
        if source.horizontal != target.horizontal:
            horizontal = Transformer.from_crs(
                source.horizontal,
                target.horizontal,
                always_xy=True,
            )

    vertical = None
    if source.vertical or target.vertical:
        if source.vertical is None or target.vertical is None:
            logger.debug(
                "Skipping vertical transformation for %s -> %s: "
                "one reference has no vertical component.",
                src_srs,
                dst_srs,
            )
        else:
            vertical = build_shift_grid(
                region=region_obj,
                increment=increment,
                datum_in=src_srs,
                datum_out=dst_srs,
                cache_dir=cache_dir,
                **vertical_options,
            )

            if source.horizontal is not None:
                vertical = vertical.reproject(source.horizontal)

    return TransformationComponents(
        horizontal=horizontal,
        vertical=vertical,
    )


def transform_raster(
    input_raster: str | Path,
    *,
    datum_in: ReferenceInput | None = None,
    datum_out: ReferenceInput,
    epoch_in: str = "2010.0",
    epoch_out: str = "2010.0",
    decay_pixels: int = 100,
    decay_distance_m: Optional[float] = None,
    buffer_distance_m: Optional[float] = None,
    max_vdatum_extension_m: Optional[float] = None,
    extrapolate_inland: bool = False,
    output_raster: Optional[str | Path] = None,
    cache_dir: Optional[str | Path] = None,
    z_unit_in: str = "auto",
    z_unit_out: str = "auto",
    use_stations: bool = False,
    save_shift: bool = False,
    verbose: bool = False,
) -> str:
    """Apply a vertical datum transformation directly to an existing raster file.

    Args:
        input_raster: Path to the input DEM.
        datum_in: Source datum of the DEM.
        datum_out: Target datum for the output DEM.
        epoch_in: Source epoch (e.g., '2010.0').
        epoch_out: Target epoch (e.g., '2010.0').
        output_raster: Path to save the transformed DEM. Auto-named if None.
        decay_pixels: Legacy pixel-based inland decay distance.
        decay_distance_m: Physical inland decay distance in meters. When set,
            this takes precedence over ``decay_pixels``.
        buffer_distance_m: Distance inland, in meters, to retain the full coastal
            shift before physical decay begins.
        max_vdatum_extension_m: Optional maximum inland distance where VDatum
            coverage may extend the effective water domain.
        extrapolate_inland: No decay will be performed and the shift values
             will be extrapolated for the entire region.
        cache_dir: Path to store downloaded grids.
        z_unit_in: Input DEM z units ('auto', 'm', 'ft', 'us-ft').
        z_unit_out: Output DEM z units ('auto', 'm', 'ft', 'us-ft').
        use_stations: Force RBF interpolation using live tide stations.
        save_shift: Save the generated shift raster to disk.
        verbose: Enable debug logging.

    Returns:
        Path to the successfully transformed output raster.

    Raises:
        ValueError: If the source raster or transformation
        parameters are invalid.
        Exception: Transformation and raster output failures
        propagate to the caller.

    Notes:
        The transformed raster is published atomically. When
        save_shift=True, the accompanying shift grid is written
        separately. Failure to write the shift grid does not roll
        back an already completed raster transformation.
    """

    import rasterio

    cache_dir = (
        Path(cache_dir) if cache_dir is not None else Path.cwd() / "transformez_cache"
    )
    input_raster = Path(input_raster)

    if not input_raster.exists():
        raise ValueError(f"Input raster not found: {input_raster}")

    if output_raster is None:
        out_label = str(datum_out).replace(":", "_").replace(" ", "_")
        output_raster = input_raster.with_name(
            f"{input_raster.stem}_trans_{out_label}{input_raster.suffix}"
        )
    else:
        output_raster = Path(output_raster)

    with rasterio.open(input_raster) as src:
        native_crs = src.crs
        native_bounds = src.bounds
        # native_transform = src.transform
        nx, ny = src.width, src.height

    native_pyproj_crs = (
        CRS.from_user_input(native_crs) if native_crs is not None else None
    )

    native_ref = (
        parse_reference(native_pyproj_crs) if native_pyproj_crs is not None else None
    )

    if datum_in is None:
        if native_ref is None:
            raise ValueError("Input raster has no CRS; datum_in must be specified.")

        source_ref = native_ref
        effective_datum_in: ReferenceInput = native_ref
    else:
        source_ref = parse_reference(datum_in)
        effective_datum_in = datum_in

    source_horizontal = (
        source_ref.horizontal
        if source_ref.horizontal_specified
        else native_ref.horizontal
        if native_ref
        else None
    )

    if source_horizontal is None:
        raise ValueError("Unable to determine the input raster's horizontal CRS.")

    region_obj = Region(
        native_bounds.left,
        native_bounds.right,
        native_bounds.bottom,
        native_bounds.top,
    )

    region_obj.srs = source_horizontal
    shift_grid = build_shift_grid(
        region_obj,
        "3s",
        effective_datum_in,
        datum_out,
        epoch_in,
        epoch_out,
        decay_pixels,
        decay_distance_m,
        buffer_distance_m or 0.0,
        max_vdatum_extension_m,
        extrapolate_inland,
        cache_dir,
        use_stations,
        verbose,
    )

    if (
        shift_grid.source_reference.vertical is not None
        and shift_grid.target_reference.vertical is not None
    ):
        if z_unit_in == "auto":
            z_unit_in = shift_grid.source_reference.vertical.unit_name

        if z_unit_out == "auto":
            z_unit_out = shift_grid.target_reference.vertical.unit_name

    aligned_shift = shift_grid.reproject(
        source_horizontal,
        dst_region=region_obj,
        dst_shape=(ny, nx),
    )

    if not aligned_shift.has_coverage:
        from transformez.reference.executor import NoCoverageError

        raise NoCoverageError(
            message=(
                "The aligned vertical shift grid contains no valid "
                f"transformation coverage for {input_raster}."
            )
        )

    GridEngine.apply_vertical_shift(
        src_dem=input_raster,
        shift_grid=aligned_shift,
        dst_dem=output_raster,
        z_unit_in=z_unit_in,
        z_unit_out=z_unit_out,
    )

    if save_shift:
        shift_fn = output_raster.with_name(f"{output_raster.stem}_shiftgrid.tif")
        aligned_shift.write(shift_fn)

    return str(output_raster)


class PointTransformer:
    """Unified API for transforming spatial coordinates (X, Y, Z).

    Handles horizontal reprojection, vertical datum shifts via cached
    grids, and vertical unit conversion.

    Missing vertical transformation coverage is controlled by
    ``handle_missing_coverage``:

    - ``"nan"``: Return NaN elevations for points without a valid
      vertical correction (default).
    - ``"raise"``: Raise ValueError if any queried point lacks a valid
      vertical correction.
    - ``"preserve"``: Retain the original elevation without applying
      a vertical datum correction. Horizontal reprojection and
      vertical unit conversion are still performed.

    The preserve policy may produce elevations with mixed vertical
    references and should only be used when explicitly intended.
    """

    def __init__(
        self,
        src_srs: str,
        dst_srs: str,
        region: Any,
        z_unit_in: str = "m",
        z_unit_out: str = "m",
        cache_dir: Optional[str | Path] = None,
        handle_missing_coverage: MissingCoveragePolicy = "nan",
    ):
        if handle_missing_coverage not in ("nan", "raise", "preserve"):
            raise ValueError(
                f"Invalid missing coverage policy: "
                f"{handle_missing_coverage!r}. "
                "Expected 'nan', 'raise', or 'preserve'."
            )

        self.handle_missing_coverage = handle_missing_coverage
        cache_dir = (
            Path(cache_dir)
            if cache_dir is not None
            else Path.cwd() / "transformez_cache"
        )
        components = build_components(
            src_srs,
            dst_srs,
            region=region,
            cache_dir=cache_dir,
        )
        self.raster_query: RasterQuery | None

        self.horz_transformer = components.horizontal

        self.grid_path: Path | None

        if components.vertical is not None:
            self.grid_path = components.vertical.write()
            self.raster_query = RasterQuery(self.grid_path, default_nodata=np.nan)
        else:
            self.grid_path = None
            self.raster_query = None

        self.factor_in = UNITS.get_unit_factor_m(z_unit_in)
        self.factor_out = UNITS.get_unit_factor_m(z_unit_out)

    def transform(
        self,
        x: Union[float, np.ndarray],
        y: Union[float, np.ndarray],
        z: Union[float, np.ndarray],
    ) -> Tuple[
        Union[float, np.ndarray], Union[float, np.ndarray], Union[float, np.ndarray]
    ]:
        """Transforms coordinates horizontally and vertically.
        Accepts and returns either single scalar floats or NumPy arrays.

        Args:
            x: float or array of x value(s)
            y: float or array of y value(s)
            z: float or array of z value(s)

        Returns:
            Tuple of transformed x, y and z floats or arrays.
        """

        is_scalar = np.isscalar(x)

        # --- Vertical Transformation ---
        if self.raster_query:
            q_x = np.array([x]) if is_scalar else np.array(x)
            q_y = np.array([y]) if is_scalar else np.array(y)

            shift_meters = self.raster_query.query(q_x, q_y)
            missing = ~np.isfinite(shift_meters)

            if missing.any():
                if self.handle_missing_coverage == "raise":
                    raise ValueError(
                        "Vertical transformation unavailable for "
                        f"{np.count_nonzero(missing)}/{missing.size} points."
                    )

                elif self.handle_missing_coverage == "preserve":
                    shift_meters = np.where(missing, 0.0, shift_meters)

                else:
                    shift_meters = np.where(missing, np.nan, shift_meters)

            z_meters = (np.array(z) * self.factor_in) + shift_meters
            z_out = z_meters / self.factor_out

            if is_scalar:
                z_out = float(z_out[0])
        else:
            z_out = (np.array(z) * self.factor_in) / self.factor_out
            if is_scalar:
                z_out = float(z_out)

        # --- Horizontal Transformation ---
        if self.horz_transformer is not None:
            out_x, out_y = self.horz_transformer.transform(x, y)
        else:
            out_x, out_y = x, y

        return out_x, out_y, z_out


def prefetch_region(
    region: Union[List[float], str, Region],
    datum_in: Optional[str] = None,
    datum_out: Optional[str] = None,
    fetch_all: bool = False,
    cache_dir: Optional[str | Path] = None,
    verbose: bool = True,
) -> bool:
    """Populate the transformation resource cache.

    Targeted mode executes a lightweight transformation,
    acquiring the resources required by its resolved plan.

    Full mode acquires supported transformation resources
    applicable to the requested region.

    Returns:
        True if the requested prefetch operation succeeded,
        otherwise False.
    """

    from transformez.reference.prefetch import (
        prefetch_all_resources,
        prefetch_transformation,
    )

    cache_path = (
        Path(cache_dir) if cache_dir is not None else Path.cwd() / "transformez_cache"
    )

    full_mode = fetch_all or (datum_in is None and datum_out is None)

    try:
        cache_path.mkdir(parents=True, exist_ok=True)

        if not full_mode:
            if datum_in is None or datum_out is None:
                raise ValueError(
                    "Targeted prefetch requires both datum_in and datum_out."
                )

            success = prefetch_transformation(
                region=region,
                datum_in=datum_in,
                datum_out=datum_out,
                cache_dir=cache_path,
                verbose=verbose,
            )

        else:
            success = prefetch_all_resources(
                region=region,
                cache_dir=cache_path,
                verbose=verbose,
            )

        if success:
            logger.info("Successfully completed regional prefetch.")
        else:
            logger.error("Regional prefetch incomplete.")

        return success

    except Exception as exc:
        logger.exception("Prefetch failed: %s", exc)
        return False
