#!/usr/bin/env python3
"""Validate PAIOS Markdown specification corpus integrity and local cross-links."""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path
from typing import Any

LINK_RE = re.compile(r"\[([^\]]+)\]\(([^)]+)\)")
H1_RE = re.compile(r"^#\s+\S+", re.MULTILINE)


def validate_repo_docs(repo_root: Path) -> dict[str, Any]:
    """Check all top-level Markdown files for readability, H1 headers, and valid local links."""
    md_files = sorted(repo_root.glob("*.md"))
    errors: list[str] = []
    links_checked = 0

    if not md_files:
        errors.append("No top-level Markdown specification files found.")

    for md_path in md_files:
        try:
            content = md_path.read_text(encoding="utf-8")
        except OSError as exc:
            errors.append(f"{md_path.name}: failed to read file ({exc})")
            continue

        if not content.strip():
            errors.append(f"{md_path.name}: file is empty")
            continue

        if not H1_RE.search(content):
            errors.append(f"{md_path.name}: missing top-level '# ' heading")

        for _label, raw_target in LINK_RE.findall(content):
            target = raw_target.strip()
            if not target or target.startswith(("http://", "https://", "mailto:", "#")):
                continue
            clean_target = target.split("#", 1)[0].split("?", 1)[0].strip()
            if not clean_target:
                continue
            links_checked += 1
            resolved = (md_path.parent / clean_target).resolve()
            if not resolved.exists():
                errors.append(f"{md_path.name}: broken local link -> {raw_target}")

    return {
        "files_checked": len(md_files),
        "links_checked": links_checked,
        "error_count": len(errors),
        "errors": errors,
        "passed": len(errors) == 0,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Validate PAIOS specification docs.")
    parser.add_argument(
        "--root",
        type=Path,
        default=Path(__file__).resolve().parent.parent,
        help="Repository root directory containing specification Markdown files.",
    )
    parser.add_argument("--json", action="store_true", help="Print report as JSON.")
    args = parser.parse_args(argv)

    report = validate_repo_docs(args.root)
    if args.json:
        print(json.dumps(report, indent=2))
    else:
        status_label = "PASS" if report["passed"] else "FAIL"
        print(
            f"[{status_label}] Checked {report['files_checked']} Markdown files "
            f"and {report['links_checked']} local links ({report['error_count']} errors)."
        )
        for err in report["errors"]:
            print(f"  - {err}")

    return 0 if report["passed"] else 1


if __name__ == "__main__":
    sys.exit(main())
