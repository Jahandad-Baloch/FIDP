# scripts/audit_pii_and_secrets.py
"""Automated pre-commit and CI scanner for credentials, secrets, PII, and git cleanliness."""

from __future__ import annotations

import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

# Forbidden secret patterns
SECRET_PATTERNS = [
    (r"sk-[a-zA-Z0-9_-]{30,}", "OpenAI API Key"),
    (r"sk-ant-[a-zA-Z0-9_-]{30,}", "Anthropic API Key"),
    (r"ghp_[a-zA-Z0-9]{36}", "GitHub Personal Access Token"),
    (r"github_pat_[a-zA-Z0-9_]{60,}", "GitHub Fine-Grained Token"),
    (r"AKIA[0-9A-Z]{16}", "AWS Access Key ID"),
    (r"-----BEGIN (?:RSA|EC|PGP|OPENSSH)? PRIVATE KEY-----", "Private Cryptographic Key"),
]

# Sensitive PII patterns
PII_PATTERNS = [
    (r"\b\d{3}-\d{2}-\d{4}\b", "US Social Security Number (SSN)"),
    (r"\b\d{3}-\d{3}-\d{3}\b", "Canadian Social Insurance Number (SIN)"),
]

EXCLUDED_SUFFIXES = {
    ".pdf",
    ".png",
    ".jpg",
    ".jpeg",
    ".ico",
    ".svg",
    ".lock",
    ".db",
    ".sqlite",
    ".pyc",
    ".gz",
}

ALLOWLIST_SUBSTRINGS = {
    "sk-abcdef1234",
    "sk-proj-test",
    "sk-live-secret-key-12345678",
    "mock_sha",
    "AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA=",
}


def _is_luhn_valid(card_num: str) -> bool:
    """Check Luhn validity to detect real credit card numbers."""
    digits = [int(c) for c in card_num if c.isdigit()]
    if len(digits) not in (15, 16):
        return False
    checksum = 0
    reverse_digits = digits[::-1]
    for i, d in enumerate(reverse_digits):
        if i % 2 == 1:
            doubled = d * 2
            checksum += doubled - 9 if doubled > 9 else doubled
        else:
            checksum += d
    return checksum % 10 == 0


def get_tracked_files() -> list[Path]:
    """Get list of files tracked by git."""
    try:
        res = subprocess.run(["git", "ls-files"], capture_output=True, text=True, check=True)
        return [ROOT / p.strip() for p in res.stdout.splitlines() if p.strip()]
    except Exception:
        # Fallback to file tree crawl if not inside a git checkout
        return [
            p
            for p in ROOT.rglob("*")
            if p.is_file() and not any(part.startswith(".") for part in p.parts)
        ]


def audit_private_fixtures_not_tracked() -> list[str]:
    """Enforce NFR-SEC-8: packages/contracts/fixtures/private/ must not be tracked in git."""
    violations: list[str] = []
    try:
        res = subprocess.run(
            ["git", "ls-files", "packages/contracts/fixtures/private/"],
            capture_output=True,
            text=True,
            check=True,
        )
        tracked_private = [line.strip() for line in res.stdout.splitlines() if line.strip()]
        if tracked_private:
            violations.append(
                "NFR-SEC-8 Violation: Private customer fixtures are committed to git tracking:\n  "
                + "\n  ".join(tracked_private)
            )
    except Exception as exc:
        violations.append(f"Could not execute git ls-files: {exc}")
    return violations


def audit_file_content(path: Path) -> list[str]:
    """Scan file text for secrets and real customer PII."""
    violations: list[str] = []
    if path.suffix.lower() in EXCLUDED_SUFFIXES:
        return violations
    if not path.exists():
        return violations

    try:
        content = path.read_text(encoding="utf-8", errors="ignore")
    except Exception:
        return violations

    lines = content.splitlines()
    for line_idx, line in enumerate(lines, start=1):
        if any(allowed in line for allowed in ALLOWLIST_SUBSTRINGS):
            continue

        # 1. Check Secret patterns
        for pattern, label in SECRET_PATTERNS:
            if re.search(pattern, line):
                violations.append(
                    f"{path.relative_to(ROOT)}:{line_idx} - High-risk secret detected ({label})"
                )

        # 2. Check PII patterns
        for pattern, label in PII_PATTERNS:
            if re.search(pattern, line):
                violations.append(
                    f"{path.relative_to(ROOT)}:{line_idx} - Suspected PII pattern detected ({label})"
                )

        # 3. Check Credit Card numbers with Luhn verification
        card_matches = re.findall(r"\b(?:\d{4}[ -]?){3}\d{4}\b", line)
        for match in card_matches:
            clean = re.sub(r"[ -]", "", match)
            if _is_luhn_valid(clean):
                violations.append(
                    f"{path.relative_to(ROOT)}:{line_idx} - Valid credit card number detected ({match[:4]}...)"
                )

    return violations


def main() -> int:
    print("--> Auditing codebase for secrets, PII, and private fixture isolation...")
    violations: list[str] = []

    # 1. Check private fixture untracked status
    violations.extend(audit_private_fixtures_not_tracked())

    # 2. Scan tracked files
    files = get_tracked_files()
    for f in files:
        violations.extend(audit_file_content(f))

    if violations:
        print(
            "\n❌ SECURITY AUDIT FAILED - The following violations were detected:\n",
            file=sys.stderr,
        )
        for v in violations:
            print(f"  • {v}", file=sys.stderr)
        print("\nPlease remove private data or credentials before committing.", file=sys.stderr)
        return 1

    print(f"✅ Security and PII audit clean: Scanned {len(files)} tracked files with 0 violations.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
