"""Data provenance, content digests, source license lookup, and MANIFEST.json generation."""
from __future__ import annotations

import hashlib
import json
import subprocess
from datetime import datetime, timezone
from functools import lru_cache
from pathlib import Path
from typing import Any

import yaml

from . import __version__
from .common import CONFIG_DIR, SCHEMA_DIR

MANIFEST_SCHEMA_VERSION = "1.0.0"


def file_sha256(path: str | Path) -> str:
    """Compute SHA-256 hex digest of a file in streaming chunks."""
    h = hashlib.sha256()
    with Path(path).open("rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


@lru_cache(maxsize=1)
def load_source_registry() -> dict[str, dict[str, Any]]:
    """Load upstream dataset metadata and licences from config/data_sources.yaml."""
    raw = yaml.safe_load((CONFIG_DIR / "data_sources.yaml").read_text(encoding="utf8"))
    return dict(raw.get("sources", {}))


def config_digest() -> str:
    """Deterministic SHA-256 over all package config/ and schemas/ files."""
    h = hashlib.sha256()
    for root in (CONFIG_DIR, SCHEMA_DIR):
        if not root.exists():
            continue
        for p in sorted(root.rglob("*")):
            if p.is_file() and not p.name.startswith("."):
                rel = p.relative_to(root.parent).as_posix()
                h.update(rel.encode("utf8"))
                h.update(b"\0")
                h.update(p.read_bytes())
                h.update(b"\0")
    return h.hexdigest()


def git_commit_hash(repo_dir: Path | None = None) -> str | None:
    """Return current git HEAD commit hash if inside a git checkout, else None."""
    try:
        res = subprocess.run(
            ["git", "rev-parse", "HEAD"],
            cwd=repo_dir or Path(__file__).resolve().parents[2],
            capture_output=True,
            text=True,
            timeout=5,
            check=False,
        )
        if res.returncode == 0 and res.stdout.strip():
            return res.stdout.strip()
    except Exception:
        pass
    return None


def describe_file(
    role: str,
    path: str | Path,
    *,
    source_id: str | None = None,
    records: int | None = None,
    is_output: bool = False,
) -> dict[str, Any]:
    """Build an input or output file provenance entry."""
    p = Path(path)
    exists = p.is_file()
    entry: dict[str, Any] = {
        "role": role,
        "path": str(p),
        "sha256": file_sha256(p) if exists else None,
        "bytes": p.stat().st_size if exists else None,
    }
    if is_output:
        if records is not None:
            entry["records"] = int(records)
    else:
        entry["source_id"] = source_id
    return entry


def resolve_sources(source_ids: list[str] | set[str]) -> list[dict[str, Any]]:
    """Resolve source IDs to full license/attribution records from data_sources.yaml."""
    reg = load_source_registry()
    out: list[dict[str, Any]] = []
    for sid in sorted(set(source_ids)):
        if sid not in reg:
            continue
        s = reg[sid]
        rec: dict[str, Any] = {
            "id": s["id"],
            "name": s["name"],
            "license_spdx": s["license_spdx"],
            "commercial_use_allowed": bool(s["commercial_use_allowed"]),
            "share_alike": bool(s["share_alike"]),
            "attribution": str(s["attribution"]).strip(),
        }
        for opt in ("version", "url", "license_url", "citation", "notes"):
            if s.get(opt):
                rec[opt] = str(s[opt]).strip()
        out.append(rec)
    return out


def build_manifest(
    command: str,
    *,
    inputs: list[dict[str, Any]],
    outputs: list[dict[str, Any]],
    source_ids: list[str] | set[str] | None = None,
    parameters: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Assemble a schema-compliant provenance MANIFEST dict."""
    sids: set[str] = set(source_ids or [])
    for inp in inputs:
        if inp.get("source_id"):
            sids.add(inp["source_id"])
    return {
        "schema_version": MANIFEST_SCHEMA_VERSION,
        "generated_at_utc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "command": command,
        "package": {
            "name": "aurorai-npi",
            "version": __version__,
            "git_commit": git_commit_hash(),
            "config_sha256": config_digest(),
        },
        "parameters": parameters or {},
        "inputs": inputs,
        "data_sources": resolve_sources(sids),
        "outputs": outputs,
    }


def write_manifest(manifest: dict[str, Any], path: str | Path) -> Path:
    """Write MANIFEST.json atomically and return its Path."""
    dest = Path(path)
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp = dest.with_suffix(dest.suffix + ".tmp")
    tmp.write_text(json.dumps(manifest, indent=2, ensure_ascii=False) + "\n", encoding="utf8")
    tmp.replace(dest)
    return dest
