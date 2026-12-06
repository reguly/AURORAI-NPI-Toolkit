"""Validation: formal YAML JSON Schema (Draft 2020-12) checks, PanSim comparison, round trip, gold-set check."""
from __future__ import annotations

import json
from functools import cache, lru_cache
from pathlib import Path
from typing import Any

import pandas as pd
from jsonschema import Draft202012Validator
from referencing import Registry, Resource

from .common import cfg_csv, is_missing, is_valid_iso_date, list_schemas, load_schema
from .export_pansim import ExportOptions, export, pansim_rules_to_records
from .ingest import PANSIM_NAMED_RULES, load_pansim_rules
from .standardise import RECORD_COLUMNS

ENFORCEMENT = {"mandatory", "voluntary", "unspecified", "model_input"}
NUTS_LEVELS = {"0", "1", "2", "3", "LAU", ""}
# Legacy rule names PanSim treats specially; every other legacy name is a generic closure.
ALL_PANSIM_NAMED_RULES = set(PANSIM_NAMED_RULES)


@lru_cache(maxsize=1)
def _schema_registry() -> Registry[Any]:
    """Build an offline referencing.Registry containing every bundled .schema.yaml."""
    resources: list[tuple[str, Resource[Any]]] = []
    for fname in list_schemas():
        schema = load_schema(fname)
        res = Resource.from_contents(schema)
        if "$id" in schema:
            resources.append((schema["$id"], res))
        resources.append((fname, res))
    return Registry().with_resources(resources)


@cache
def _validator(schema_name: str) -> Draft202012Validator:
    schema = load_schema(schema_name)
    Draft202012Validator.check_schema(schema)
    return Draft202012Validator(schema, registry=_schema_registry())


def _format_errors(validator: Draft202012Validator, instance: Any) -> list[str]:
    errs: list[str] = []
    for e in sorted(validator.iter_errors(instance), key=lambda err: list(err.absolute_path)):
        path = ".".join(str(p) for p in e.absolute_path)
        errs.append(f"{path}: {e.message}" if path else e.message)
    return errs


def validate_regime(regime: dict[str, Any]) -> list[str]:
    """Validate a single regime object against schemas/npi_regime.schema.yaml."""
    errs = _format_errors(_validator("npi_regime"), regime)
    df = regime.get("date_from")
    if df is not None and not is_valid_iso_date(df):
        errs.append(f"date_from: invalid calendar date '{df}'")
    amin, amax = regime.get("age_min"), regime.get("age_max")
    if isinstance(amin, int) and isinstance(amax, int) and amin > amax:
        errs.append(f"age_min ({amin}) > age_max ({amax})")
    return errs


def validate_pansim_rules(data: dict[str, Any]) -> list[str]:
    """Validate a PanSim closure-rule JSON payload against schemas/pansim_closure_rules.schema.yaml."""
    return _format_errors(_validator("pansim_closure_rules"), data)


def validate_manifest(manifest: dict[str, Any]) -> list[str]:
    """Validate a provenance MANIFEST.json payload against schemas/provenance_manifest.schema.yaml."""
    return _format_errors(_validator("provenance_manifest"), manifest)


