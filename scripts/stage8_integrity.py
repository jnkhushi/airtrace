"""Stage 8 project-integrity baseline, restoration and comparison utility."""

from __future__ import annotations

import argparse
import hashlib
import json
import shutil
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
AUDIT = ROOT / "results" / "stage8_audit"
BASELINE = AUDIT / "pre_audit_hashes.json"
BACKUP = AUDIT / "canonical_validation_backup"
REPORT = AUDIT / "post_documentation_integrity.json"
EXCLUDED_DIRS = {
    ".git", "__pycache__", ".pytest_cache", ".mypy_cache", ".ruff_cache",
    ".ipynb_checkpoints", "_env_check_parquet", "stage8_audit",
}


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def category(rel: str) -> str:
    first = rel.split("/", 1)[0]
    if first in {"docs", "README.md", "SPEC.md"}:
        return "documentation"
    if first in {"data", "models", "results", "app"}:
        return first
    return "code_and_config"


def inventory() -> dict[str, dict]:
    entries = {}
    for path in sorted(ROOT.rglob("*")):
        if not path.is_file():
            continue
        rel = path.relative_to(ROOT)
        if any(part in EXCLUDED_DIRS for part in rel.parts):
            continue
        if rel.parts[:3] == ("results", "stage8_audit"):
            continue
        if path.suffix == ".pyc":
            continue
        key = rel.as_posix()
        entries[key] = {
            "category": category(key),
            "bytes": path.stat().st_size,
            "sha256": sha256(path),
        }
    return entries


def is_validation_record(rel: str) -> bool:
    name = Path(rel).name
    return (
        rel.startswith("results/")
        and (
            "validation" in name
            or rel in {
                "results/benchmark/verification.json",
                "results/benchmark/logs/verification.log",
            }
        )
    )


def snapshot() -> int:
    if BASELINE.exists():
        raise SystemExit(f"Refusing to overwrite existing baseline: {BASELINE}")
    entries = inventory()
    AUDIT.mkdir(parents=True, exist_ok=True)
    document = {
        "stage": 8,
        "captured_at": datetime.now(timezone.utc).isoformat(),
        "root": str(ROOT),
        "excluded_directories": sorted(EXCLUDED_DIRS),
        "audit_directory_excluded": "results/stage8_audit",
        "file_count": len(entries),
        "total_bytes": sum(item["bytes"] for item in entries.values()),
        "files": entries,
    }
    BASELINE.write_text(json.dumps(document, indent=2) + "\n", encoding="utf-8")
    records = [rel for rel in entries if is_validation_record(rel)]
    for rel in records:
        destination = BACKUP / rel
        destination.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(ROOT / rel, destination)
    print(f"Baseline captured: {len(entries):,} files, {document['total_bytes']:,} bytes")
    print(f"Canonical validation records copied: {len(records)}")
    print(BASELINE)
    return 0


def restore() -> int:
    if not BACKUP.is_dir():
        raise SystemExit(f"Missing canonical backup directory: {BACKUP}")
    records = sorted(path for path in BACKUP.rglob("*") if path.is_file())
    for source in records:
        rel = source.relative_to(BACKUP)
        destination = ROOT / rel
        if not destination.resolve().is_relative_to(ROOT.resolve()):
            raise SystemExit(f"Unsafe restore destination: {destination}")
        destination.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(source, destination)
    print(f"Restored canonical validation records: {len(records)}")
    return 0


def compare() -> int:
    baseline = json.loads(BASELINE.read_text(encoding="utf-8"))["files"]
    current = inventory()
    changed = []
    missing = []
    for rel, before in baseline.items():
        after = current.get(rel)
        if after is None:
            missing.append({"path": rel, "category": before["category"]})
        elif after["sha256"] != before["sha256"]:
            changed.append({
                "path": rel,
                "category": before["category"],
                "before_sha256": before["sha256"],
                "after_sha256": after["sha256"],
            })
    added = [
        {"path": rel, "category": item["category"]}
        for rel, item in current.items() if rel not in baseline
    ]
    documentation_changes = [item for item in changed if item["category"] == "documentation"]
    protected_changes = [item for item in changed if item["category"] != "documentation"]
    documentation_missing = [item for item in missing if item["category"] == "documentation"]
    protected_missing = [item for item in missing if item["category"] != "documentation"]
    documentation_additions = [item for item in added if item["category"] == "documentation"]
    unexpected_additions = [item for item in added if item["category"] != "documentation"]
    passed = not (protected_changes or protected_missing or unexpected_additions)
    report = {
        "stage": 8,
        "compared_at": datetime.now(timezone.utc).isoformat(),
        "baseline": BASELINE.name,
        "baseline_file_count": len(baseline),
        "current_file_count": len(current),
        "status": "PASS" if passed else "FAIL",
        "protected_ok": passed,
        "documentation_changes_allowed": documentation_changes,
        "documentation_missing": documentation_missing,
        "documentation_additions_allowed": documentation_additions,
        "protected_changes": protected_changes,
        "protected_missing": protected_missing,
        "unexpected_additions": unexpected_additions,
    }
    AUDIT.mkdir(parents=True, exist_ok=True)
    REPORT.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(f"Integrity status: {report['status']}")
    print(f"Protected changes: {len(protected_changes)}; missing: {len(protected_missing)}; unexpected additions: {len(unexpected_additions)}")
    print(f"Intentional documentation changes: {len(documentation_changes)}; additions: {len(documentation_additions)}")
    print(REPORT)
    return 0 if passed else 1


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("mode", choices=("snapshot", "restore", "compare"))
    args = parser.parse_args()
    return {"snapshot": snapshot, "restore": restore, "compare": compare}[args.mode]()


if __name__ == "__main__":
    raise SystemExit(main())
