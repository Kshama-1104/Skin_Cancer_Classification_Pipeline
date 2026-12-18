"""Hardened archive extraction, path traversal guards, and image dataset validation."""

from __future__ import annotations

from dataclasses import dataclass
import hashlib
import io
from pathlib import Path, PurePosixPath
import shutil
import stat
from typing import Callable, Dict, List, Optional, Tuple
import zipfile

from api.app.core.config import Settings
from api.app.core.exceptions import (
    EmptyUploadError,
    UploadTooLargeError,
    ValidationApiError,
)
from api.app.services.image_service import ALLOWED_EXTENSIONS, ImageValidationService


CHUNK_SIZE = 65_536
MIN_ZIP_BOMB_RATIO = 100.0


@dataclass(frozen=True)
class StagedImageFile:
    """Validated image written cleanly inside a job-private workspace."""

    disk_path: Path
    relative_path: str
    width: int
    height: int
    detected_format: str
    sha256: str = ""


@dataclass(frozen=True)
class StagedLabeledDataset:
    """Validated class-folder dataset ready for checkpoint evaluation."""

    classes: List[str]
    samples: List[Tuple[Path, int]]
    class_counts: Dict[str, int]
    dataset_sha256: str


@dataclass(frozen=True)
class PreflightArchiveSummary:
    """In-memory validation summary without writing duplicate temp directories to disk."""

    relative_paths: List[str]
    file_count: int
    total_uncompressed_bytes: int
    dataset_classes: Optional[List[str]] = None
    dataset_class_counts: Optional[Dict[str, int]] = None
    dataset_sha256: Optional[str] = None


def sanitize_identifier(value: str, fallback: str = "dataset") -> str:
    """Strip unsafe path characters from a user-supplied dataset or preset identifier."""
    cleaned = "".join(ch if ch.isalnum() or ch in ("-", "_", ".") else "_" for ch in value.strip())
    return cleaned[:120] or fallback


def safe_resolve_storage_path(storage_root: Path, rel_path: str) -> Path:
    """Resolve a relative storage path strictly inside `storage_root`."""
    root_resolved = storage_root.resolve()
    rel = PurePosixPath(rel_path.replace("\\", "/"))
    if rel.is_absolute() or ".." in rel.parts or any(part.startswith(".") for part in rel.parts):
        raise ValidationApiError("Unsafe relative storage path rejected.")
    candidate = (root_resolved / Path(*rel.parts)).resolve()
    if not candidate.is_relative_to(root_resolved):
        raise ValidationApiError("Path traversal outside private storage root is forbidden.")
    return candidate


def _validate_zip_member_parts(filename: str) -> PurePosixPath:
    if not filename or "\x00" in filename or "\\" in filename or ":" in filename:
        raise ValidationApiError("Archive contains forbidden file path characters.")
    if filename.startswith("/"):
        raise ValidationApiError("Archive contains forbidden absolute file paths.")
    pure = PurePosixPath(filename)
    parts = [p for p in pure.parts if p not in ("", ".")]
    if not parts:
        raise ValidationApiError("Archive contains empty member path.")
    for part in parts:
        if part == ".." or part.startswith("."):
            raise ValidationApiError("Archive contains hidden or parent-directory traversal paths.")
    return PurePosixPath(*parts)


def _is_symlink_info(info: zipfile.ZipInfo) -> bool:
    unix_mode = (info.external_attr >> 16) & 0o170000
    return unix_mode == stat.S_IFLNK


