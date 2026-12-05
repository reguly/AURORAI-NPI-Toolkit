"""Standardisation: raw RMD / OxCGRT measures -> AURORAI standard NPI records (schema v1) + flat regimes table.

One standard record = one measure (RMD row) or one constant-level interval (OxCGRT), with
  what (npi_id, WHO L2 + setting), where (NUTS/LAU), when (start, end), how strong (typed regimes), provenance, PanSim grade.
Intensity lives in `regimes` (typed parameters), never in an ordinal level. OxCGRT levels are kept as provenance only.
"""
from __future__ import annotations

import json
from functools import lru_cache
from typing import Any

import pandas as pd

from .common import cfg_csv, country_iso3_to_2, is_missing
from .geography import GeoIndex

RECORD_COLUMNS = [
    "record_id",
    "npi_id",
    "label",
    "who_l2",
    "country",
    "granularity",
    "source_dataset",
    "source_url",
    "rmd_l2",
    "rmd_l3",
    "ox_indicator",
    "ox_level",
    "ox_flag",
    "start",
    "end",
    "status",
    "enforcement",
    "implementation",
    "target_group",
    "partial_kind",
    "partial_unspecified",
    "geo_level",
    "nuts0",
    "nuts1",
    "nuts2",
    "nuts3",
    "geo_code",
    "geo_scheme",
    "geo_nuts_level",
    "geo_area",
    "geo_resolution_needed",
    "lau_codes_resolved",
    "lau_names_unresolved",
    "pansim_grade",
    "mechanism_status",
    "regimes_json",
    "pansim_params_json",
]

SUBTYPE_FAMILIES = {  # regime field -> partial-restriction family name
    "restricted_hours_from": "hours",
    "reserved_hours_from": "hours",
    "channel_limit": "channel",
    "access_condition": "access",
    "density_m2_per_person": "density",
    "capacity_percent": "capacity",
    "group_size_max": "size_cap",
    "geographic_scope": "scope",
    "min_municipality_population": "scope",
    "age_min": "target",
    "age_max": "target",
    "risk_group": "target",
}


def partial_families(regimes: list[dict[str, Any]]) -> list[str]:
    fam: set[str] = set()
    for r in regimes:
        for k, f in SUBTYPE_FAMILIES.items():
            v = r.get(k)
            if v not in (None, "", [], "none"):
                fam.add(f)
    return sorted(fam)


def _enforcement(status: Any, implementation: Any) -> str:
    s = "" if is_missing(status) else str(status).lower()
    return {"mandatory": "mandatory", "voluntary": "voluntary"}.get(s, "unspecified")


def _catalogue() -> pd.DataFrame:
    return cfg_csv("npi_catalogue.csv").set_index("npi_id")


@lru_cache(maxsize=1)
def _rmd_pair_index() -> tuple[dict[tuple[str, str], tuple[str, str]], dict[str, tuple[str, str]]]:
    m = cfg_csv("rmd_to_npi.csv")
    exact: dict[tuple[str, str], tuple[str, str]] = {}
    wild: dict[str, tuple[str, str]] = {}
    for r in m.itertuples():
        if r.rmd_l3 == "*":
            wild.setdefault(str(r.rmd_l2), (str(r.npi_id), str(r.refine)))
        else:
            exact.setdefault((str(r.rmd_l2), str(r.rmd_l3)), (str(r.npi_id), str(r.refine)))
    return exact, wild


def map_rmd_pair(l2: str, l3: str) -> tuple[str, str]:
    """(npi_id, refine) for an RMD level-2/level-3 pair: exact pair first, then L2 wildcard, else GEN-OTH."""
    exact, wild = _rmd_pair_index()
    hit = exact.get((l2, l3))
    if hit is not None:
        return hit
    hit = wild.get(l2)
    if hit is not None:
        return hit
    return ("GEN-OTH", "")


