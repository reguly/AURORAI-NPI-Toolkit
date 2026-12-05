"""Shared helpers: config access, formal YAML schema loading, ISO maps, text normalisation, I/O."""
from __future__ import annotations

import datetime
import json
import re
import unicodedata
from functools import cache
from pathlib import Path
from typing import Any

import pandas as pd
import yaml

CONFIG_DIR = Path(__file__).parent / "config"
SCHEMA_DIR = Path(__file__).parent / "schemas"


@cache
def _cfg_csv_raw(name: str) -> pd.DataFrame:
    return pd.read_csv(CONFIG_DIR / name, dtype=str, keep_default_na=False)


def cfg_csv(name: str) -> pd.DataFrame:
    """Read a CSV from the package config directory (returns a safe copy of the cached frame)."""
    return _cfg_csv_raw(name).copy()


@cache
def cfg_json(name: str) -> Any:
    """Read a JSON file from the package config directory (cached)."""
    return json.loads((CONFIG_DIR / name).read_text(encoding="utf8"))


def list_schemas() -> list[str]:
    """Return sorted filenames of all formal YAML schemas bundled in the package."""
    return sorted(p.name for p in SCHEMA_DIR.glob("*.schema.yaml"))


@cache
def _load_schema_raw(filename: str) -> dict[str, Any]:
    path = SCHEMA_DIR / filename
    if not path.exists():
        raise FileNotFoundError(f"Unknown schema '{filename}' (available: {list_schemas()})")
    return dict(yaml.safe_load(path.read_text(encoding="utf8")))


def load_schema(name: str) -> dict[str, Any]:
    """Load a bundled JSON Schema (Draft 2020-12) authored in YAML.

    Accepts either a short name (e.g. ``'npi_standard_record'``) or a full filename
    (e.g. ``'npi_standard_record.schema.yaml'``).
    """
    filename = name if name.endswith(".yaml") else f"{name}.schema.yaml"
    return json.loads(json.dumps(_load_schema_raw(filename)))


def country_iso2(name: str) -> str:
    """Map an ECDC-JRC RMD country name to ISO 3166-1 alpha-2."""
    m: dict[str, str] = cfg_json("country_iso2.json")
    return m.get(name, name[:2].upper())


def country_iso3_to_2(code: str) -> str:
    """Map an ISO 3166-1 alpha-3 code (e.g. HUN, TUR, DEU) to alpha-2."""
    m: dict[str, str] = cfg_json("country_iso3.json")
    return m.get(code.upper(), code[:2].upper())


def norm_name(s: Any) -> str:
    """Accent-, case- and punctuation-insensitive key for place-name matching."""
    text = unicodedata.normalize("NFKD", str(s)).encode("ascii", "ignore").decode().lower()
    return re.sub(r"[^a-z0-9]", "", text)


def is_missing(x: Any) -> bool:
    """True for None, NaN, pd.NA, pd.NaT, or empty string (safe under pandas 2.x and 3.x)."""
    if x is None:
        return True
    if isinstance(x, str):
        return x.strip() == ""
    if isinstance(x, (list, dict, tuple, set)):
        return False
    try:
        return bool(pd.isna(x))
    except (TypeError, ValueError):
        return False


def is_valid_iso_date(s: Any) -> bool:
    """True iff s is a valid calendar date string in strict ISO YYYY-MM-DD format."""
    if not isinstance(s, str) or not re.fullmatch(r"\d{4}-\d{2}-\d{2}", s):
        return False
    try:
        datetime.date.fromisoformat(s)
        return True
    except ValueError:
        return False


def to_iso_date(x: Any) -> str | None:
    """Return ISO yyyy-mm-dd string or None. Accepts datetimes, Excel serials, dd/mm/yyyy and ISO strings."""
    if is_missing(x):
        return None
    if isinstance(x, pd.Timestamp) or hasattr(x, "isoformat"):
        return pd.Timestamp(x).strftime("%Y-%m-%d")
    s = str(x).strip()
    if re.fullmatch(r"\d{4}-\d{2}-\d{2}.*", s):
        candidate = s[:10]
        return candidate if is_valid_iso_date(candidate) else None
    m = re.fullmatch(r"(\d{1,2})/(\d{1,2})/(\d{4})", s)
    if m:
        try:
            d = datetime.date(int(m.group(3)), int(m.group(2)), int(m.group(1)))
            return d.isoformat()
        except ValueError:
            return None
    try:
        return pd.Timestamp(s).strftime("%Y-%m-%d")
    except Exception:
        return None


def days_between(a: str, b: str) -> int:
    return int((pd.Timestamp(b) - pd.Timestamp(a)).days)


def read_table(path: str | Path) -> pd.DataFrame:
    """Read csv / csv.gz / xlsx without guessing dtypes."""
    p = str(path)
    if p.endswith((".xlsx", ".xls")):
        return pd.read_excel(p)
    return pd.read_csv(p, low_memory=False)
