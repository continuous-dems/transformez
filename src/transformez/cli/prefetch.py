#!/usr/bin/env python
# -*- coding: utf-8 -*-

"""
transformez.cli.prefetch
~~~~~~~~~~~~~~~~~~~~~~~~

:copyright: (c) 2010-2026 Regents of the University of Colorado
:license: MIT, see LICENSE for more details.
"""

import sys
import click
from pathlib import Path

from fetchez.cli.utils import FetchezMainCommand

from transformez import api


# --- PREFETCH  ---
@click.command("prefetch", cls=FetchezMainCommand)
@click.option("-R", "--region", required=True, help="Bounding box or location string.")
@click.option(
    "-I",
    "--input-datum",
    help="Source reference for a targeted prefetch.",
)
@click.option(
    "-O",
    "--output-datum",
    help="Target reference for a targeted prefetch.",
)
@click.option(
    "--all",
    "fetch_all",
    is_flag=True,
    help=("Acquire all supported transformation resources available for the region."),
)
@click.option("--cache-dir", help="The cache directory to hold the fetched references.")
def prefetch(
    region: str,
    input_datum: str | None,
    output_datum: str | None,
    fetch_all: bool,
    cache_dir: str | Path,
) -> None:
    """Download transformation data for offline use.

    Examples:\n
      Prefetch a specific conversion : transformez prefetch -R loc:"Newport, OR" -I mllw -O 5703
      Prefetch EVERYTHING for a region: transformez prefetch -R loc:"Miami, FL" --all
      Prefetch the entire planet      : transformez prefetch -R -180/180/-90/90 --all
    """

    click.secho(
        f"Populating offline cache for region: {region}...", fg="cyan", bold=True
    )

    result = api.prefetch_region(
        region=region,
        datum_in=input_datum,
        datum_out=output_datum,
        fetch_all=fetch_all,
        verbose=True,
        cache_dir=cache_dir,
    )

    if result:
        click.secho(
            f"Offline cache populated for {region}.",
            fg="green",
            bold=True,
        )
    else:
        click.secho("Prefetch encountered errors. Check logs for details.", fg="red")
        sys.exit(1)
