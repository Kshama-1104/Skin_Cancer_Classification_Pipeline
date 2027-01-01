"""Unit tests for scripts/verify_ghcr_consumer.py (no network calls)."""

from __future__ import annotations

import json
import unittest

from scripts.verify_ghcr_consumer import (
    EXPECTED_REPO_URL,
    PROVENANCE_INVALID,
    PROVENANCE_MISSING,
    PROVENANCE_VALID,
    SBOM_INVALID,
    SBOM_MISSING,
    SBOM_VALID,
    SIGNATURE_INVALID,
    SIGNATURE_MISSING,
    SIGNATURE_VALID,
    TOOL_UNAVAILABLE,
    TRUSTED_OIDC_ISSUER,
    classify_gh_attestation_status,
    compute_overall_status,
    inspect_image_config,
    inspect_provenance_statement,
    inspect_sbom_statement,
    is_trusted_workflow_identity,
    parse_cosign_verify_output,
    validate_digest,
)

SAMPLE_DIGEST = "sha256:" + "a" * 64
WRONG_DIGEST = "sha256:" + "b" * 64
GOOD_IDENTITY = (
    "https://github.com/Kshama-1104/Skin_Cancer_Classification_Pipeline/"
    ".github/workflows/publish-ghcr.yml@refs/tags/api-v1.2.7"
)


