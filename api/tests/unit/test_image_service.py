"""Unit tests for strict in-memory image security and validation."""

from __future__ import annotations

import pytest

from api.app.core.exceptions import (
    EmptyUploadError,
    ImageDimensionsExceededError,
    InvalidImageError,
    UnsupportedImageFormatError,
    UploadTooLargeError,
)
from api.app.services.image_service import ImageValidationService
from api.tests.conftest import build_unit_settings, make_image_bytes


@pytest.mark.parametrize("fmt,filename", [("PNG", "lesion.png"), ("JPEG", "lesion.jpg"), ("WEBP", "lesion.webp")])
def test_valid_image_formats_decode_to_rgb(fmt: str, filename: str) -> None:
    service = ImageValidationService(build_unit_settings())
    payload = make_image_bytes(image_format=fmt, size=(48, 48))
    validated = service.validate_and_decode(filename=filename, raw_bytes=payload)
    assert validated.width == 48
    assert validated.height == 48
    assert validated.image.mode == "RGB"
    assert validated.detected_format == fmt


def test_empty_upload_rejected() -> None:
    service = ImageValidationService(build_unit_settings())
    with pytest.raises(EmptyUploadError):
        service.validate_and_decode(filename="empty.png", raw_bytes=b"")


def test_corrupt_image_rejected() -> None:
    service = ImageValidationService(build_unit_settings())
    with pytest.raises(InvalidImageError):
        service.validate_and_decode(filename="corrupt.png", raw_bytes=b"not-an-image-at-all")

    # Valid PNG header followed by garbage bytes
    with pytest.raises(InvalidImageError):
        service.validate_and_decode(
            filename="truncated.png",
            raw_bytes=b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDRcorrupt",
        )


def test_unsupported_extension_and_disguised_format_rejected() -> None:
    service = ImageValidationService(build_unit_settings())

    with pytest.raises(UnsupportedImageFormatError):
        service.validate_and_decode(filename="notes.txt", raw_bytes=make_image_bytes("PNG"))

    # Disguised BMP bytes uploaded with a .png filename must be rejected
    bmp_bytes = make_image_bytes("BMP", size=(32, 32))
    with pytest.raises(UnsupportedImageFormatError):
        service.validate_and_decode(filename="disguised.png", raw_bytes=bmp_bytes)


def test_oversized_upload_rejected() -> None:
    service = ImageValidationService(build_unit_settings(max_upload_bytes=128))
    payload = make_image_bytes("PNG", size=(128, 128))
    assert len(payload) > 128
    with pytest.raises(UploadTooLargeError):
        service.validate_and_decode(filename="large.png", raw_bytes=payload)


def test_excessive_image_dimensions_and_pixel_count_rejected() -> None:
    service = ImageValidationService(
        build_unit_settings(max_image_pixels=10_000, max_image_dimension=200)
    )
    # 150x150 = 22,500 pixels > 10,000
    too_many_pixels = make_image_bytes("PNG", size=(150, 150))
    with pytest.raises(ImageDimensionsExceededError):
        service.validate_and_decode(filename="many_pixels.png", raw_bytes=too_many_pixels)

    # 250x10 exceeds max_image_dimension=200
    too_wide = make_image_bytes("PNG", size=(250, 10))
    with pytest.raises(ImageDimensionsExceededError):
        service.validate_and_decode(filename="wide.png", raw_bytes=too_wide)
