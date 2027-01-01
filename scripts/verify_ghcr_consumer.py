#!/usr/bin/env python3
"""Independent anonymous GHCR consumer verifier for Skin Cancer AI API images.

Verifies:
1. Immutable sha256 digest format (fail-closed).
2. OCI index manifest, linux/amd64 platform manifest, and attestation manifest.
3. SPDX-2.3 SBOM and SLSA Provenance v1 subject-digest binding & DSSE signature presence.
4. Release-tag-only Cosign OIDC identity regex helper.
5. Optional invocation of `cosign verify` and `gh attestation verify` when installed.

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
TRUSTED_OIDC_ISSUER = "https://token.actions.githubusercontent.com"
TRUSTED_IDENTITY_REGEX = (
    r"^https://github\.com/Kshama-1104/Skin_Cancer_Classification_Pipeline/"
    r"\.github/workflows/publish-ghcr\.yml@refs/tags/api-v[0-9]+\.[0-9]+\.[0-9]+$"
)


def validate_digest(digest: str) -> str:
    """Validate an immutable sha256 OCI digest string."""
    cleaned = digest.strip()
    if not DIGEST_RE.match(cleaned):
        raise ValueError(f"Invalid immutable sha256 digest: {digest!r}")
    return cleaned


def is_trusted_workflow_identity(identity: str) -> bool:
    """Return True strictly for api-vMAJOR.MINOR.PATCH tag runs of publish-ghcr.yml."""
    return bool(re.match(TRUSTED_IDENTITY_REGEX, identity))


def inspect_sbom_statement(doc: Dict[str, Any], expected_amd64_digest: str) -> Dict[str, Any]:
    """Validate an in-toto SPDX SBOM JSON document and its subject digest binding."""
    expected_hex = validate_digest(expected_amd64_digest).split(":", 1)[1]
    subjects: List[str] = [
        str(s.get("digest", {}).get("sha256", ""))
        for s in (doc.get("subject") or [])
        if isinstance(s, dict)
    ]
    pred = doc.get("predicate") or {}
    return {
        "predicate_type": doc.get("predicateType"),
        "spdx_version": pred.get("spdxVersion"),
        "package_count": len(pred.get("packages") or []),
        "subject_matches_amd64": expected_hex in subjects,
        "has_dsse_signature": ("signatures" in doc or "payload" in doc),
    }


def inspect_provenance_statement(
    doc: Dict[str, Any],
    expected_amd64_digest: str,
    expected_commit: Optional[str] = None,
) -> Dict[str, Any]:
    """Validate an in-toto SLSA Provenance v1 JSON document and subject digest binding."""
    expected_hex = validate_digest(expected_amd64_digest).split(":", 1)[1]
    subjects: List[str] = [
        str(s.get("digest", {}).get("sha256", ""))
        for s in (doc.get("subject") or [])
        if isinstance(s, dict)
    ]
    pred = doc.get("predicate") or {}
    builder_id = ((pred.get("runDetails") or {}).get("builder") or {}).get("id")
    blob_text = json.dumps(doc)
    commit_found = bool(expected_commit and expected_commit in blob_text) if expected_commit else None
    return {
        "predicate_type": doc.get("predicateType"),
        "builder_id": builder_id,
        "subject_matches_amd64": expected_hex in subjects,
        "expected_commit_present": commit_found,
        "has_dsse_signature": ("signatures" in doc or "payload" in doc),
    }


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


def verify_remote(
    *,
    index_digest: str,
    ghcr_path: str = DEFAULT_GHCR_PATH,
    image_repo: str = DEFAULT_IMAGE_REPO,
    expected_commit: Optional[str] = None,
) -> Dict[str, Any]:
    """Run anonymous GHCR Registry v2 + optional Cosign/gh attestation verification."""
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
        (m for m in manifests if (m.get("platform") or {}).get("os") == "linux" and (m.get("platform") or {}).get("architecture") == "amd64"),
        None,
    )
    if amd64 is None:
        raise RuntimeError("No linux/amd64 manifest found in OCI index.")
    amd64_digest = validate_digest(amd64["digest"])

    att = next(
        (m for m in manifests if (m.get("annotations") or {}).get("vnd.docker.reference.type") == "attestation-manifest"),
        None,
    )
    sbom_result: Optional[Dict[str, Any]] = None
    prov_result: Optional[Dict[str, Any]] = None
    if att is not None:
        att_headers = {
            "Authorization": f"Bearer {token}",
            "Accept": "application/vnd.oci.image.manifest.v1+json",
        }
        att_doc = _fetch_json(
            f"https://ghcr.io/v2/{ghcr_path}/manifests/{validate_digest(att['digest'])}",
            headers=att_headers,
        )
        for layer in att_doc.get("layers") or []:
            ptype = (layer.get("annotations") or {}).get("in-toto.io/predicate-type")
            ldigest = validate_digest(layer["digest"])
            blob_url = f"https://ghcr.io/v2/{ghcr_path}/blobs/{ldigest}"
            if ptype == "https://spdx.dev/Document":
                sbom_result = inspect_sbom_statement(_fetch_blob(blob_url, token, ldigest), amd64_digest)
            elif ptype == "https://slsa.dev/provenance/v1":
                prov_result = inspect_provenance_statement(
                    _fetch_blob(blob_url, token, ldigest), amd64_digest, expected_commit
                )

    digest_ref = f"{image_repo}@{digest}"
    cosign_status = "NOT_VERIFIED_TOOL_MISSING"
    if shutil.which("cosign"):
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
        cosign_status = "PASS" if proc.returncode == 0 else "FAIL"

    gh_status = "NOT_VERIFIED_TOOL_MISSING"
    if shutil.which("gh"):
        proc = subprocess.run(
            [
                "gh",
                "attestation",
                "verify",
                f"oci://{digest_ref}",
                "--owner",
                "Kshama-1104",
                "--repo",
                "Kshama-1104/Skin_Cancer_Classification_Pipeline",
            ],
            capture_output=True,
            text=True,
        )
        gh_status = "PASS" if proc.returncode == 0 else "FAIL"

    return {
        "image_ref": digest_ref,
        "index_digest": digest,
        "amd64_digest": amd64_digest,
        "sbom": sbom_result,
        "provenance": prov_result,
        "cosign_verify": cosign_status,
        "gh_attestation_verify": gh_status,
    }


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="Verify published GHCR API image anonymously.")
    parser.add_argument("--digest", required=True, help="Immutable index digest (sha256:...).")
    parser.add_argument("--expected-commit", default=None, help="Optional expected Git source commit SHA.")
    args = parser.parse_args(argv)
    result = verify_remote(index_digest=args.digest, expected_commit=args.expected_commit)
    print(json.dumps(result, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