def _iter_validated_zip_members(
    *,
    zf: zipfile.ZipFile,
    settings: Settings,
    max_files: int,
) -> List[Tuple[zipfile.ZipInfo, PurePosixPath]]:
    infos = zf.infolist()
    file_infos: List[Tuple[zipfile.ZipInfo, PurePosixPath]] = []
    for info in infos:
        if _is_symlink_info(info):
            raise ValidationApiError("Symbolic links inside uploaded archives are forbidden.")
        if info.flag_bits & 0x1:
            raise ValidationApiError("Encrypted ZIP archives are not supported.")
        if info.is_dir():
            _validate_zip_member_parts(info.filename.rstrip("/") or "dir")
            continue
        pure = _validate_zip_member_parts(info.filename)
        suffix = Path(pure.name).suffix.lower()
        if suffix not in ALLOWED_EXTENSIONS:
            raise ValidationApiError(
                f"Unsupported archive entry '{pure.name}'. Allowed image extensions: PNG, JPG, JPEG, WEBP."
            )
        file_infos.append((info, pure))

    if not file_infos:
        raise ValidationApiError("Uploaded archive contains no image files.")
    if len(file_infos) > max_files:
        raise ValidationApiError(
            f"Archive file count ({len(file_infos)}) exceeds maximum allowed ({max_files})."
        )

    declared_total = sum(max(0, info.file_size) for info, _ in file_infos)
    if declared_total > settings.research_max_archive_uncompressed_bytes:
        raise UploadTooLargeError(
            "Declared uncompressed archive size exceeds allowed safety limit."
        )
    return file_infos


def _read_member_bytes_bounded(
    *,
    zf: zipfile.ZipFile,
    info: zipfile.ZipInfo,
    member_name: str,
    settings: Settings,
    cumulative_uncompressed: int,
) -> Tuple[bytes, int]:
    if info.file_size > settings.max_upload_bytes:
        raise UploadTooLargeError(
            f"Archive member '{member_name}' exceeds max image size of {settings.max_upload_bytes} bytes."
        )
    if (
        info.compress_size > 0
        and (info.file_size / info.compress_size) > MIN_ZIP_BOMB_RATIO
        and info.file_size > 1_000_000
    ):
        raise UploadTooLargeError("Suspicious compression ratio detected in archive.")

    buf = io.BytesIO()
    member_bytes = 0
    with zf.open(info, "r") as src:
        while True:
            chunk = src.read(CHUNK_SIZE)
            if not chunk:
                break
            member_bytes += len(chunk)
            cumulative_uncompressed += len(chunk)
            if member_bytes > settings.max_upload_bytes:
                raise UploadTooLargeError(
                    f"Archive member '{member_name}' exceeded max image size during extraction."
                )
            if cumulative_uncompressed > settings.research_max_archive_uncompressed_bytes:
                raise UploadTooLargeError(
                    "Actual uncompressed archive content exceeded safety budget."
                )
            buf.write(chunk)
    return buf.getvalue(), cumulative_uncompressed


