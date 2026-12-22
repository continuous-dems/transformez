"""Global tidal model subsets must preserve missing coverage without warnings."""

import warnings
from unittest.mock import patch

import numpy as np
import pytest
from fetchez.spatial import Region

from transformez.reference.fetcher import GridFetcher
from transformez.reference.fetcher import MissingGridError


@pytest.fixture
def fetcher(tmp_path):
    return GridFetcher(
        region=Region(-124, -122, 36, 38),
        nx=2,
        ny=2,
        cache_dir=tmp_path,
        htdp_tool=object(),
        verbose=False,
    )


@pytest.mark.parametrize("datum, sign", [("lat", -1), ("hat", 1)])
@pytest.mark.parametrize(
    "values",
    [
        [2, np.nan, 0, 1],
        [-2, np.nan, 0, -1],
        [0, 0, 0, 0],
    ],
)
def test_global_chain_coverage(fetcher, datum, sign, values):
    """Partial coverage and valid zeros must be preserved."""

    lat = np.array(values, dtype=np.float32).reshape(2, 2)
    original = lat.copy()
    mss = np.full((2, 2), 10.0, dtype=np.float32)
    expected = mss + sign * np.abs(original)

    with patch.object(fetcher, "_get_grid", side_effect=[mss, lat]) as get_grid:
        with warnings.catch_warnings():
            warnings.simplefilter("error", RuntimeWarning)
            result, description = fetcher.fetch_global_chain(datum)

    assert get_grid.call_count == 2
    assert f"Global({datum.upper()})" in description

    np.testing.assert_array_equal(result, expected)


@pytest.mark.parametrize("datum", ["lat", "hat"])
def test_global_chain_no_coverage(fetcher, datum):
    """Entirely missing tidal coverage must fail explicitly."""

    lat = np.full((2, 2), np.nan, dtype=np.float32)
    mss = np.full((2, 2), 10.0, dtype=np.float32)

    with patch.object(fetcher, "_get_grid", side_effect=[mss, lat]) as get_grid:
        with warnings.catch_warnings():
            warnings.simplefilter("error", RuntimeWarning)

            with pytest.raises(
                MissingGridError,
                match="no valid LAT coverage",
            ):
                fetcher.fetch_global_chain(datum)

    assert get_grid.call_count == 2
