"""Importers: ECDC-JRC RMD, OxCGRT (compact + notes), PanSim closure-rule files."""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pandas as pd

from .common import country_iso2, country_iso3_to_2, to_iso_date

RMD_SHEET = "20220930_Extraction_DBclosure"
RMD_COLS = {
    "Country": "country",
    "Level1 Sub-national": "level1",
    "Level2 Sub-national": "level2",
    "Response_meas_LEV_1": "rmd_l1",
    "Response_meas_LEV_2": "rmd_l2",
    "Response_meas_LEV_3": "rmd_l3",
    "Target_group": "target_group",
    "Status": "status",
    "Implementation": "implementation",
    "Geo_level": "geo_level",
    "Date_start": "start",
    "Date_end": "end",
    "Geo_area": "geo_area",
    "Notes": "notes",
    "URL_source": "url_source",
    "MeasureId": "measure_id",
}

PANSIM_RULE_COLUMNS = [
    "rule_no",
    "name",
    "condition",
    "threshold",
    "threshold2",
    "open_after",
    "close_after",
    "parameter",
    "location_types",
    "start",
    "end",
]


def load_rmd(path: str | Path) -> pd.DataFrame:
    """Load the ECDC-JRC Response Measures Database archive (xlsx sheet 20220930_Extraction_DBclosure, or a CSV of it)."""
    p = str(path)
    df = pd.read_excel(p, sheet_name=RMD_SHEET) if p.endswith((".xlsx", ".xls")) else pd.read_csv(p, low_memory=False)
    df.columns = [str(c).strip() for c in df.columns]  # the published workbook has ' MeasureId' with a leading space
    missing = set(RMD_COLS) - set(df.columns)
    if missing:
        raise ValueError(f"RMD file lacks columns {sorted(missing)}")
    df = df.rename(columns=RMD_COLS)[list(RMD_COLS.values())].copy()
    df["start"] = df["start"].map(to_iso_date)
    df["end"] = df["end"].map(to_iso_date)
    df["status"] = df["status"].astype(str).str.lower().replace({"nan": "", "not_applicable_or_none": "not_applicable"})
    df["iso2"] = df["country"].map(country_iso2)
    df["measure_id"] = df["measure_id"].astype(int)
    df["record_id"] = df["iso2"] + "-RMD-" + df["measure_id"].astype(str)
    return df


OX_INDICATORS = ["C1M", "C2M", "C3M", "C4M", "C5M", "C6M", "C7M", "C8EV", "H2", "H3", "H6M", "H8M"]


def _ox_columns(df: pd.DataFrame) -> dict[str, tuple[str, str | None]]:
    """Map indicator code -> (level column, flag column or None)."""
    out: dict[str, tuple[str, str | None]] = {}
    for code in OX_INDICATORS:
        lv = [c for c in df.columns if c.startswith(code + "_") and not c.endswith(("_Flag", "_Notes"))]
        if lv:
            fl = code + "_Flag"
            out[code] = (lv[0], fl if fl in df.columns else None)
    return out


def oxcgrt_intervals(compact: pd.DataFrame, country_codes: list[str] | None = None) -> pd.DataFrame:
    """Run-length encode OxCGRT ordinal levels (+ flag) into constant intervals per country and indicator.

    National rows only (Jurisdiction == NAT_TOTAL when that column exists). Output columns:
    country (ISO3), indicator, name, level, flag, start, end, days. Level 0 / missing intervals are dropped.
    """
    df = compact
    if "Jurisdiction" in df.columns:
        df = df[df["Jurisdiction"] == "NAT_TOTAL"]
    if country_codes:
        df = df[df["CountryCode"].isin(country_codes)]
    cols = _ox_columns(df)
    rows: list[dict[str, Any]] = []
    for cc, g in df.groupby("CountryCode"):
        g = g.assign(_d=pd.to_datetime(g["Date"].astype(str), format="%Y%m%d", errors="coerce")).sort_values("_d")
        for code, (lc, fc) in cols.items():
            lvl = pd.to_numeric(g[lc], errors="coerce").fillna(0).astype(int).to_numpy()
            flg = pd.to_numeric(g[fc], errors="coerce").to_numpy() if fc else [float("nan")] * len(g)
            dates = g["_d"].to_numpy()
            start = 0
            for i in range(1, len(g) + 1):
                if i == len(g) or lvl[i] != lvl[start] or not _same_flag(flg[i], flg[start]):
                    if lvl[start] > 0:
                        s, e = pd.Timestamp(dates[start]), pd.Timestamp(dates[i - 1])
                        rows.append(
                            dict(
                                country=cc,
                                indicator=code,
                                name=lc.split("_", 1)[1],
                                level=int(lvl[start]),
                                flag=None if pd.isna(flg[start]) else int(flg[start]),
                                start=s.strftime("%Y-%m-%d"),
                                end=e.strftime("%Y-%m-%d"),
                                days=(e - s).days + 1,
                            )
                        )
                    start = i
    return pd.DataFrame(rows, columns=["country", "indicator", "name", "level", "flag", "start", "end", "days"])


def _same_flag(a: Any, b: Any) -> bool:
    return bool((pd.isna(a) and pd.isna(b)) or a == b)