def _resolve_labeled_layout(
    entries: List[Tuple[str, str]],
    expected_num_classes: int,
    expected_labels: Optional[List[str]] = None,
) -> Tuple[List[str], Dict[str, List[Tuple[int, str]]], str]:
    """Validate `<class>/<img.png>` or `<root>/<class>/<img.png>` strictly without collapsing deep hierarchies."""
    split_parts = [PurePosixPath(rel).parts for rel, _ in entries]
    if any(len(parts) < 2 for parts in split_parts):
        raise ValidationApiError(
            "Evaluation archive must organize images inside `<class_name>/<image>` folders."
        )

    first_segments = {parts[0] for parts in split_parts}
    unwrap = len(first_segments) == 1 and all(len(parts) == 3 for parts in split_parts)
    if unwrap:
        expected_depth = 3
    else:
        expected_depth = 2

    if any(len(parts) != expected_depth for parts in split_parts):
        raise ValidationApiError(
            "Evaluation archive must place images directly under `<class_name>/<image>` "
            "(optionally wrapped in one top-level folder) without deeper nested subdirectories."
        )

    by_class: Dict[str, List[Tuple[int, str]]] = {}
    for idx, ((_, file_sha), parts) in enumerate(zip(entries, split_parts)):
        class_dir = parts[1] if unwrap else parts[0]
        rel_key = f"{class_dir}/{parts[-1]}"
        by_class.setdefault(class_dir, []).append((idx, f"{rel_key}:{file_sha}"))

    discovered_classes = sorted(by_class.keys())
    if len(discovered_classes) < 2:
        raise ValidationApiError(
            f"Evaluation dataset requires at least 2 class folders, found {len(discovered_classes)}."
        )
    if len(discovered_classes) != expected_num_classes:
        raise ValidationApiError(
            f"Dataset class count ({len(discovered_classes)}: {discovered_classes}) does not match "
            f"model expected classes ({expected_num_classes})."
        )

    ordered_classes = discovered_classes
    if expected_labels and len(expected_labels) == expected_num_classes:
        lower_to_discovered = {name.lower(): name for name in discovered_classes}
        if all(lbl.lower() in lower_to_discovered for lbl in expected_labels):
            ordered_classes = [lower_to_discovered[lbl.lower()] for lbl in expected_labels]

    canonical_hasher = hashlib.sha256()
    for cls_name in sorted(discovered_classes):
        for _, signature in sorted(by_class[cls_name], key=lambda item: item[1]):
            canonical_hasher.update(signature.encode("utf-8"))
            canonical_hasher.update(b"\n")

    return ordered_classes, by_class, canonical_hasher.hexdigest()


def preflight_validate_image_zip(
    *,
    raw_zip_bytes: bytes,
    image_service: ImageValidationService,
    settings: Settings,
    max_files: int,
    expected_num_classes: Optional[int] = None,
    expected_labels: Optional[List[str]] = None,
) -> PreflightArchiveSummary:
    """Validate an uploaded ZIP archive strictly in memory without creating temporary files on disk."""
    if not raw_zip_bytes:
        raise EmptyUploadError("Uploaded archive is empty.")
    if len(raw_zip_bytes) > settings.research_max_archive_bytes:
        raise UploadTooLargeError(
            f"Uploaded archive exceeds maximum compressed limit of {settings.research_max_archive_bytes} bytes."
        )

    try:
        zf_ctx = zipfile.ZipFile(io.BytesIO(raw_zip_bytes), mode="r")
    except zipfile.BadZipFile as exc:
        raise ValidationApiError("Uploaded file is not a valid ZIP archive.") from exc

    rel_paths: List[str] = []
    entries_with_sha: List[Tuple[str, str]] = []
    cumulative_uncompressed = 0

    with zf_ctx as zf:
        file_infos = _iter_validated_zip_members(zf=zf, settings=settings, max_files=max_files)
        for info, pure in file_infos:
            raw_img, cumulative_uncompressed = _read_member_bytes_bounded(
                zf=zf,
                info=info,
                member_name=pure.name,
                settings=settings,
                cumulative_uncompressed=cumulative_uncompressed,
            )
            image_service.validate_and_decode(filename=pure.name, raw_bytes=raw_img)
            rel_posix = pure.as_posix()
            rel_paths.append(rel_posix)
            entries_with_sha.append((rel_posix, compute_bytes_sha256(raw_img)))

    dataset_classes: Optional[List[str]] = None
    dataset_counts: Optional[Dict[str, int]] = None
    dataset_sha: Optional[str] = None
    if expected_num_classes is not None:
        ordered_classes, by_class, dataset_sha = _resolve_labeled_layout(
            entries_with_sha,
            expected_num_classes=expected_num_classes,
            expected_labels=expected_labels,
        )
        dataset_classes = ordered_classes
        dataset_counts = {c: len(by_class[c]) for c in ordered_classes}

    return PreflightArchiveSummary(
        relative_paths=rel_paths,
        file_count=len(rel_paths),
        total_uncompressed_bytes=cumulative_uncompressed,
        dataset_classes=dataset_classes,
        dataset_class_counts=dataset_counts,
        dataset_sha256=dataset_sha,
    )


