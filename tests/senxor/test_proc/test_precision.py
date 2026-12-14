import numpy as np
import pytest

from senxor.proc import normalize, process_senxor_data, resample_lut


def test_celsius_conversion_preserves_legacy_rounding_for_every_sensor_word():
    words = np.arange(65536, dtype=np.uint16)
    expected = np.round(words / 10 - 273.15, 1).astype(np.float32)
    padded = np.pad(words, (0, (-len(words)) % 2500))
    frames = [
        process_senxor_data(chunk.tobytes()).ravel()
        for chunk in padded.reshape(-1, 2500)
    ]
    actual = np.concatenate(frames)[:len(words)]
    assert actual.dtype == np.float32
    np.testing.assert_array_equal(actual, expected)


def test_normalization_defaults_to_float32_and_retains_explicit_float64():
    image = np.array([0, 0.1, 1], dtype=np.float64)
    assert normalize(image).dtype == np.float32
    assert normalize(image, dtype=None).dtype == np.float64
    result = normalize(image, dtype=np.float64)
    assert result.dtype == np.float64
    np.testing.assert_array_equal(result, image)
    input32 = np.array([0.1, 0.35, 0.8], dtype=np.float32)
    legacy = np.clip(
        (input32.astype(np.float64) - input32.min()) * (1.0 / (input32.max() - input32.min())),
        0.0, 1.0,
    )
    np.testing.assert_array_equal(normalize(input32, dtype=np.float64), legacy)


@pytest.mark.parametrize("dtype", [np.uint8, np.uint16, np.int16, np.int32])
def test_normalization_integer_endpoints_do_not_wrap(dtype):
    result = normalize(np.array([0, 1], dtype=np.uint16), dtype=dtype)
    limits = np.iinfo(dtype)
    np.testing.assert_array_equal(result, np.array([limits.min, limits.max], dtype=dtype))


def test_lut_resampling_matches_legacy_interpolation_without_interp(monkeypatch):
    lut = np.array([[0, 255, 40], [255, 0, 200], [50, 90, 130]], dtype=np.uint8)
    expected = np.column_stack([
        np.interp(np.linspace(0, 1, 257), np.linspace(0, 1, len(lut)), lut[:, channel])
        for channel in range(3)
    ]).astype(np.uint8)
    monkeypatch.setattr(np, "interp", lambda *_args, **_kwargs: pytest.fail("FP64 interpolation was used"))
    np.testing.assert_array_equal(resample_lut(lut, 257), expected)
    np.testing.assert_array_equal(resample_lut(lut, 1), lut[:1])