def _row_to_canonical(r: dict[str, Any]) -> tuple[dict[str, Any], list[str]]:
    """Convert a DataFrame row (from memory or CSV) into a canonical record object for schema validation."""
    parse_errors: list[str] = []

    def s(key: str) -> str:
        v = r.get(key)
        return "" if is_missing(v) else str(v)

    def opt_int_or_str(key: str) -> int | str | None:
        v = r.get(key)
        if is_missing(v):
            return ""
        if isinstance(v, bool):
            return str(v)
        if isinstance(v, int):
            return v
        if isinstance(v, float):
            return int(v) if v.is_integer() else str(v)
        return str(v)

    pu = r.get("partial_unspecified")
    if isinstance(pu, bool):
        pu_bool = pu
    elif isinstance(pu, str) and pu.lower() in ("true", "false"):
        pu_bool = pu.lower() == "true"
    elif is_missing(pu):
        pu_bool = False
    else:
        pu_bool = bool(pu)

    regimes: list[dict[str, Any]] = []
    raw_rg = r.get("regimes_json")
    if not is_missing(raw_rg):
        if isinstance(raw_rg, list):
            regimes = raw_rg
        else:
            try:
                parsed = json.loads(str(raw_rg))
                if isinstance(parsed, list):
                    regimes = parsed
                else:
                    parse_errors.append("regimes_json must decode to a JSON list")
            except Exception:
                parse_errors.append("regimes_json is not valid JSON")

    pansim_params: dict[str, Any] | None = None
    raw_pp = r.get("pansim_params_json")
    if not is_missing(raw_pp):
        if isinstance(raw_pp, dict):
            pansim_params = raw_pp
        else:
            try:
                parsed_pp = json.loads(str(raw_pp))
                if isinstance(parsed_pp, dict):
                    pansim_params = parsed_pp
                else:
                    parse_errors.append("pansim_params_json must decode to a JSON object")
            except Exception:
                parse_errors.append("pansim_params_json is not valid JSON")

    obj: dict[str, Any] = {
        "record_id": s("record_id"),
        "npi_id": s("npi_id"),
        "label": s("label"),
        "who_l2": s("who_l2"),
        "country": s("country"),
        "granularity": s("granularity"),
        "source_dataset": s("source_dataset"),
        "source_url": s("source_url"),
        "rmd_l2": s("rmd_l2"),
        "rmd_l3": s("rmd_l3"),
        "ox_indicator": s("ox_indicator"),
        "ox_level": opt_int_or_str("ox_level"),
        "ox_flag": opt_int_or_str("ox_flag"),
        "start": s("start"),
        "end": s("end"),
        "status": s("status"),
        "enforcement": s("enforcement"),
        "implementation": s("implementation"),
        "target_group": s("target_group"),
        "partial_kind": s("partial_kind"),
        "partial_unspecified": pu_bool,
        "geo_level": s("geo_level"),
        "nuts0": s("nuts0"),
        "nuts1": s("nuts1"),
        "nuts2": s("nuts2"),
        "nuts3": s("nuts3"),
        "geo_code": s("geo_code"),
        "geo_scheme": s("geo_scheme"),
        "geo_nuts_level": s("geo_nuts_level"),
        "geo_area": s("geo_area"),
        "geo_resolution_needed": s("geo_resolution_needed"),
        "lau_codes_resolved": s("lau_codes_resolved"),
        "lau_names_unresolved": s("lau_names_unresolved"),
        "pansim_grade": s("pansim_grade"),
        "mechanism_status": s("mechanism_status"),
        "regimes": regimes,
        "pansim_params": pansim_params,
    }
    return obj, parse_errors


def validate_records(df: pd.DataFrame) -> pd.DataFrame:
    """Formal schema v1 checks (YAML JSON Schema Draft 2020-12 + semantic checks). Returns one row per problem."""
    cat = set(cfg_csv("npi_catalogue.csv").npi_id)
    rec_validator = _validator("npi_standard_record")
    issues: list[dict[str, str]] = []

    def bad(rid: str, sev: str, msg: str) -> None:
        issues.append(dict(record_id=rid, severity=sev, problem=msg))

    for c in sorted(set(RECORD_COLUMNS) - set(df.columns)):
        bad("*", "error", f"missing column {c}")
    if "record_id" in df.columns and df["record_id"].duplicated().any():
        for rid in df.loc[df["record_id"].duplicated(), "record_id"].unique():
            bad(str(rid), "error", "duplicate record_id")

    for r in df.to_dict("records"):
        rid = "" if is_missing(r.get("record_id")) else str(r["record_id"])
        obj, parse_errs = _row_to_canonical(r)
        for pe in parse_errs:
            bad(rid, "error", pe)
        if obj["npi_id"] not in cat:
            bad(rid, "error", f"npi_id {obj['npi_id']} not in catalogue")

        for k in ("start", "end"):
            v = obj[k]
            if v and not is_valid_iso_date(v):
                bad(rid, "error", f"{k} is not ISO yyyy-mm-dd: {v}")
        if obj["start"] and obj["end"] and is_valid_iso_date(obj["start"]) and is_valid_iso_date(obj["end"]):
            if obj["end"] < obj["start"]:
                bad(rid, "error", "end before start")
        if not obj["start"]:
            bad(rid, "warning", "no start date")

        if not parse_errs:
            for err in _format_errors(rec_validator, obj):
                bad(rid, "error", f"schema: {err}")

        for x in obj["regimes"]:
            if not isinstance(x, dict):
                continue
            if x.get("restricted_hours_from") and not x.get("restricted_hours_until") and x.get("mode") == "closed":
                bad(rid, "warning", "restricted_hours_from without until")
            amin, amax = x.get("age_min"), x.get("age_max")
            if isinstance(amin, int) and isinstance(amax, int) and amin > amax:
                bad(rid, "error", f"regime age_min ({amin}) > age_max ({amax})")
    return pd.DataFrame(issues, columns=["record_id", "severity", "problem"])