def extract_and_validate_image_zip(
    *,
    raw_zip_bytes: bytes,
    dest_dir: Path,
    image_service: ImageValidationService,
    settings: Settings,
    max_files: int,
    preserve_subdirs: bool = True,
    cancel_check: Optional[Callable[[], bool]] = None,
) -> List[StagedImageFile]:
    """Safely extract and image-validate a ZIP archive without ZipSlip, symlinks, or ZIP bombs."""
    if not raw_zip_bytes:
        raise EmptyUploadError("Uploaded archive is empty.")
    if len(raw_zip_bytes) > settings.research_max_archive_bytes:
        raise UploadTooLargeError(
            f"Uploaded archive exceeds maximum compressed limit of {settings.research_max_archive_bytes} bytes."
        )

    dest_root = dest_dir.resolve()
    dest_root.mkdir(parents=True, exist_ok=True)

    staged: List[StagedImageFile] = []
    cumulative_uncompressed = 0

    try:
        zf_ctx = zipfile.ZipFile(io.BytesIO(raw_zip_bytes), mode="r")
    except zipfile.BadZipFile as exc:
        raise ValidationApiError("Uploaded file is not a valid ZIP archive.") from exc

    with zf_ctx as zf:
        file_infos = _iter_validated_zip_members(zf=zf, settings=settings, max_files=max_files)
        for info, pure in file_infos:
            if cancel_check is not None and cancel_check():
                raise InterruptedError("Archive extraction cancelled.")

            rel_out = pure if preserve_subdirs else PurePosixPath(pure.name)
            target_path = (dest_root / Path(*rel_out.parts)).resolve()
            if not target_path.is_relative_to(dest_root):
                raise ValidationApiError("Archive member resolves outside target workspace.")

            raw_img, cumulative_uncompressed = _read_member_bytes_bounded(
                zf=zf,
                info=info,
                member_name=pure.name,
                settings=settings,
                cumulative_uncompressed=cumulative_uncompressed,
            )
            validated = image_service.validate_and_decode(filename=pure.name, raw_bytes=raw_img)
            target_path.parent.mkdir(parents=True, exist_ok=True)
            target_path.write_bytes(raw_img)

            staged.append(
                StagedImageFile(
                    disk_path=target_path,
                    relative_path=rel_out.as_posix(),
                    width=validated.width,
                    height=validated.height,
                    detected_format=validated.detected_format,
                    sha256=compute_bytes_sha256(raw_img),
                )
            )

    return staged


def organize_labeled_evaluation_dataset(
    staged_files: List[StagedImageFile],
    expected_num_classes: int,
    expected_labels: Optional[List[str]] = None,
) -> StagedLabeledDataset:
    """Validate `<class_name>/<image>` (or single wrapper `<root>/<class_name>/<image>`) layout."""
    entries = [
        (f.relative_path, f.sha256 or compute_bytes_sha256(f.disk_path.read_bytes()))
        for f in staged_files
    ]
    ordered_classes, by_class, dataset_sha = _resolve_labeled_layout(
        entries,
        expected_num_classes=expected_num_classes,
        expected_labels=expected_labels,
    )

    samples: List[Tuple[Path, int]] = []
    class_counts: Dict[str, int] = {}
    for cls_idx, cls_name in enumerate(ordered_classes):
        item_paths = sorted((staged_files[idx].disk_path for idx, _ in by_class[cls_name]))
        class_counts[cls_name] = len(item_paths)
        for p in item_paths:
            samples.append((p, cls_idx))

    return StagedLabeledDataset(
        classes=ordered_classes,
        samples=samples,
        class_counts=class_counts,
        dataset_sha256=dataset_sha,
    )


def compute_bytes_sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def safe_remove_directory(path: Path) -> None:
    if path.exists() and path.is_dir():
        shutil.rmtree(path, ignore_errors=True)
