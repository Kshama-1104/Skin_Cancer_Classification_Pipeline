"""Hardened in-memory image validation and decoding service."""

from __future__ import annotations

from dataclasses import dataclass
import io
from pathlib import Path
import threading
from typing import Optional
import warnings

from PIL import Image

from api.app.core.config import Settings
from api.app.core.exceptions import (
    EmptyUploadError,
    ImageDimensionsExceededError,
    InvalidImageError,
    UnsupportedImageFormatError,
    UploadTooLargeError,
)


ALLOWED_EXTENSIONS = {".png", ".jpg", ".jpeg", ".webp"}
ALLOWED_PIL_FORMATS = {"PNG", "JPEG", "WEBP"}
# Pillow stores MAX_IMAGE_PIXELS and Python stores warnings.filters process-globally;
# serialize updates across concurrent threads to prevent race conditions.
_PIL_DECODE_LOCK = threading.Lock()


@dataclass(frozen=True)
class ValidatedImage:
    """In-memory validated RGB image ready for deterministic preprocessing."""

    image: Image.Image
    width: int
    height: int
    detected_format: str


def _matches_allowed_magic_bytes(raw_bytes: bytes) -> bool:
    """Verify leading file signature for PNG, JPEG, or WEBP."""
    if raw_bytes.startswith(b"\x89PNG\r\n\x1a\n"):
        return True
    if raw_bytes.startswith(b"\xff\xd8\xff"):
        return True
    if len(raw_bytes) >= 12 and raw_bytes[:4] == b"RIFF" and raw_bytes[8:12] == b"WEBP":
        return True
    return False


class ImageValidationService:
    """Validates uploaded image bytes strictly in memory without trusting client headers."""

    def __init__(self, settings: Settings) -> None:
        self.settings = settings

    def validate_and_decode(
        self,
        *,
        filename: Optional[str],
        raw_bytes: bytes,
    ) -> ValidatedImage:
        """Validate payload size, format signatures, dimensions, and decode cleanly."""
        if not raw_bytes:
            raise EmptyUploadError("Uploaded file is empty.")

        if len(raw_bytes) > self.settings.max_upload_bytes:
            raise UploadTooLargeError(
                f"Uploaded file exceeds maximum allowed size of {self.settings.max_upload_bytes} bytes."
            )

        if filename:
            suffix = Path(filename).suffix.lower()
            if suffix and suffix not in ALLOWED_EXTENSIONS:
                raise UnsupportedImageFormatError(
                    "Unsupported file extension. Allowed formats: PNG, JPG, JPEG, WEBP."
                )

        with _PIL_DECODE_LOCK:
            previous_limit = Image.MAX_IMAGE_PIXELS
            Image.MAX_IMAGE_PIXELS = self.settings.max_image_pixels
            try:
                with warnings.catch_warnings():
                    warnings.simplefilter("error", Image.DecompressionBombWarning)
                    if not _matches_allowed_magic_bytes(raw_bytes):
                        # Distinguish another known image signature vs arbitrary corrupt/non-image bytes
                        try:
                            with Image.open(io.BytesIO(raw_bytes)) as probe:
                                fmt = (probe.format or "").upper()
                            if fmt and fmt not in ALLOWED_PIL_FORMATS:
                                raise UnsupportedImageFormatError(
                                    f"Unsupported image format '{fmt}'. Allowed formats: PNG, JPEG, WEBP."
                                )
                        except UnsupportedImageFormatError:
                            raise
                        except (Image.DecompressionBombError, Image.DecompressionBombWarning):
                            raise
                        except Exception:
                            pass
                        raise InvalidImageError("File content is not a valid PNG, JPEG, or WEBP image.")

                    with Image.open(io.BytesIO(raw_bytes)) as probe:
                        detected_format = str(probe.format or "").upper()
                        if detected_format not in ALLOWED_PIL_FORMATS:
                            raise UnsupportedImageFormatError(
                                f"Unsupported image format '{detected_format}'. Allowed formats: PNG, JPEG, WEBP."
                            )
                        probe.verify()

                    with Image.open(io.BytesIO(raw_bytes)) as loaded:
                        loaded.load()
                        width, height = loaded.size
                        if width <= 0 or height <= 0:
                            raise InvalidImageError("Decoded image has invalid dimensions.")
                        if width * height > self.settings.max_image_pixels:
                            raise ImageDimensionsExceededError(
                                f"Image pixel count ({width * height}) exceeds maximum allowed ({self.settings.max_image_pixels})."
                            )
                        if (
                            width > self.settings.max_image_dimension
                            or height > self.settings.max_image_dimension
                        ):
                            raise ImageDimensionsExceededError(
                                f"Image dimensions ({width}x{height}) exceed maximum allowed ({self.settings.max_image_dimension})."
                            )
                        if (
                            width < self.settings.min_image_dimension
                            or height < self.settings.min_image_dimension
                        ):
                            raise InvalidImageError(
                                f"Image dimensions ({width}x{height}) are smaller than minimum ({self.settings.min_image_dimension}x{self.settings.min_image_dimension})."
                            )
                        rgb_image = loaded.convert("RGB")
            except (
                EmptyUploadError,
                InvalidImageError,
                UnsupportedImageFormatError,
                UploadTooLargeError,
                ImageDimensionsExceededError,
            ):
                raise
            except (Image.DecompressionBombError, Image.DecompressionBombWarning) as exc:
                raise ImageDimensionsExceededError(
                    "Image exceeds maximum safe decoded pixel count."
                ) from exc
            except Exception as exc:
                raise InvalidImageError("Unable to decode corrupt or malformed image.") from exc
            finally:
                Image.MAX_IMAGE_PIXELS = previous_limit

        return ValidatedImage(
            image=rgb_image,
            width=width,
            height=height,
            detected_format=detected_format,
        )