SCHOOL_FAMILY = {"SOC-SCH", "SOC-SCH-DAY", "SOC-SCH-PRI", "SOC-SCH-SEC"}


def _family(npi: str) -> set[str]:
    return SCHOOL_FAMILY if npi in SCHOOL_FAMILY else {npi}


def compare_to_source(model: pd.DataFrame, source: pd.DataFrame, tol_days: int = 1) -> pd.DataFrame:
    """For each model (PanSim) record find the matching source record and report day differences.

    Matching: same country and NPI type (school levels count as one family); among those, prefer records whose period overlaps the model
    rule, then take the one with the nearest start date. If nothing overlaps, the nearest record is reported and flagged.
    """
    src = source[source["granularity"] == "event"].copy()
    src["_s"] = pd.to_datetime(src["start"].replace("", pd.NA), errors="coerce")
    src["_e"] = pd.to_datetime(src["end"].replace("", pd.NA), errors="coerce").fillna(pd.Timestamp("2100-01-01"))
    out: list[dict[str, Any]] = []
    for m in model.to_dict("records"):
        c = src[src["npi_id"].isin(_family(str(m["npi_id"]))) & (src["country"] == m["country"])]
        base = dict(model_record=m["record_id"], npi_id=m["npi_id"], model_start=m["start"], model_end=m["end"])
        if not len(c) or is_missing(m.get("start")):
            out.append(
                dict(
                    base,
                    source_record="",
                    source_start="",
                    source_end="",
                    delta_start_days=None,
                    delta_end_days=None,
                    reading="no source record of this type" if not len(c) else "model rule without date",
                )
            )
            continue
        ms = pd.Timestamp(m["start"])
        me = pd.Timestamp(m["end"]) if not is_missing(m.get("end")) else pd.Timestamp("2100-01-01")
        ov = c[(c["_s"] <= me) & (c["_e"] >= ms)]
        pool = ov if len(ov) else c
        s_ = pool.loc[(pool["_s"] - ms).abs().idxmin()]
        ds = int((ms - s_["_s"]).days)
        de = (
            int((pd.Timestamp(m["end"]) - s_["_e"]).days)
            if not is_missing(m.get("end")) and not is_missing(s_["end"])
            else None
        )
        if not len(ov):
            reading = "no source record overlaps in time"
        else:
            reading = "start within tolerance" if abs(ds) <= tol_days else ("model starts later" if ds > 0 else "model starts earlier")
        out.append(
            dict(
                base,
                source_record=s_["record_id"],
                source_start=s_["start"],
                source_end=s_["end"],
                delta_start_days=ds,
                delta_end_days=de,
                reading=reading,
            )
        )
    return pd.DataFrame(out)


