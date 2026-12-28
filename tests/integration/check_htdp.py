"""Live HTDP installation and execution smoke test."""

import sys

import numpy as np
from fetchez.spatial import Region

from transformez.engines.htdp import HTDP


version = sys.argv[1]
engine = HTDP(version=version)

if not engine.has_htdp:
    raise RuntimeError("HTDP installation not found.")

print(f"HTDP executable: {engine.htdp_bin}")
print(f"Requested version: {version}")

region = Region(-124.0, -123.0, 45.0, 46.0)
region.srs = 4326

shift = engine.run_grid(
    region=region,
    nx=3,
    ny=3,
    frame_id_in=1,
    frame_id_out=10,
    epoch_in="2010.0",
    epoch_out="2010.0",
)

assert shift.shape == (3, 3)
assert np.isfinite(shift).all()
assert np.any(np.abs(shift) > 1e-6)

print("HTDP transformation successful.")
print(shift)
