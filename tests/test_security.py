"""Tests for norma.security redaction and SSRF guardrails."""

from __future__ import annotations

import logging
import unittest

from norma.core import GuardrailViolationError
from norma.security import RedactingLogFilter, Redactor, validate_public_http_url


class TestSecurity(unittest.TestCase):
    def test_redactor_scrubs_text_and_nested_mappings_without_mutating_input(self) -> None:
        redactor = Redactor()
        # Synthetic non-real placeholder patterns constructed dynamically to test regexes.
        fake_sk = "sk-" + "a1b2c3d4e5f6g7h8i9j0"
        fake_gh = "ghp_" + "1234567890abcdefghij1234"
        text = (
            f"Authorization: Bearer tok_super_secret_12345 "
            f"key={fake_sk} gh={fake_gh} url=https://alice:topsecret@example.com/api"
        )
        scrubbed = redactor.redact_text(text)
        self.assertNotIn("tok_super_secret_12345", scrubbed)
        self.assertNotIn(fake_sk, scrubbed)
        self.assertNotIn(fake_gh, scrubbed)
        self.assertNotIn("topsecret", scrubbed)
        self.assertIn("https://alice:[REDACTED]@example.com/api", scrubbed)

        fake_cloud_key = "LTAI" + "1234567890abcd"
        extra_scrubbed = redactor.redact_text(
            f"exact=my-runtime-secret key={fake_cloud_key}",
            extra_secrets=["my-runtime-secret"],
        )
        self.assertNotIn("my-runtime-secret", extra_scrubbed)
        self.assertNotIn(fake_cloud_key, extra_scrubbed)

        payload = {
            "user": "alice",
            "api_key": "never-leak",
            "nested": {
                "note": f"used {fake_sk}",
                "headers": {"Authorization": "Bearer abcdefgh12"},
            },
        }
        cleaned = redactor.redact_mapping(payload)
        self.assertEqual(payload["api_key"], "never-leak")  # input not mutated
        self.assertEqual(cleaned["api_key"], "[REDACTED]")
        self.assertEqual(cleaned["nested"]["headers"]["Authorization"], "[REDACTED]")
        self.assertNotIn(fake_sk, cleaned["nested"]["note"])

    def test_redacting_log_filter(self) -> None:
        filt = RedactingLogFilter()
        rec = logging.LogRecord(
            name="norma.test",
            level=logging.INFO,
            pathname=__file__,
            lineno=1,
            msg="Header was %s",
            args=("Bearer my_secret_token_999",),
            exc_info=None,
        )
        self.assertTrue(filt.filter(rec))
        self.assertNotIn("my_secret_token_999", rec.getMessage())

    def test_validate_public_http_url_blocks_ssrf_and_credentials(self) -> None:
        self.assertEqual(
            validate_public_http_url("https://example.com/docs"),
            "https://example.com/docs",
        )
        self.assertEqual(
            validate_public_http_url("http://example.com/docs", allow_http=True),
            "http://example.com/docs",
        )
        self.assertEqual(
            validate_public_http_url("https://93.184.216.34/docs"),
            "https://93.184.216.34/docs",
        )
        blocked = [
            "http://example.com/docs",  # http disallowed by default
            "file:///etc/passwd",
            "https://user:pass@example.com/",
            "https://localhost/admin",
            "https://127.0.0.1/status",
            "https://169.254.169.254/latest/meta-data/",
            "https://100.64.0.1/cgnat",
            "https://100.100.100.200/latest/meta-data/",
            "https://10.0.0.1/internal",
            "https://192.168.1.5/",
            "https://[::1]/",
            "https://[::ffff:127.0.0.1]/",
            "https://[::ffff:100.100.100.200]/",
            "https://metadata.google.internal/",
            "https://service.internal/api",
        ]
        for bad_url in blocked:
            with self.subTest(url=bad_url), self.assertRaises(GuardrailViolationError):
                validate_public_http_url(bad_url)


if __name__ == "__main__":
    unittest.main()
