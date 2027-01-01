"""Unit tests for scripts/verify_ghcr_consumer.py (no network calls)."""

from __future__ import annotations

import unittest

from scripts.verify_ghcr_consumer import (
    inspect_provenance_statement,
    inspect_sbom_statement,
    is_trusted_workflow_identity,
    validate_digest,
)

SAMPLE_DIGEST = "sha256:" + "a" * 64
WRONG_DIGEST = "sha256:" + "b" * 64


class VerifyGhcrConsumerTests(unittest.TestCase):
    def test_validate_digest_accepts_valid_sha256(self) -> None:
        self.assertEqual(validate_digest(SAMPLE_DIGEST), SAMPLE_DIGEST)

    def test_validate_digest_rejects_mutable_or_malformed(self) -> None:
        for bad in ("", "1.2.6", "sha256:1234", "sha512:" + "a" * 64, "sha256:" + "A" * 64):
            with self.assertRaises(ValueError):
                validate_digest(bad)

    def test_trusted_identity_accepts_only_api_release_tags(self) -> None:
        good = (
            "https://github.com/Kshama-1104/Skin_Cancer_Classification_Pipeline/"
            ".github/workflows/publish-ghcr.yml@refs/tags/api-v1.2.7"
        )
        branch = (
            "https://github.com/Kshama-1104/Skin_Cancer_Classification_Pipeline/"
            ".github/workflows/publish-ghcr.yml@refs/heads/main"
        )
        malformed_tag = (
            "https://github.com/Kshama-1104/Skin_Cancer_Classification_Pipeline/"
            ".github/workflows/publish-ghcr.yml@refs/tags/api-v1.2.7-rc1"
        )
        self.assertTrue(is_trusted_workflow_identity(good))
        self.assertFalse(is_trusted_workflow_identity(branch))
        self.assertFalse(is_trusted_workflow_identity(malformed_tag))

    def test_inspect_sbom_statement_detects_subject_match_and_unsigned(self) -> None:
        doc = {
            "_type": "https://in-toto.io/Statement/v0.1",
            "predicateType": "https://spdx.dev/Document",
            "subject": [{"digest": {"sha256": "a" * 64}}],
            "predicate": {"spdxVersion": "SPDX-2.3", "packages": [{"name": "pkg1"}, {"name": "pkg2"}]},
        }
        ok = inspect_sbom_statement(doc, SAMPLE_DIGEST)
        self.assertTrue(ok["subject_matches_amd64"])
        self.assertFalse(ok["has_dsse_signature"])
        self.assertEqual(ok["package_count"], 2)
        self.assertEqual(ok["spdx_version"], "SPDX-2.3")

        bad = inspect_sbom_statement(doc, WRONG_DIGEST)
        self.assertFalse(bad["subject_matches_amd64"])

    def test_inspect_provenance_statement_checks_commit_and_builder(self) -> None:
        commit = "64c0191c980334f43a3ac83da356b05cb29fe16b"
        doc = {
            "predicateType": "https://slsa.dev/provenance/v1",
            "subject": [{"digest": {"sha256": "a" * 64}}],
            "predicate": {
                "buildDefinition": {"internalParameters": {"github_workflow_sha": commit}},
                "runDetails": {"builder": {"id": "https://github.com/Kshama-1104/repo/actions/runs/1"}},
            },
        }
        res = inspect_provenance_statement(doc, SAMPLE_DIGEST, expected_commit=commit)
        self.assertTrue(res["subject_matches_amd64"])
        self.assertTrue(res["expected_commit_present"])
        self.assertFalse(res["has_dsse_signature"])


if __name__ == "__main__":
    unittest.main()