def _norm_rules(rules: list[dict[str, Any]]) -> list[tuple[str, int, int, str]]:
    """Canonical form for comparing rule files: free-form closure names are ignored and closures are coalesced per location type
    (adjacent or overlapping windows of one type merge; types sharing identical windows share a rule)."""
    out: list[tuple[str, int, int, str]] = []
    per_type: dict[int, list[tuple[int, int]]] = {}
    for r in rules:
        if r["name"] in ALL_PANSIM_NAMED_RULES:
            try:
                p = f"{float(r['parameter']):g}"
            except Exception:
                p = str(r["parameter"])
            out.append((str(r["name"]), int(r["threshold"]), int(r["openAfter"]), p))
        else:
            for t in r["locationTypesToClose"]:
                per_type.setdefault(int(t), []).append((int(r["threshold"]), int(r["threshold"]) + int(r["openAfter"]) - 1))
    by_window: dict[tuple[int, int], set[int]] = {}
    for t, ivs in per_type.items():
        merged: list[list[int]] = []
        for s_, e_ in sorted(ivs):
            if merged and s_ <= merged[-1][1] + 1:
                merged[-1][1] = max(merged[-1][1], e_)
            else:
                merged.append([s_, e_])
        for s_, e_ in merged:
            by_window.setdefault((s_, e_), set()).add(t)
    out += [("closure", s_, e_ - s_ + 1, ",".join(str(t) for t in sorted(ts))) for (s_, e_), ts in by_window.items()]
    return sorted(out, key=lambda t: (t[1], t[0], t[3]))


def roundtrip(rules_path: str | Path, country: str, day0: str) -> tuple[bool, pd.DataFrame, pd.DataFrame]:
    """PanSim rule file -> standard records -> exported rule file; compare rules ignoring free-form closure names.

    Only rules with calendar triggers (afterDays) take part. Returns (ok, table of rules present on one side only, report).
    """
    raw = json.loads(Path(rules_path).read_text(encoding="utf8"))
    rules = raw["rules"] if isinstance(raw, dict) else raw
    rules = [r for r in rules if r.get("conditionType") == "afterDays" and int(r.get("openAfter", 0)) > 0]
    tab = load_pansim_rules(rules_path, day0)
    tab = tab[(tab["condition"] == "afterDays") & (tab["open_after"].astype(float) > 0)]
    recs = pansim_rules_to_records(tab, country)
    exp, rep = export(recs, ExportOptions(day0=day0, country=country, target="stock", sources="pansim", horizon_end="2100-01-01"))
    a, b = _norm_rules(rules), _norm_rules(exp["rules"])
    only_a = [t for t in a if t not in b]
    only_b = [t for t in b if t not in a]
    diff = pd.DataFrame(
        [dict(side="original_only", rule=t[0], threshold=t[1], open_after=t[2], parameter=t[3]) for t in only_a]
        + [dict(side="exported_only", rule=t[0], threshold=t[1], open_after=t[2], parameter=t[3]) for t in only_b],
        columns=["side", "rule", "threshold", "open_after", "parameter"],
    )
    return (len(diff) == 0), diff, rep


def check_gold(regimes: pd.DataFrame, gold: pd.DataFrame) -> pd.DataFrame:
    """Compare extracted regimes against hand-labelled fields.

    gold columns: record_id, date_from (optional), field, expected. A gold row passes when ANY regime of that record
    (optionally with the given date_from) holds the expected value (list fields: expected values must all be present).
    """
    rows: list[dict[str, Any]] = []
    for g in gold.to_dict("records"):
        sub = regimes[regimes["record_id"] == g["record_id"]]
        if isinstance(g.get("date_from"), str) and g["date_from"]:
            sub = sub[sub["date_from"] == g["date_from"]]
        ok = False
        got: list[Any] = []
        for r in sub.to_dict("records"):
            v = r.get(g["field"])
            if isinstance(v, str) and v.startswith("["):
                v_set = set(json.loads(v))
                exp = set(str(g["expected"]).split("|"))
                got.append(sorted(v_set))
                ok = ok or exp <= v_set
            else:
                got.append(v)
                try:
                    ok = ok or (not is_missing(v) and float(v) == float(g["expected"]))
                except Exception:
                    ok = ok or str(v) == str(g["expected"])
        rows.append(dict(g, passed=bool(ok), got=json.dumps(got, default=str)[:200]))
    return pd.DataFrame(rows)