def _regimes_by_record(regimes: pd.DataFrame | None) -> dict[str, list[dict[str, Any]]]:
    out: dict[str, list[dict[str, Any]]] = {}
    if regimes is None or not len(regimes):
        return out
    list_cols = ["access_condition", "education_levels", "sectors", "settings", "exemptions"]
    for rec in regimes.to_dict("records"):
        for c in list_cols:
            v = rec.get(c)
            if isinstance(v, str) and v.startswith("["):
                rec[c] = json.loads(v)
            elif is_missing(v):
                rec[c] = []
        rec = {k: (None if (not isinstance(v, (list, dict)) and is_missing(v)) else v) for k, v in rec.items()}
        key = str(rec["record_id"])
        cleaned = {k: v for k, v in rec.items() if k not in ("record_id", "source", "country", "l2", "l3")}
        out.setdefault(key, []).append(cleaned)
    return out


def _base_row(cat: pd.DataFrame, npi_id: str) -> dict[str, str]:
    c = cat.loc[npi_id] if npi_id in cat.index else cat.loc["GEN-OTH"]
    return dict(
        label=str(c["label"]),
        who_l2=str(c.get("who_l2", "")),
        pansim_grade=str(c["grade_code"]),
        mechanism_status=str(c["v1_mechanism_status"]),
    )


def standardise_rmd(
    rmd: pd.DataFrame, regimes: pd.DataFrame | None, geo: GeoIndex | None, countries_iso2: list[str]
) -> pd.DataFrame:
    cat = _catalogue()
    reg = _regimes_by_record(regimes)
    rows: list[dict[str, Any]] = []
    for r in rmd[rmd["iso2"].isin(countries_iso2)].itertuples():
        npi, refine = map_rmd_pair(str(r.rmd_l2), str(r.rmd_l3))
        rg = reg.get(str(r.record_id), [])
        if refine == "hours->SOC-CUR" and any(x.get("restricted_hours_from") for x in rg):
            npi = "SOC-CUR"
        impl = "" if is_missing(r.implementation) else str(r.implementation)
        fam = partial_families(rg) if impl == "Partial" else []
        g = (
            geo.resolve_rmd(str(r.iso2), r.geo_level, r.level1, r.level2, r.geo_area)
            if geo
            else dict(
                nuts0=str(r.iso2),
                nuts1="",
                nuts2="",
                nuts3="",
                geo_code=str(r.iso2),
                geo_scheme="NUTS2021",
                geo_nuts_level="0",
                geo_resolution_needed="geography not loaded",
                lau_codes_resolved="",
                lau_names_unresolved="",
            )
        )
        rows.append(
            dict(
                record_id=r.record_id,
                npi_id=npi,
                **_base_row(cat, npi),
                country=r.iso2,
                granularity="event",
                source_dataset="ECDC-JRC RMD 2022-10-01",
                source_url="" if is_missing(r.url_source) else str(r.url_source),
                rmd_l2="" if is_missing(r.rmd_l2) else str(r.rmd_l2),
                rmd_l3="" if is_missing(r.rmd_l3) else str(r.rmd_l3),
                start="" if is_missing(r.start) else str(r.start),
                end="" if is_missing(r.end) else str(r.end),
                status="observed",
                enforcement=_enforcement(r.status, impl),
                implementation=impl,
                target_group="" if is_missing(r.target_group) else str(r.target_group),
                partial_kind=";".join(fam),
                partial_unspecified=bool(impl == "Partial" and not fam),
                geo_level="" if is_missing(r.geo_level) else str(r.geo_level),
                geo_area="" if is_missing(r.geo_area) else str(r.geo_area),
                regimes_json=json.dumps(rg, ensure_ascii=False, default=str),
                **g,
            )
        )
    return pd.DataFrame(rows)


