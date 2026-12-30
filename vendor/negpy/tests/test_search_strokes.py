"""A search stroke repairs what stands out under it, fully, and leaves clean film as it is."""

import numpy as np
import pytest

from negpy.services.rendering.image_processor import ImageProcessor
from test_manual_bake_incremental import _bake, _config

SPOT = ([[0.5, 0.5], [0.5, 0.5]], 40.0, 0.0, 0.0)  # a click, sent as a stroke from the point to itself
BAND = ([[0.3, 0.5], [0.7, 0.5]], 40.0, 0.0, 0.0)


def _film() -> np.ndarray:
    return np.clip(0.4 + 0.01 * np.random.default_rng(3).standard_normal((800, 1200, 3)), 0, 1).astype(np.float32)


@pytest.mark.parametrize("stroke", [SPOT, BAND], ids=["spot", "band"])
def test_clean_film_is_left_as_it_is(stroke):
    img = np.full((800, 1200, 3), 0.4, np.float32)
    out, _ = _bake(ImageProcessor(use_gpu=False), img, _config([stroke]))
    np.testing.assert_array_equal(out, img)


@pytest.mark.parametrize("stroke", [SPOT, BAND], ids=["spot", "band"])
def test_a_speck_is_repaired_and_the_film_around_it_kept(stroke):
    img = _film()
    yy, xx = np.mgrid[0:800, 0:1200]
    r2 = (yy - 400) ** 2 + (xx - 600) ** 2
    img[r2 < 16] = 0.01
    out, _ = _bake(ImageProcessor(use_gpu=False), img, _config([stroke]))
    assert abs(float(out[r2 < 16].mean()) - 0.4) < 0.03
    np.testing.assert_array_equal(out[r2 > 40**2], img[r2 > 40**2])
