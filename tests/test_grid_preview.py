"""Valid zero shifts must remain visible in both public preview paths."""

from unittest.mock import patch

import numpy as np
import pytest
from fetchez.spatial import Region

from transformez import api
from transformez.grid import engine


@pytest.fixture
def pyplot():
    matplotlib = pytest.importorskip("matplotlib")
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    yield plt
    plt.close("all")


@pytest.mark.parametrize(
    "plot", [api.plot_grid, engine.plot_grid], ids=["api", "engine"]
)
@pytest.mark.parametrize(
    "values, expected_mask",
    [
        ([0, 0, 0, 0], [False] * 4),
        ([0, 1, np.nan, -9999], [False, False, True, True]),
        ([0, np.inf, -np.inf, np.nan], [False, True, True, True]),
        ([np.nan, -9999, np.inf, -np.inf], [True] * 4),
    ],
)
def test_preview_validity(pyplot, plot, values, expected_mask):
    array = np.array(values, dtype=np.float32).reshape(2, 2)
    original = array.copy()
    mask = np.array(expected_mask).reshape(2, 2)
    with patch.object(pyplot, "show") as show:
        with patch.object(pyplot, "imshow", wraps=pyplot.imshow) as imshow:
            plot(array, Region(-124, -122, 36, 38))
    if mask.all():
        show.assert_not_called()
        imshow.assert_not_called()
    else:
        show.assert_called_once()
        imshow.assert_called_once()
        plotted = imshow.call_args.args[0]
        np.testing.assert_array_equal(np.ma.getmaskarray(plotted), mask)
        np.testing.assert_array_equal(plotted.compressed(), original[~mask])
    np.testing.assert_array_equal(array, original)
