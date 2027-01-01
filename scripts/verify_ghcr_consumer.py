#!/usr/bin/env python3
"""Independent anonymous GHCR consumer verifier for Skin Cancer AI API images.

Independently checks:
1. Immutable sha256 digest format (fail-closed).
2. OCI index manifest, linux/amd64 platform manifest, and image config blob (SHA-256 verified).
3. OCI metadata labels (source, revision, version, license) and non-root runtime user.
4. SPDX-2.3 SBOM & SLSA Provenance v1 structure, subject-digest binding, commit, and builder.
5. Cosign keyless signature, expected certificate identity, OIDC issuer, and transparency-log proof.
6. GitHub Artifact Attestations for SLSA provenance and SPDX SBOM via `gh attestation verify`.

Explicit status taxonomy:
- Signature:  SIGNATURE_VALID | SIGNATURE_INVALID | SIGNATURE_MISSING | TOOL_UNAVAILABLE
- Provenance: PROVENANCE_VALID | PROVENANCE_INVALID | PROVENANCE_MISSING | TOOL_UNAVAILABLE
- SBOM:       SBOM_VALID | SBOM_INVALID | SBOM_MISSING | TOOL_UNAVAILABLE
- Overall:    PASS | FAIL | INCOMPLETE

Never reports overall PASS unless cryptographic verification actually ran and succeeded.
Uses Python standard library only (zero third-party dependencies).
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import shutil
import subprocess
import sys
import urllib.request
from typing import Any, Dict, List, Optional

DIGEST_RE = re.compile(r"^sha256:[0-9a-f]{64}$")
DEFAULT_IMAGE_REPO = "ghcr.io/kshama-1104/skin-cancer-classification-pipeline-api"
DEFAULT_GHCR_PATH = "kshama-1104/skin-cancer-classification-pipeline-api"
EXPECTED_REPO_URL = "https://github.com/Kshama-1104/Skin_Cancer_Classification_Pipeline"
TRUSTED_OIDC_ISSUER = "https://token.actions.githubusercontent.com"
TRUSTED_IDENTITY_REGEX = (
    r"^https://github\.com/Kshama-1104/Skin_Cancer_Classification_Pipeline/"
    r"\.github/workflows/publish-ghcr\.yml@refs/tags/api-v[0-9]+\.[0-9]+\.[0-9]+$"
)
SLSA_V1_TYPE = "https://slsa.dev/provenance/v1"
SPDX_TYPE = "https://spdx.dev/Document"

SIGNATURE_VALID = "SIGNATURE_VALID"
SIGNATURE_INVALID = "SIGNATURE_INVALID"
SIGNATURE_MISSING = "SIGNATURE_MISSING"
PROVENANCE_VALID = "PROVENANCE_VALID"
PROVENANCE_INVALID = "PROVENANCE_INVALID"
PROVENANCE_MISSING = "PROVENANCE_MISSING"
SBOM_VALID = "SBOM_VALID"
SBOM_INVALID = "SBOM_INVALID"
SBOM_MISSING = "SBOM_MISSING"
TOOL_UNAVAILABLE = "TOOL_UNAVAILABLE"


def validate_digest(digest: str) -> str:
    """Validate an immutable sha256 OCI digest string."""
    cleaned = digest.strip()
    if not DIGEST_RE.match(cleaned):
        raise ValueError(f"Invalid immutable sha256 digest: {digest!r}")
    return cleaned


def is_trusted_workflow_identity(identity: str) -> bool:
    """Return True strictly for api-vMAJOR.MINOR.PATCH tag runs of publish-ghcr.yml."""
    return bool(re.match(TRUSTED_IDENTITY_REGEX, identity))


def inspect_image_config(
    config_doc: Dict[str, Any],
    *,
    expected_commit: Optional[str] = None,
    expected_version: Optional[str] = None,
) -> Dict[str, Any]:
    """Validate OCI platform, runtime user (non-root), and metadata labels."""
    os_name = config_doc.get("os")
    arch = config_doc.get("architecture")
    cfg = config_doc.get("config") or {}
    user = str(cfg.get("User") or "").strip()
    labels = cfg.get("Labels") or {}

    revision = labels.get("org.opencontainers.image.revision")
    version = labels.get("org.opencontainers.image.version")
    source = labels.get("org.opencontainers.image.source")
    licenses = labels.get("org.opencontainers.image.licenses")

    non_root = bool(user) and user not in ("root", "0", "0:0")
    platform_ok = (os_name == "linux") and (arch == "amd64")
    revision_ok = (revision == expected_commit) if expected_commit else bool(revision)
    version_ok = (version == expected_version) if expected_version else bool(version)
    source_ok = source == EXPECTED_REPO_URL
    license_ok = bool(licenses)

    return {
        "os": os_name,
        "architecture": arch,
        "platform_ok": platform_ok,
        "user": user or None,
        "non_root": non_root,
        "labels": {
            "revision": revision,
            "version": version,
            "source": source,
            "licenses": licenses,
        },
        "revision_ok": revision_ok,
        "version_ok": version_ok,
        "source_ok": source_ok,
        "license_ok": license_ok,
        "ok": all((platform_ok, non_root, revision_ok, version_ok, source_ok, license_ok)),
    }


def inspect_sbom_statement(doc: Dict[str, Any], expected_digest: str) -> Dict[str, Any]:
    """Validate an in-toto SPDX SBOM JSON document and its subject digest binding."""
    expected_hex = validate_digest(expected_digest).split(":", 1)[1]
    subjects: List[str] = [
        str(s.get("digest", {}).get("sha256", ""))
        for s in (doc.get("subject") or [])
        if isinstance(s, dict)
    ]
    pred = doc.get("predicate") or {}
    spdx_version = str(pred.get("spdxVersion") or "")
    packages = pred.get("packages")
    package_count = len(packages) if isinstance(packages, list) else 0
    predicate_type = doc.get("predicateType")
    subject_matches = expected_hex in subjects
    valid_structure = (
        predicate_type == SPDX_TYPE
        and spdx_version.startswith("SPDX-")
        and package_count > 0
        and subject_matches
    )
    return {
        "predicate_type": predicate_type,
        "spdx_version": spdx_version or None,
        "package_count": package_count,
        "subject_matches_amd64": subject_matches,
        "valid_structure": valid_structure,
        "has_dsse_signature": ("signatures" in doc or "payload" in doc),
    }


def inspect_provenance_statement(
    doc: Dict[str, Any],
    expected_digest: str,
    expected_commit: Optional[str] = None,
) -> Dict[str, Any]:
    """Validate an in-toto SLSA Provenance v1 JSON document and subject digest binding."""
    expected_hex = validate_digest(expected_digest).split(":", 1)[1]
    subjects: List[str] = [
        str(s.get("digest", {}).get("sha256", ""))
        for s in (doc.get("subject") or [])
        if isinstance(s, dict)
    ]
    pred = doc.get("predicate") or {}
    builder_id = ((pred.get("runDetails") or {}).get("builder") or {}).get("id")
    blob_text = json.dumps(doc)
    commit_found = bool(expected_commit and expected_commit in blob_text) if expected_commit else None
    predicate_type = doc.get("predicateType")
    subject_matches = expected_hex in subjects
    valid_structure = (
        predicate_type == SLSA_V1_TYPE
        and bool(builder_id)
        and subject_matches
        and (commit_found is not False)
    )
    return {
        "predicate_type": predicate_type,
        "builder_id": builder_id,
        "subject_matches_amd64": subject_matches,
        "expected_commit_present": commit_found,
        "valid_structure": valid_structure,
        "has_dsse_signature": ("signatures" in doc or "payload" in doc),
    }


def parse_cosign_verify_output(
    returncode: int,
    stdout: str,
    stderr: str,
) -> Dict[str, Any]:
    """Classify `cosign verify` output strictly into VALID / INVALID / MISSING."""
    combined_err = (stderr or "").lower()
    if returncode != 0:
        if "no signatures found" in combined_err or "no matching signatures" in combined_err:
            return {"status": SIGNATURE_MISSING, "identity": None, "issuer": None, "tlog_verified": False}
        return {"status": SIGNATURE_INVALID, "identity": None, "issuer": None, "tlog_verified": False}

    try:
        entries = json.loads(stdout)
    except json.JSONDecodeError:
        return {"status": SIGNATURE_INVALID, "identity": None, "issuer": None, "tlog_verified": False}

    if not isinstance(entries, list) or not entries:
        return {"status": SIGNATURE_MISSING, "identity": None, "issuer": None, "tlog_verified": False}

    opt = entries[0].get("optional") or {}
    identity = str(opt.get("Subject") or "")
    issuer = str(opt.get("Issuer") or "")
    tlog_v2 = bool(opt.get("Bundle") or opt.get("tlogEntries") or opt.get("SignedEntryTimestamp"))
    tlog_v3 = "existence of the claims in the transparency log was verified" in combined_err
    cert_v3 = "code-signing certificate was verified using trusted certificate authority certificates" in combined_err

    if identity or issuer or tlog_v2:
        identity_ok = is_trusted_workflow_identity(identity)
        issuer_ok = issuer == TRUSTED_OIDC_ISSUER
        tlog_present = tlog_v2 or tlog_v3
        status = SIGNATURE_VALID if (identity_ok and issuer_ok and tlog_present) else SIGNATURE_INVALID
    else:
        # Cosign v3.x leaves `optional` empty on stdout and enforces identity/issuer flags
        # cryptographically, reporting tlog + CA cert checks on stderr.
        critical = entries[0].get("critical") or {}
        manifest_digest = str((critical.get("image") or {}).get("docker-manifest-digest") or "")
        has_digest = bool(DIGEST_RE.match(manifest_digest))
        identity_ok = has_digest and cert_v3
        issuer_ok = has_digest and cert_v3
        tlog_present = tlog_v3
        status = SIGNATURE_VALID if (has_digest and tlog_v3 and cert_v3) else SIGNATURE_INVALID

    return {
        "status": status,
        "identity": identity or None,
        "issuer": issuer or None,
        "identity_ok": identity_ok,
        "issuer_ok": issuer_ok,
        "tlog_verified": tlog_present,
    }


def classify_gh_attestation_status(
    *,
    tool_available: bool,
    returncode: int,
    stderr: str,
    valid_status: str,
    invalid_status: str,
    missing_status: str,
) -> str:
    """Classify `gh attestation verify` result strictly."""
    if not tool_available:
        return TOOL_UNAVAILABLE
    if returncode == 0:
        return valid_status
    err = (stderr or "").lower()
    if (
        "no attestations found" in err
        or "no matching attestations" in err
        or "http 404" in err
        or "not found" in err
    ):
        return missing_status
    return invalid_status


def compute_overall_status(
    *,
    config_ok: bool,
    signature_status: str,
    provenance_status: str,
    sbom_status: str,
) -> str:
    """Return PASS only when config and all cryptographic checks actually passed."""
    if not config_ok:
        return "FAIL"
    invalid_or_missing = {
        SIGNATURE_INVALID,
        SIGNATURE_MISSING,
        PROVENANCE_INVALID,
        PROVENANCE_MISSING,
        SBOM_INVALID,
        SBOM_MISSING,
    }
    statuses = {signature_status, provenance_status, sbom_status}
    if statuses & invalid_or_missing:
        return "FAIL"
    if TOOL_UNAVAILABLE in statuses:
        return "INCOMPLETE"
    if (
        signature_status == SIGNATURE_VALID
        and provenance_status == PROVENANCE_VALID
        and sbom_status == SBOM_VALID
    ):
        return "PASS"
    return "FAIL"


def _fetch_json(url: str, headers: Optional[Dict[str, str]] = None, timeout: int = 30) -> Dict[str, Any]:
    req = urllib.request.Request(url, headers=headers or {})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8"))


def _fetch_blob(url: str, token: str, expected_digest: str, timeout: int = 45) -> Dict[str, Any]:
    req = urllib.request.Request(url, headers={"Authorization": f"Bearer {token}"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        raw = resp.read()
    actual = "sha256:" + hashlib.sha256(raw).hexdigest()
    if actual != expected_digest:
        raise ValueError(f"Blob digest mismatch: actual={actual} expected={expected_digest}")
    return json.loads(raw.decode("utf-8"))


def _run_cosign_verify(digest_ref: str) -> Dict[str, Any]:
    if not shutil.which("cosign"):
        return {"status": TOOL_UNAVAILABLE, "identity": None, "issuer": None, "tlog_verified": False}
    proc = subprocess.run(
        [
            "cosign",
            "verify",
            digest_ref,
            "--certificate-identity-regexp",
            TRUSTED_IDENTITY_REGEX,
            "--certificate-oidc-issuer",
            TRUSTED_OIDC_ISSUER,
        ],
        capture_output=True,
        text=True,
    )
    return parse_cosign_verify_output(proc.returncode, proc.stdout, proc.stderr)


def _run_gh_attestation_verify(
    digest_ref: str,
    predicate_type: str,
    *,
    valid_status: str,
    invalid_status: str,
    missing_status: str,
) -> str:
    if not shutil.which("gh"):
        return TOOL_UNAVAILABLE
    proc = subprocess.run(
        [
            "gh",
            "attestation",
            "verify",
            f"oci://{digest_ref}",
            "--repo",
            "Kshama-1104/Skin_Cancer_Classification_Pipeline",
            "--predicate-type",
            predicate_type,
        ],
        capture_output=True,
        text=True,
    )
    return classify_gh_attestation_status(
        tool_available=True,
        returncode=proc.returncode,
        stderr=proc.stderr,
        valid_status=valid_status,
        invalid_status=invalid_status,
        missing_status=missing_status,
    )


def verify_remote(
    *,
    index_digest: str,
    ghcr_path: str = DEFAULT_GHCR_PATH,
    image_repo: str = DEFAULT_IMAGE_REPO,
    expected_commit: Optional[str] = None,
    expected_version: Optional[str] = None,
) -> Dict[str, Any]:
    """Run anonymous GHCR Registry v2 + cryptographic Cosign/gh attestation verification."""
    digest = validate_digest(index_digest)
    tok_url = f"https://ghcr.io/token?service=ghcr.io&scope=repository:{ghcr_path}:pull"
    token = _fetch_json(tok_url)["token"]
    headers = {
        "Authorization": f"Bearer {token}",
        "Accept": "application/vnd.oci.image.index.v1+json",
    }
    index_doc = _fetch_json(f"https://ghcr.io/v2/{ghcr_path}/manifests/{digest}", headers=headers)
    manifests = index_doc.get("manifests") or []
    amd64 = next(
        (
            m
            for m in manifests
            if (m.get("platform") or {}).get("os") == "linux"
            and (m.get("platform") or {}).get("architecture") == "amd64"
        ),
        None,
    )
    if amd64 is None:
        raise RuntimeError("No linux/amd64 manifest found in OCI index.")
    amd64_digest = validate_digest(amd64["digest"])

    manifest_headers = {
        "Authorization": f"Bearer {token}",
        "Accept": "application/vnd.oci.image.manifest.v1+json",
    }
    amd64_manifest = _fetch_json(
        f"https://ghcr.io/v2/{ghcr_path}/manifests/{amd64_digest}",
        headers=manifest_headers,
    )
    config_digest = validate_digest(amd64_manifest["config"]["digest"])
    config_doc = _fetch_blob(f"https://ghcr.io/v2/{ghcr_path}/blobs/{config_digest}", token, config_digest)
    config_result = inspect_image_config(
        config_doc,
        expected_commit=expected_commit,
        expected_version=expected_version,
    )

    att = next(
        (m for m in manifests if (m.get("annotations") or {}).get("vnd.docker.reference.type") == "attestation-manifest"),
        None,
    )
    sbom_result: Optional[Dict[str, Any]] = None
    prov_result: Optional[Dict[str, Any]] = None
    if att is not None:
        att_doc = _fetch_json(
            f"https://ghcr.io/v2/{ghcr_path}/manifests/{validate_digest(att['digest'])}",
            headers=manifest_headers,
        )
        for layer in att_doc.get("layers") or []:
            ptype = (layer.get("annotations") or {}).get("in-toto.io/predicate-type")
            ldigest = validate_digest(layer["digest"])
            blob_url = f"https://ghcr.io/v2/{ghcr_path}/blobs/{ldigest}"
            if ptype == SPDX_TYPE:
                sbom_result = inspect_sbom_statement(_fetch_blob(blob_url, token, ldigest), amd64_digest)
            elif ptype == SLSA_V1_TYPE:
                prov_result = inspect_provenance_statement(
                    _fetch_blob(blob_url, token, ldigest), amd64_digest, expected_commit
                )

    digest_ref = f"{image_repo}@{digest}"
    cosign_result = _run_cosign_verify(digest_ref)
    gh_prov_status = _run_gh_attestation_verify(
        digest_ref,
        SLSA_V1_TYPE,
        valid_status=PROVENANCE_VALID,
        invalid_status=PROVENANCE_INVALID,
        missing_status=PROVENANCE_MISSING,
    )
    gh_sbom_status = _run_gh_attestation_verify(
        digest_ref,
        SPDX_TYPE,
        valid_status=SBOM_VALID,
        invalid_status=SBOM_INVALID,
        missing_status=SBOM_MISSING,
    )

    # Fail closed if an embedded Buildx attestation statement is present but structurally invalid.
    if prov_result is not None and not prov_result["valid_structure"] and gh_prov_status != PROVENANCE_VALID:
        gh_prov_status = PROVENANCE_INVALID
    if sbom_result is not None and not sbom_result["valid_structure"] and gh_sbom_status != SBOM_VALID:
        gh_sbom_status = SBOM_INVALID

    overall_status = compute_overall_status(
        config_ok=config_result["ok"],
        signature_status=cosign_result["status"],
        provenance_status=gh_prov_status,
        sbom_status=gh_sbom_status,
    )

    return {
        "image_ref": digest_ref,
        "index_digest": digest,
        "amd64_digest": amd64_digest,
        "config": config_result,
        "sbom": sbom_result,
        "provenance": prov_result,
        "signature_status": cosign_result["status"],
        "cosign": cosign_result,
        "provenance_status": gh_prov_status,
        "sbom_status": gh_sbom_status,
        "overall_status": overall_status,
    }


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="Verify published GHCR API image anonymously.")
    parser.add_argument("--digest", required=True, help="Immutable index digest (sha256:...).")
    parser.add_argument("--expected-commit", default=None, help="Optional expected Git source commit SHA.")
    parser.add_argument("--expected-version", default=None, help="Optional expected OCI image version.")
    args = parser.parse_args(argv)
    result = verify_remote(
        index_digest=args.digest,
        expected_commit=args.expected_commit,
        expected_version=args.expected_version,
    )
    print(json.dumps(result, indent=2))
    if result["overall_status"] == "PASS":
        return 0
    if result["overall_status"] == "INCOMPLETE":
        return 2
    return 1


if __name__ == "__main__":
    sys.exit(main())
