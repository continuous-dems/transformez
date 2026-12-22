"""Opt-in live regression for the reported Globato failure."""

import os

import numpy as np
import pytest
from transformez.grid.shift import build_shift_grid


@pytest.mark.health
@pytest.mark.skipif(
    os.environ.get("TRANSFORMEZ_LIVE_TESTS") != "1",
    reason="Set TRANSFORMEZ_LIVE_TESTS=1 to enable network validation",
)
@pytest.mark.parametrize(
    "source,target,proxy_source,proxy_target",
    [
        ("msl", "3855", "global:mss", "3855"),
        ("vdatum:msl", "3855", "global:mss", "3855"),
        ("3855", "vdatum:msl", "3855", "global:mss"),
    ],
)
def test_fiji_matches_explicit_proxy(
    tmp_path, source, target, proxy_source, proxy_target
):
    options = dict(
        region="178.25/178.65/-18.30/-17.95", increment="3s", cache_dir=tmp_path
    )
    automatic = build_shift_grid(datum_in=source, datum_out=target, **options)
    explicit = build_shift_grid(
        datum_in=proxy_source, datum_out=proxy_target, **options
    )
    assert automatic is not None and explicit is not None
    valid = np.isfinite(explicit.array)
    assert valid.any()
    assert np.any(np.abs(explicit.array[valid]) > 1e-6)
    np.testing.assert_array_equal(np.isfinite(automatic.array), valid)
    np.testing.assert_allclose(
        automatic.array, explicit.array, rtol=0, atol=1e-6, equal_nan=True
    )