def standardise_oxcgrt(intervals: pd.DataFrame, regimes: pd.DataFrame | None) -> pd.DataFrame:
    """One record per constant (indicator, level, flag) interval. Notes-derived regimes are attached by indicator and date."""
    cat = _catalogue()
    omap_df = cfg_csv("oxcgrt_map.csv")
    omap: dict[tuple[str, int], str] = {(str(r.indicator), int(r.level)): str(r.npi_id) for r in omap_df.itertuples()}
    reg = _regimes_by_record(regimes)
    # index OxCGRT-note regimes: record_id 'TR-OX-C1-2020-03-16' -> (iso2, indicator prefix, date)
    by_key: dict[tuple[str, str], list[dict[str, Any]]] = {}
    for rid, rs in reg.items():
        parts = rid.split("-OX-")
        if len(parts) == 2:
            iso2, rest = parts
            ind, date = rest.split("-", 1)
            for x in rs:
                by_key.setdefault((iso2, ind), []).append(dict(x, note_date=date))
    rows: list[dict[str, Any]] = []
    counters: dict[tuple[str, str], int] = {}
    for r in intervals.sort_values(["country", "indicator", "start"]).itertuples():
        npi = omap.get((str(r.indicator), int(r.level)))
        if not npi:
            continue
        iso2 = country_iso3_to_2(str(r.country))
        short = str(r.indicator)[:2]
        rg = [
            x
            for x in by_key.get((iso2, short), [])
            if str(r.start) <= (x.get("date_from") or x["note_date"]) <= str(r.end)
            or str(r.start) <= x["note_date"] <= str(r.end)
        ]
        if r.indicator == "C6M" and any(x.get("restricted_hours_from") for x in rg) and int(r.level) >= 2:
            npi = "SOC-CUR"
        n = counters.setdefault((iso2, str(r.indicator)), 0)
        counters[(iso2, str(r.indicator))] += 1
        enf = (
            "voluntary"
            if (int(r.level) == 1 and r.indicator in ("C1M", "C2M", "C3M", "C6M")) or r.indicator in ("H2", "H3")
            else "mandatory"
        )
        rows.append(
            dict(
                record_id=f"{iso2}-OX-{r.indicator}-{n:03d}",
                npi_id=npi,
                **_base_row(cat, npi),
                country=iso2,
                granularity="ordinal level interval",
                source_dataset=f"OxCGRT compact national v1 (ordinal level {r.level})",
                source_url="https://github.com/OxCGRT/covid-policy-dataset",
                rmd_l2="",
                rmd_l3="",
                ox_indicator=r.indicator,
                ox_level=int(r.level),
                ox_flag="" if is_missing(r.flag) else int(r.flag),
                start=str(r.start),
                end=str(r.end),
                status="observed",
                enforcement=enf,
                implementation="",
                target_group="general population" if r.flag != 0 else "targeted",
                partial_kind="",
                partial_unspecified=False,
                geo_level="National",
                nuts0=iso2,
                nuts1="",
                nuts2="",
                nuts3="",
                geo_code=iso2,
                geo_scheme="NUTS2021",
                geo_nuts_level="0",
                geo_area="",
                geo_resolution_needed="",
                lau_codes_resolved="",
                lau_names_unresolved="",
                regimes_json=json.dumps(rg, ensure_ascii=False, default=str),
            )
        )
    return pd.DataFrame(rows)


def finalise(df: pd.DataFrame) -> pd.DataFrame:
    df = df.copy()
    if not len(df):
        return pd.DataFrame(columns=RECORD_COLUMNS)
    for c in RECORD_COLUMNS:
        if c not in df.columns:
            df[c] = "" if c != "partial_unspecified" else False
    for c in RECORD_COLUMNS:
        if c != "partial_unspecified":
            df[c] = df[c].map(lambda v: "" if is_missing(v) else v)
    return df[RECORD_COLUMNS].sort_values(["country", "start", "record_id"]).reset_index(drop=True)


def grade_summary(records: pd.DataFrame) -> pd.DataFrame:
    """Share of records per country and PanSim grade (record counts, not epidemiological weight)."""
    if not len(records):
        return pd.DataFrame(columns=["country", "total"])
    t = records.groupby(["country", "pansim_grade"]).size().unstack(fill_value=0)
    t["total"] = t.sum(axis=1)
    for g in [c for c in t.columns if c != "total"]:
        t[f"share_{g}"] = (t[g] / t["total"]).round(3)
    return t.reset_index()
