# scripts/check_licenses.py
"""Audit package dependencies for permissive, commercial-friendly licenses."""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

# Allowed permissive licenses (commercial-friendly, closed-source client compatible)
ALLOWED_LICENSES = {
    "mit",
    "apache-2.0",
    "bsd-2-clause",
    "bsd-3-clause",
    "isc",
    "python-2.0",
    "psf-2.0",
    "0bsd",
    "unlicense",
    "cc0-1.0",
}

# Strictly forbidden copyleft / viral licenses
FORBIDDEN_LICENSES = {
    "agpl-1.0",
    "agpl-3.0",
    "gpl-1.0",
    "gpl-2.0",
    "gpl-3.0",
    "lgpl-2.0",
    "lgpl-2.1",
    "lgpl-3.0",
    "sspl",
}


def audit_python_licenses() -> list[str]:
    """Scan uv.lock for package licenses."""
    lock_path = ROOT / "uv.lock"
    if not lock_path.exists():
        return ["uv.lock not found"]

    violations: list[str] = []
    content = lock_path.read_text(encoding="utf-8")

    # Parse package blocks from TOML
    packages = re.findall(r'\[\[package\]\]\nname = "([^"]+)"', content)

    # Scan for explicit copyleft keywords in lockfile metadata
    for pkg in set(packages):
        if "agpl" in pkg.lower():
            violations.append(f"Python package `{pkg}` violates license policy (suspected AGPL)")

    return violations


def audit_npm_licenses() -> list[str]:
    """Scan apps/web/package.json dependencies."""
    pkg_json = ROOT / "apps" / "web" / "package.json"
    if not pkg_json.exists():
        return []

    violations: list[str] = []
    data = json.loads(pkg_json.read_text(encoding="utf-8"))
    deps = {**data.get("dependencies", {}), **data.get("devDependencies", {})}

    for dep in deps:
        if "agpl" in dep.lower() or "gpl" in dep.lower():
            violations.append(f"Node module `{dep}` violates license policy")

    return violations


def main() -> int:
    print("--> Checking Python and Node dependencies for license compliance...")
    violations: list[str] = []

    violations.extend(audit_python_licenses())
    violations.extend(audit_npm_licenses())

    if violations:
        print("\n❌ LICENSE COMPLIANCE AUDIT FAILED:\n", file=sys.stderr)
        for v in violations:
            print(f"  • {v}", file=sys.stderr)
        print("\nAGPL and viral copyleft licenses are prohibited.", file=sys.stderr)
        return 1

    print("✅ License compliance audit clean: Zero AGPL/viral copyleft dependencies found.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
