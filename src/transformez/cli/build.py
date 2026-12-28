#!/usr/bin/env python
# -*- coding: utf-8 -*-

"""
transformez.cli.build
~~~~~~~~~~~~~~~~~~~~~

:copyright: (c) 2010-2026 Regents of the University of Colorado
:license: MIT, see LICENSE for more details.
"""

import click
from pathlib import Path
import logging

from fetchez.cli.utils import FetchezMainCommand

from transformez import api
from transformez.progress import ProgressEvent


logger = logging.getLogger(__name__)


# =====================================================================
# GENERATE SHIFT GRID
# =====================================================================
@click.command("build", cls=FetchezMainCommand)
@click.option("-R", "--region", required=True, help="Bounding box or location string.")
@click.option(
    "-E",
    "--increment",
    required=True,
    help=(
        "Grid resolution (e.g., 1s, (1/9)s, 30e for meters, "
        "or 1s/3s for separate X/Y increments)."
    ),
)
@click.option(
    "-I",
    "--input-datum",
    required=True,
    help="Source Datum (e.g., 'vdatum:mllw', 'epsg:5703').",
)
@click.option(
    "-O",
    "--output-datum",
    required=True,
    help="Target Datum (e.g., 'epsg:4979', 'epsg:5703').",
)
@click.option("--out", "-o", help="Output filename (default: auto-named).")
@click.option(
    "--decay-pixels",
    type=int,
    default=100,
    help="DEPRECATED: Pixel-based inland decay distance; use --decay-distance.",
)
@click.option(
    "--decay-distance",
    type=click.FloatRange(min=0.0),
    default=None,
    metavar="METERS",
    help="Distance over which tidal shifts decay to zero inland.",
)
@click.option(
    "--buffer-distance",
    type=click.FloatRange(min=0.0),
    default=None,
    metavar="METERS",
    help="Distance inland to preserve the full coastal shift before decay begins.",
)
@click.option(
    "--max-vdatum-extension",
    type=click.FloatRange(min=0.0),
    default=None,
    metavar="METERS",
    help="Maximum inland extension of valid VDatum coverage beyond the shoreline.",
)
@click.option(
    "--no-inland-decay",
    "extrapolate_inland",
    is_flag=True,
    help="Disable inland decay of tidal shifts. Use with caution: tidal transformations may then extend far inland.",
)
@click.option(
    "--use-stations",
    is_flag=True,
    help="Use tide-station interpolation for tidal transformations when available.",
)
@click.option(
    "--preview", is_flag=True, help="Display a preview of the generated shift grid."
)
def build(
    region: str,
    increment: str,
    input_datum: str,
    output_datum: str,
    out: str | None,
    decay_pixels: int,
    decay_distance: float | None,
    buffer_distance: float | None,
    max_vdatum_extension: float | None,
    extrapolate_inland: bool,
    use_stations: bool,
    preview: bool,
) -> None:
    """Build a vertical datum shift grid for a region."""

    click.secho(
        f"Generating vertical shift grid for region: {region}...",
        fg="cyan",
        bold=True,
    )
    click.echo(f"   Shift: {input_datum} ➔ {output_datum} @ {increment}")

    out_fn = str(
        Path(
            out
            or f"shift_{input_datum.replace(':', '_')}_to_"
            f"{output_datum.replace(':', '_')}.tif"
        ).with_suffix(".tif")
    )

    def cli_callback(event: ProgressEvent):
        click.secho(
            f"[{event.progress:<3}%] ({event.stage}): {event.message}", fg="cyan"
        )

    try:
        result = api.generate_grid(
            region=region,
            increment=increment,
            datum_in=input_datum,
            datum_out=output_datum,
            decay_pixels=decay_pixels,
            decay_distance_m=decay_distance,
            buffer_distance_m=buffer_distance,
            max_vdatum_extension_m=max_vdatum_extension,
            extrapolate_inland=extrapolate_inland,
            out_fn=out_fn,
            use_stations=use_stations,
            verbose=True,
            progress_callback=cli_callback,
        )
    except Exception as exc:
        logger.debug(
            "Failed to generate shift grid.",
            exc_info=True,
        )

        raise click.ClickException(f"Failed to generate shift grid: {exc}") from exc

    click.secho(
        f"Successfully generated shift grid: {out_fn}",
        fg="green",
        bold=True,
    )

    if preview:
        try:
            api.plot_grid(result, region)
        except Exception as exc:
            click.secho(
                f"Grid was generated, but preview failed: {exc}",
                fg="yellow",
                err=True,
            )
