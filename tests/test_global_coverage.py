"""Global tidal model subsets must preserve missing coverage without warnings."""

import warnings
from unittest.mock import patch

import numpy as np
import pytest
from fetchez.spatial import Region

from transformez.reference.fetcher import GridFetcher


@pytest.mark.parametrize("datum, sign", [("lat", -1), ("hat", 1)])
@pytest.mark.parametrize(
    "values", [[np.nan] * 4, [2, np.nan, 0, 1], [-2, np.nan, 0, -1]]
)
def test_global_chain_coverage(tmp_path, datum, sign, values):
    fetcher = GridFetcher(
        region=Region(-124, -122, 36, 38),
        nx=2,
        ny=2,
        cache_dir=tmp_path,
        htdp_tool=object(),
        verbose=False,
    )
    lat = np.array(values, dtype=np.float32).reshape(2, 2)
    original = lat.copy()
    mss = np.full((2, 2), 10.0, dtype=np.float32)
    expected = mss + sign * np.abs(original)

    # Record rather than raise warnings: the fetcher catches Exception,
    # which could swallow RuntimeWarning promoted to an exception.
    with patch.object(fetcher, "_get_grid", side_effect=[mss, lat]) as get_grid:
        with warnings.catch_warnings(record=True) as caught:
            warnings.simplefilter("always", RuntimeWarning)
            result, description = fetcher.fetch_global_chain(datum)
    assert not [w for w in caught if issubclass(w.category, RuntimeWarning)]
    assert get_grid.call_count == 2
    assert f"Global({datum.upper()})" in description
    np.testing.assert_array_equal(result, expected)