# fullwithnotes columns are named like "C1_Notes" (no M/EV suffix); prefix -> compact-file indicator code
OX_NOTE_PREFIXES = {
    "C1": "C1M",
    "C2": "C2M",
    "C3": "C3M",
    "C4": "C4M",
    "C5": "C5M",
    "C6": "C6M",
    "C7": "C7M",
    "H6": "H6M",
    "H8": "H8M",
}  # C8 (international travel) and H2/H3 (testing, tracing) notes are not used by the PanSim export


def oxcgrt_dated_notes(paths: list[str | Path], country_codes: list[str], chunksize: int = 20000) -> pd.DataFrame:
    """Read dated free-text notes from OxCGRT fullwithnotes files (national, one file per year).

    Returns columns: id (ISO2-OX-<C1..>-<date>), country (ISO3), indicator (compact-file code), date, text.
    Only rows with a non-empty *_Notes cell are returned. Files are large (40-60 MB): read in chunks, selected columns only.
    """
    out: list[dict[str, Any]] = []
    for p in paths:
        header = pd.read_csv(p, nrows=0).columns
        note_cols = {c: c.split("_")[0] for c in header if c.endswith("_Notes") and c.split("_")[0] in OX_NOTE_PREFIXES}
        use = ["CountryCode", "Jurisdiction", "Date"] + list(note_cols)
        for ch in pd.read_csv(p, usecols=[c for c in use if c in header], chunksize=chunksize, low_memory=False):
            ch = ch[ch["CountryCode"].isin(country_codes)]
            if "Jurisdiction" in ch.columns:
                ch = ch[ch["Jurisdiction"] == "NAT_TOTAL"]
            for col, prefix in note_cols.items():
                sub = ch[ch[col].notna() & (ch[col].astype(str).str.strip() != "")]
                for _, r in sub.iterrows():
                    d = pd.to_datetime(str(int(r["Date"])), format="%Y%m%d").strftime("%Y-%m-%d")
                    iso2 = country_iso3_to_2(str(r["CountryCode"]))
                    out.append(
                        dict(
                            id=f"{iso2}-OX-{prefix}-{d}",
                            country=r["CountryCode"],
                            indicator=OX_NOTE_PREFIXES[prefix],
                            date=d,
                            text=str(r[col]).strip(),
                        )
                    )
    return pd.DataFrame(out, columns=["id", "country", "indicator", "date", "text"]).drop_duplicates("id").reset_index(drop=True)


OX_ISO3_TO_2 = {"HUN": "HU", "BEL": "BE", "ESP": "ES", "ITA": "IT", "TUR": "TR", "BRA": "BR"}

# ---- PanSim rule files ------------------------------------------------------------------------------------------------

PANSIM_NAMED_RULES = [
    "Masks",
    "Curfew",
    "HolidayMode",
    "QuarantineImmune",
    "LockdownNonvacc",
    "QuarantinePolicy",
    "SchoolAgeRestriction",
    "ExposeToMutation",
    "ReduceMovement",
    "TestingProb",
]
# Rules with a "type" member are typed rules (PanSim docs/INTERVENTIONS.md); their kinds:
PANSIM_TYPED_TYPES = [
    "closeLocations",
    "masksLegacy",
    "curfew",
    "holidayMode",
    "quarantineImmune",
    "lockdownNonImmune",
    "quarantinePolicy",
    "schoolAgeLimit",
    "seedVariant",
    "reduceMovement",
    "testingProbabilities",
    "masks",
    "teleworking",
    "stayHome",
    "accessCertificate",
    "capacityLimit",
    "openingHours",
]


def load_pansim_rules(path: str | Path, day0: str) -> pd.DataFrame:
    """Parse a PanSim closure-rule JSON into dated rules. Day 0 of the simulation must be given (HU file: 2020-09-23).

    afterDays rules: start = day0 + threshold, duration = openAfter days (inclusive end = start + openAfter - 1).
    Other trigger types (hospitalizedFraction, newDeadFraction) have no calendar date: start/end are None.
    """
    data = json.loads(Path(path).read_text(encoding="utf8"))
    rules = data["rules"] if isinstance(data, dict) else data
    typed = [str(r.get("name", i)) for i, r in enumerate(rules) if "type" in r]
    if typed:
        raise ValueError(
            f"{path}: {len(typed)} typed rule(s) (e.g. '{typed[0]}'); ingest-pansim reads legacy rules only. "
            "Typed rules already carry named parameters (PanSim docs/INTERVENTIONS.md)."
        )
    out: list[dict[str, Any]] = []
    for i, r in enumerate(rules):
        cond = r.get("conditionType")
        start = end = None
        if cond == "afterDays":
            s = pd.Timestamp(day0) + pd.Timedelta(days=int(r["threshold"]))
            start = s.strftime("%Y-%m-%d")
            n = int(r.get("openAfter", 0))
            end = (s + pd.Timedelta(days=max(n - 1, 0))).strftime("%Y-%m-%d") if n > 0 else None
        out.append(
            dict(
                rule_no=i,
                name=r["name"],
                condition=cond,
                threshold=r.get("threshold"),
                threshold2=r.get("threshold2"),
                open_after=r.get("openAfter"),
                close_after=r.get("closeAfter"),
                parameter=str(r.get("parameter", "")),
                location_types=",".join(str(x) for x in r.get("locationTypesToClose", [])),
                start=start,
                end=end,
            )
        )
    return pd.DataFrame(out, columns=PANSIM_RULE_COLUMNS)