class VerifyGhcrConsumerTests(unittest.TestCase):
    def test_validate_digest_accepts_valid_sha256(self) -> None:
        self.assertEqual(validate_digest(SAMPLE_DIGEST), SAMPLE_DIGEST)

    def test_validate_digest_rejects_mutable_or_malformed(self) -> None:
        for bad in ("", "1.2.6", "sha256:1234", "sha512:" + "a" * 64, "sha256:" + "A" * 64):
            with self.assertRaises(ValueError):
                validate_digest(bad)

    def test_trusted_identity_accepts_only_api_release_tags(self) -> None:
        branch = (
            "https://github.com/Kshama-1104/Skin_Cancer_Classification_Pipeline/"
            ".github/workflows/publish-ghcr.yml@refs/heads/main"
        )
        malformed_tag = (
            "https://github.com/Kshama-1104/Skin_Cancer_Classification_Pipeline/"
            ".github/workflows/publish-ghcr.yml@refs/tags/api-v1.2.7-rc1"
        )
        wrong_repo = (
            "https://github.com/evil/other/"
            ".github/workflows/publish-ghcr.yml@refs/tags/api-v1.2.7"
        )
        self.assertTrue(is_trusted_workflow_identity(GOOD_IDENTITY))
        self.assertFalse(is_trusted_workflow_identity(branch))
        self.assertFalse(is_trusted_workflow_identity(malformed_tag))
        self.assertFalse(is_trusted_workflow_identity(wrong_repo))

    def test_inspect_image_config_valid_and_failures(self) -> None:
        commit = "36800bd674ac18a54cc761edbd467c1c3f3b9bbe"
        cfg = {
            "os": "linux",
            "architecture": "amd64",
            "config": {
                "User": "appuser",
                "Labels": {
                    "org.opencontainers.image.revision": commit,
                    "org.opencontainers.image.version": "1.2.7",
                    "org.opencontainers.image.source": EXPECTED_REPO_URL,
                    "org.opencontainers.image.licenses": "Apache-2.0",
                },
            },
        }
        ok = inspect_image_config(cfg, expected_commit=commit, expected_version="1.2.7")
        self.assertTrue(ok["ok"])
        self.assertTrue(ok["non_root"])
        self.assertTrue(ok["platform_ok"])

        wrong_commit = inspect_image_config(cfg, expected_commit="0" * 40, expected_version="1.2.7")
        self.assertFalse(wrong_commit["ok"])
        self.assertFalse(wrong_commit["revision_ok"])

        root_cfg = json.loads(json.dumps(cfg))
        root_cfg["config"]["User"] = "root"
        self.assertFalse(inspect_image_config(root_cfg)["ok"])

        arm_cfg = json.loads(json.dumps(cfg))
        arm_cfg["architecture"] = "arm64"
        self.assertFalse(inspect_image_config(arm_cfg)["ok"])

    def test_inspect_sbom_statement_detects_subject_match_malformed_and_unsigned(self) -> None:
        doc = {
            "_type": "https://in-toto.io/Statement/v0.1",
            "predicateType": "https://spdx.dev/Document",
            "subject": [{"digest": {"sha256": "a" * 64}}],
            "predicate": {"spdxVersion": "SPDX-2.3", "packages": [{"name": "pkg1"}, {"name": "pkg2"}]},
        }
        ok = inspect_sbom_statement(doc, SAMPLE_DIGEST)
        self.assertTrue(ok["subject_matches_amd64"])
        self.assertTrue(ok["valid_structure"])
        self.assertFalse(ok["has_dsse_signature"])
        self.assertEqual(ok["package_count"], 2)

        bad_subj = inspect_sbom_statement(doc, WRONG_DIGEST)
        self.assertFalse(bad_subj["subject_matches_amd64"])
        self.assertFalse(bad_subj["valid_structure"])

        empty_pkgs = json.loads(json.dumps(doc))
        empty_pkgs["predicate"]["packages"] = []
        self.assertFalse(inspect_sbom_statement(empty_pkgs, SAMPLE_DIGEST)["valid_structure"])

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
        self.assertTrue(res["valid_structure"])
        self.assertTrue(res["subject_matches_amd64"])
        self.assertTrue(res["expected_commit_present"])
        self.assertFalse(res["has_dsse_signature"])

        bad_commit = inspect_provenance_statement(doc, SAMPLE_DIGEST, expected_commit="f" * 40)
        self.assertFalse(bad_commit["valid_structure"])

    def test_parse_cosign_verify_output_distinguishes_all_states(self) -> None:
        valid_payload = json.dumps(
            [
                {
                    "optional": {
                        "Subject": GOOD_IDENTITY,
                        "Issuer": TRUSTED_OIDC_ISSUER,
                        "Bundle": {"Payload": {"logIndex": 123}},
                    }
                }
            ]
        )
        res_ok = parse_cosign_verify_output(0, valid_payload, "")
        self.assertEqual(res_ok["status"], SIGNATURE_VALID)
        self.assertTrue(res_ok["tlog_verified"])

        no_tlog_payload = json.dumps(
            [{"optional": {"Subject": GOOD_IDENTITY, "Issuer": TRUSTED_OIDC_ISSUER}}]
        )
        self.assertEqual(parse_cosign_verify_output(0, no_tlog_payload, "")["status"], SIGNATURE_INVALID)

        bad_id_payload = json.dumps(
            [
                {
                    "optional": {
                        "Subject": "https://github.com/evil/repo/.github/workflows/x.yml@refs/heads/main",
                        "Issuer": TRUSTED_OIDC_ISSUER,
                        "Bundle": {"Payload": {"logIndex": 1}},
                    }
                }
            ]
        )
        self.assertEqual(parse_cosign_verify_output(0, bad_id_payload, "")["status"], SIGNATURE_INVALID)

        self.assertEqual(
            parse_cosign_verify_output(1, "", "Error: no signatures found")["status"],
            SIGNATURE_MISSING,
        )
        self.assertEqual(
            parse_cosign_verify_output(1, "", "Error: invalid signature")["status"],
            SIGNATURE_INVALID,
        )
        self.assertEqual(
            parse_cosign_verify_output(0, "not-json", "")["status"],
            SIGNATURE_INVALID,
        )

        v3_stdout = json.dumps(
            [
                {
                    "critical": {
                        "identity": {"docker-reference": f"ghcr.io/example/api@{SAMPLE_DIGEST}"},
                        "image": {"docker-manifest-digest": SAMPLE_DIGEST},
                        "type": "https://sigstore.dev/cosign/sign/v1",
                    },
                    "optional": {},
                }
            ]
        )
        v3_stderr_ok = (
            "The following checks were performed on each of these signatures:\n"
            "  - The cosign claims were validated\n"
            "  - Existence of the claims in the transparency log was verified offline\n"
            "  - The code-signing certificate was verified using trusted certificate authority certificates\n"
        )
        v3_ok = parse_cosign_verify_output(0, v3_stdout, v3_stderr_ok)
        self.assertEqual(v3_ok["status"], SIGNATURE_VALID)
        self.assertTrue(v3_ok["tlog_verified"])

        # v3 without tlog proof must still fail closed.
        v3_no_tlog = parse_cosign_verify_output(0, v3_stdout, "The cosign claims were validated\n")
        self.assertEqual(v3_no_tlog["status"], SIGNATURE_INVALID)

    def test_classify_gh_attestation_and_overall_status(self) -> None:
        self.assertEqual(
            classify_gh_attestation_status(
                tool_available=False,
                returncode=1,
                stderr="",
                valid_status=PROVENANCE_VALID,
                invalid_status=PROVENANCE_INVALID,
                missing_status=PROVENANCE_MISSING,
            ),
            TOOL_UNAVAILABLE,
        )
        self.assertEqual(
            classify_gh_attestation_status(
                tool_available=True,
                returncode=1,
                stderr="Error: HTTP 404: Not Found",
                valid_status=PROVENANCE_VALID,
                invalid_status=PROVENANCE_INVALID,
                missing_status=PROVENANCE_MISSING,
            ),
            PROVENANCE_MISSING,
        )
        self.assertEqual(
            classify_gh_attestation_status(
                tool_available=True,
                returncode=1,
                stderr="no attestations found",
                valid_status=SBOM_VALID,
                invalid_status=SBOM_INVALID,
                missing_status=SBOM_MISSING,
            ),
            SBOM_MISSING,
        )
        self.assertEqual(
            compute_overall_status(
                config_ok=True,
                signature_status=SIGNATURE_VALID,
                provenance_status=PROVENANCE_VALID,
                sbom_status=SBOM_VALID,
            ),
            "PASS",
        )
        self.assertEqual(
            compute_overall_status(
                config_ok=True,
                signature_status=TOOL_UNAVAILABLE,
                provenance_status=PROVENANCE_VALID,
                sbom_status=SBOM_VALID,
            ),
            "INCOMPLETE",
        )
        self.assertEqual(
            compute_overall_status(
                config_ok=True,
                signature_status=SIGNATURE_MISSING,
                provenance_status=PROVENANCE_VALID,
                sbom_status=SBOM_VALID,
            ),
            "FAIL",
        )


if __name__ == "__main__":
    unittest.main()
