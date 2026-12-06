"""Export standard NPI records to a PanSim closure-rule JSON, and the reverse (PanSim rules -> standard records).

Two targets (PanSim docs/INTERVENTIONS.md):

* ``stock``: legacy rules, {name, conditionType, threshold, threshold2, parameter, closeAfter, openAfter,
  locationTypesToClose}. Every PanSim version reads them. PanSim knows 10 named rule types; any other name closes the
  listed location types (at most 9 types per closure rule).
* ``typed``: typed rules ({"type": ..., "trigger": {...}, named members}), read by PanSim with typed interventions
  (branch npi-extension and later). They add closures that keep workers home, curfews inside one day, setting-scoped
  masks, teleworking, targeted stay-home, access certificates, capacity limits, opening hours, a regional scope and an
  adherence share.

The former ``patched`` target (rules named Teleworking, Capacity, StayHomeAge, ... for an untested PanSim patch) is
superseded: PanSim reads such names as generic closures, so ``Capacity`` would close the venues it was meant to limit.

Every record gets a decision in the export report: emitted, or skipped with a reason. Nothing is dropped silently.
Parameters that cannot be derived from legal text (ReduceMovement fraction, TestingProb vector, mask multiplier) must be
supplied by the user (--params), because they are calibration results, not facts about the measure.
"""
from __future__ import annotations

import json
import re
from collections import Counter
from dataclasses import dataclass, field
from typing import Any

import pandas as pd

from .common import cfg_csv, is_missing

DEFAULT_HORIZON_END = "2022-12-31"
MAX_CLOSURE_LOCATION_TYPES = 9  # Stock PanSim throws at >= 10 locationTypesToClose in a single rule
SCHOOL_MIN_AGE = {"SOC-SCH-DAY": 3, "SOC-SCH-PRI": 6, "SOC-SCH-SEC": 14, "SOC-SCH": 3}  # PanSim SchoolAgeRestriction limit: agents >= limit stay home
LOCTYPE_TO_NPI = {
    5: "SOC-RST",
    6: "SOC-ENT",
    7: "SOC-SHP",
    8: "SOC-SHP",
    9: "SOC-REL",
    22: "SOC-VIS",
    44: "SOC-SCH-HE",
    4: "SOC-WRK-CLS",
    13: "SOC-WRK-CLS",
    17: "SOC-GYM",  # proposed type; 15 is PanSim's tourist/commuter box
    16: "SOC-ACC",
    3: "SOC-SCH",
    33: "SOC-SCH",
}

REPORT_COLUMNS = ["record_id", "npi_id", "start", "end", "decision", "reason", "rule_kind", "note"]


@dataclass
class ExportOptions:
    day0: str
    country: str
    target: str = "stock"  # "stock" (legacy rules) or "typed" (typed rules); "patched" is superseded and rejected
    sources: str = "auto"  # auto | rmd | oxcgrt | pansim
    horizon_end: str = DEFAULT_HORIZON_END
    partial_policy: str = "skip"  # skip | full
    params: dict[str, Any] = field(default_factory=dict)  # calibrated parameters per npi_id, see examples/calibration_params.example.json
    gym_fallback_type: int | None = None  # e.g. 8 to close gyms together with shops in stock PanSim
    school_min_age: dict[str, int] = field(default_factory=lambda: dict(SCHOOL_MIN_AGE))
    regional: bool = False  # typed target: export sub-national records with a region scope (PanSim needs --regions)


def _d(s: str) -> pd.Timestamp:
    return pd.Timestamp(s)


def _load(rec: dict[str, Any], key: str) -> Any:
    v = rec.get(key)
    if is_missing(v):
        return None
    if isinstance(v, str):
        try:
            return json.loads(v)
        except Exception:
            return None
    return v


def _rule(name: str, start: str, end: str, day0: str, param: str | float | int = "0", types: list[int] | tuple[int, ...] = ()) -> dict[str, Any]:
    s = int((_d(start) - _d(day0)).days)
    n = int((_d(end) - _d(start)).days + 1)
    return {
        "name": name,
        "conditionType": "afterDays",
        "threshold": s,
        "threshold2": s,
        "openAfter": n,
        "closeAfter": -1,
        "parameter": param,
        "locationTypesToClose": [int(t) for t in types],
    }


SUPERSEDED_TARGET = (
    "target 'patched' is superseded: the PanSim NPI extension patch was replaced by typed rules in PanSim "
    "(docs/INTERVENTIONS.md), and PanSim reads the patch's rule names (Capacity, Teleworking, ...) as generic closures. "
    "Use target 'typed'."
)


def export(records: pd.DataFrame, opt: ExportOptions) -> tuple[dict[str, list[dict[str, Any]]], pd.DataFrame]:
    """Return (rules, report). `records` is the standard-record table (npi_standard_records.csv)."""
    if opt.target == "patched":
        raise ValueError(SUPERSEDED_TARGET)
    if opt.target not in ("stock", "typed"):
        raise ValueError(f"unknown target '{opt.target}' (stock or typed)")
    if opt.target == "typed":
        return export_typed(records, opt)
    emap = cfg_csv("pansim_export_map.csv").set_index("npi_id")
    df = records[records["country"] == opt.country].copy()
    src = opt.sources
    if src == "auto":
        src = "rmd" if (df["granularity"] == "event").any() else "oxcgrt"
    gran = {"rmd": "event", "oxcgrt": "ordinal level interval", "pansim": "model_input"}[src]
    df = df[df["granularity"] == gran]
    horizon = opt.horizon_end
    report: list[dict[str, Any]] = []
    closures: list[dict[str, Any]] = []
    school: list[dict[str, Any]] = []
    curfews: list[dict[str, Any]] = []
    singles: list[tuple[dict[str, Any], dict[str, Any], str]] = []

    def log(rec: dict[str, Any], decision: str, reason: str = "", kind: str = "", note: str = "") -> None:
        report.append(
            dict(
                record_id=rec["record_id"],
                npi_id=rec["npi_id"],
                start="" if is_missing(rec.get("start")) else rec["start"],
                end="" if is_missing(rec.get("end")) else rec["end"],
                decision=decision,
                reason=reason,
                rule_kind=kind,
                note=note,
            )
        )

    for rec in df.sort_values(["start", "record_id"]).to_dict("records"):
        npi = str(rec["npi_id"])
        if npi not in emap.index:
            log(rec, "skipped", "record-only measure (no PanSim mechanism: grade E/X or unmapped)")
            continue
        e = emap.loc[npi]
        kind, avail = str(e["rule_kind"]), str(e["availability"])
        regimes = _load(rec, "regimes_json") or []
        params = _load(rec, "pansim_params_json") or {}
        if rec.get("enforcement") == "voluntary":
            log(rec, "skipped", "voluntary / recommended: no PanSim parameter (adherence factor is spec-only)", kind)
            continue
        geo_lvl = "" if is_missing(rec.get("geo_nuts_level")) else str(rec.get("geo_nuts_level"))
        if geo_lvl not in ("0", "") and src != "pansim":
            log(
                rec,
                "skipped",
                f"sub-national scope ({rec.get('geo_code', '')}): PanSim rules are global (region scope is spec-only)",
                kind,
            )
            continue
        if kind == "unsupported":
            log(rec, "skipped", f"no mechanism ({avail}): {e['note']}", kind)
            continue
        if avail in ("typed", "typed+inputs") and opt.target == "stock":
            if not (npi == "SOC-GYM" and opt.gym_fallback_type is not None):
                log(rec, "skipped", f"requires PanSim with typed rules (--target typed): {e['note']}", kind)
                continue
        ox_flag = rec.get("ox_flag")
        if (
            not is_missing(ox_flag)
            and str(ox_flag) in ("0", "0.0")
            and rec.get("granularity") == "ordinal level interval"
            and kind in ("closure", "school_age", "curfew", "stay_home_age")
        ):
            log(
                rec,
                "skipped",
                "OxCGRT flag 0: measure targeted to some regions or groups; the data do not say which",
                kind,
            )
            continue
        raw_start = "" if is_missing(rec.get("start")) else str(rec["start"])
        raw_end = "" if is_missing(rec.get("end")) else str(rec["end"])
        if not raw_start:
            log(rec, "skipped", "no start date", kind)
            continue
        start = max(raw_start, opt.day0)
        end = min(raw_end or horizon, horizon)
        if end < opt.day0:
            log(rec, "skipped", "ends before simulation day 0", kind)
            continue
        clipped = "clipped to day0/horizon" if (start != raw_start or end != (raw_end or horizon)) else ""
        partial = ("" if is_missing(rec.get("implementation")) else str(rec.get("implementation"))) == "Partial"
        if partial and opt.partial_policy == "skip" and kind in ("closure", "school_age", "curfew"):
            fam = ("" if is_missing(rec.get("partial_kind")) else str(rec.get("partial_kind"))) or "unspecified"
            if kind == "curfew" and any(x.get("restricted_hours_from") for x in regimes):
                pass  # curfew hours are exactly the typed partial restriction we can represent
            else:
                log(rec, "skipped", f"partial implementation, typed sub-restriction not representable: {fam}", kind)
                continue

        if kind == "closure":
            types = params.get("location_types") or [int(t) for t in str(e["location_types"]).split(",") if t]
            if npi == "SOC-GYM" and opt.target == "stock" and opt.gym_fallback_type is not None:
                types = [opt.gym_fallback_type]
            closures.append(dict(start=start, end=end, types=types, rec=rec, note=clipped))
        elif kind == "school_age":
            age = params.get("age_limit")
            if age is None and npi == "SOC-SCH":  # level unspecified (OxCGRT C1M): only 'all levels' or extracted levels are usable
                lv = {lvl for x in regimes for lvl in (x.get("education_levels") or [])}
                ages = [
                    opt.school_min_age[
                        {"daycare": "SOC-SCH-DAY", "primary": "SOC-SCH-PRI", "secondary": "SOC-SCH-SEC", "all": "SOC-SCH"}[lvl]
                    ]
                    for lvl in lv
                    if lvl in ("daycare", "primary", "secondary", "all")
                ]
                ox_lvl = "" if is_missing(rec.get("ox_level")) else str(rec.get("ox_level"))
                if ox_lvl in ("3", "3.0"):
                    age = opt.school_min_age["SOC-SCH"]
                elif ages:
                    age = min(ages)
                else:
                    log(
                        rec,
                        "skipped",
                        "school level unspecified (OxCGRT level 1-2): take the closed levels from RMD or notes",
                        kind,
                    )
                    continue
            if age is None:
                age = opt.school_min_age.get(npi)
            if age is None:
                log(rec, "skipped", f"no school age limit configured for {npi}", kind)
                continue
            school.append(dict(start=start, end=end, age=int(age), rec=rec))
        elif kind == "curfew":
            if params.get("curfew"):
                curfews.append(dict(start=start, end=end, win=params["curfew"], rec=rec, midnight=False))
                continue
            allsegs = [x for x in regimes if x.get("restricted_hours_from") and x.get("restricted_hours_until")]
            segs = sorted(
                [x for x in allsegs if x.get("age_min") is None and x.get("age_max") is None and not x.get("risk_group")],
                key=lambda x: x.get("date_from") or "",
            )
            if allsegs and not segs:
                log(
                    rec,
                    "skipped",
                    "curfew targeted at an age or risk group (e.g. 65+): needs an age-targeted curfew mechanism",
                    kind,
                )
                continue
            if not segs:
                log(
                    rec,
                    "skipped",
                    "no curfew hours extracted (general stay-at-home: needs ReduceMovement fraction)",
                    kind,
                )
                continue
            for i, x in enumerate(segs):
                s_ = max(x.get("date_from") or start, start)
                e_ = end
                if i + 1 < len(segs) and segs[i + 1].get("date_from"):
                    e_ = min(end, (_d(segs[i + 1]["date_from"]) - pd.Timedelta(days=1)).strftime("%Y-%m-%d"))
                if e_ < s_:
                    continue
                f, u = str(x["restricted_hours_from"]), str(x["restricted_hours_until"])
                midnight = f < u  # window inside one calendar day (e.g. 00:00-05:00)
                curfews.append(dict(start=s_, end=e_, win=f"{f[:2]}{f[3:]}-{u[:2]}{u[3:]}", rec=rec, midnight=midnight))
        elif kind == "holiday":
            p_hol = params.get("parameter")
            singles.append((_rule("HolidayMode", start, end, opt.day0, "1" if p_hol is None else str(p_hol)), rec, ""))
        elif kind in ("reduce_movement", "testing", "masks", "quarantine_policy", "expose_mutation"):
            p = params.get("parameter")
            if p is None:
                p = opt.params.get(npi, {}).get("parameter")
            variant = params.get("variant", opt.params.get(npi, {}).get("variant"))
            if kind == "expose_mutation" and p is not None and variant is None:
                log(rec, "skipped", "ExposeToMutation needs the variant index (threshold2): supply 'variant' in --params", kind)
                continue
            name = {
                "reduce_movement": "ReduceMovement",
                "testing": "TestingProb",
                "masks": "Masks",
                "quarantine_policy": "QuarantinePolicy",
                "expose_mutation": "ExposeToMutation",
            }[kind]
            if p is None:
                log(
                    rec,
                    "skipped",
                    f"{name} parameter is a calibration result: supply it in --params (see examples/calibration_params.example.json)",
                    kind,
                )
                continue
            # legacy rule; setting-scoped masks need --target typed
            extra = (
                "legacy Masks rule is inverted (multiplier >1 models mask REMOVAL): baseline must already include masks"
                if kind == "masks"
                else ""
            )
            r_ = _rule(
                name,
                start,
                end,
                opt.day0,
                str(p),
                params.get("location_types") or ([2] if kind == "quarantine_policy" else []),
            )
            if kind == "expose_mutation":
                r_["threshold2"] = int(variant)  # PanSim reads the variant index of ExposeToMutation from threshold2
            singles.append((r_, rec, extra))
        else:
            log(rec, "skipped", f"rule kind '{kind}' not implemented in the exporter", kind)
            continue
        # decisions for deferred kinds are logged after merge

    rules: list[dict[str, Any]] = []
    # closures: union of intervals per location type (adjacent or overlapping intervals coalesce), then types with identical
    # interval lists share one rule per interval (chunked to at most 9 types per rule to respect PanSim's limit)
    per_type: dict[int, list[list[str]]] = {}
    for c in sorted(closures, key=lambda c: c["start"]):
        for t in c["types"]:
            iv = per_type.setdefault(int(t), [])
            if iv and c["start"] <= (_d(iv[-1][1]) + pd.Timedelta(days=1)).strftime("%Y-%m-%d"):
                iv[-1][1] = max(iv[-1][1], c["end"])
            else:
                iv.append([c["start"], c["end"]])
    by_window: dict[tuple[str, str], set[int]] = {}
    for t, ivs in per_type.items():
        for s_, e_ in ivs:
            by_window.setdefault((s_, e_), set()).add(t)
    for (s_, e_), types_set in sorted(by_window.items()):
        sorted_types = sorted(types_set)
        chunks = [
            sorted_types[i : i + MAX_CLOSURE_LOCATION_TYPES]
            for i in range(0, len(sorted_types), MAX_CLOSURE_LOCATION_TYPES)
        ]
        for idx, chunk in enumerate(chunks):
            rname = f"closure_{s_}_{e_}" if len(chunks) == 1 else f"closure_{s_}_{e_}_p{idx + 1}"
            rules.append(_rule(rname, s_, e_, opt.day0, "0", chunk))
    for c in closures:
        covering = [w for w, ts in by_window.items() if set(c["types"]) & ts and w[0] <= c["start"] and c["end"] <= w[1]]
        w = covering[0] if covering else (c["start"], c["end"])
        log(
            c["rec"],
            "emitted",
            "",
            "closure",
            f"rule closure_{w[0]}_{w[1]} types {sorted(c['types'])}" + (f"; {c['note']}" if c["note"] else ""),
        )

    # school age: sweep to a non-overlapping ladder (lowest closed level wins)
    if school:
        pts = sorted(
            {s["start"] for s in school}
            | {(_d(s["end"]) + pd.Timedelta(days=1)).strftime("%Y-%m-%d") for s in school}
        )
        segs_sch: list[list[Any]] = []
        for a, b in zip(pts[:-1], pts[1:], strict=True):
            act = [
                s
                for s in school
                if s["start"] <= a and (_d(s["end"]) + pd.Timedelta(days=1)).strftime("%Y-%m-%d") >= b
            ]
            if act:
                age = min(s["age"] for s in act)
                last = (_d(b) - pd.Timedelta(days=1)).strftime("%Y-%m-%d")
                if segs_sch and segs_sch[-1][2] == age and (_d(segs_sch[-1][1]) + pd.Timedelta(days=1)).strftime("%Y-%m-%d") == a:
                    segs_sch[-1][1] = last
                else:
                    segs_sch.append([a, last, age])
        for a, b, age in segs_sch:
            rules.append(_rule("SchoolAgeRestriction", a, b, opt.day0, str(age), [3]))
        for s in school:
            log(s["rec"], "emitted", "", "school_age", f"limit {s['age']} (ladder merge: lowest closed level wins)")

    # curfews: later start wins on overlap
    cs = sorted(curfews, key=lambda c: c["start"])
    for i, c in enumerate(cs):
        e_ = c["end"]
        if i + 1 < len(cs) and cs[i + 1]["start"] <= e_:
            e_ = (_d(cs[i + 1]["start"]) - pd.Timedelta(days=1)).strftime("%Y-%m-%d")
        if e_ < c["start"]:
            continue
        if c["midnight"] and opt.target == "stock":
            log(
                c["rec"],
                "skipped",
                f"curfew window {c['win']} lies inside one calendar day: legacy PanSim curfews confine agents all day (--target typed supports it)",
                "curfew",
            )
            continue
        rules.append(_rule("Curfew", c["start"], e_, opt.day0, c["win"]))
        log(
            c["rec"],
            "emitted",
            "",
            "curfew",
            f"window {c['win']}",
        )

    single_keys = [json.dumps(r, sort_keys=True) for r, _, _ in singles]
    key_counts = Counter(single_keys)
    seen: set[str] = set()
    for (r, rec, note), key in zip(singles, single_keys, strict=True):
        if key not in seen:
            rules.append(r)
            seen.add(key)
        dedup_note = "" if key_counts[key] == 1 else "; identical rule from several records written once"
        log(rec, "emitted", "", r["name"], note + dedup_note)

    rules.sort(key=lambda r: (r["threshold"], r["name"]))
    return {"rules": rules}, pd.DataFrame(report, columns=REPORT_COLUMNS)


# ---- typed target: PanSim typed rules (docs/INTERVENTIONS.md in PanSim) -------------------------------------------------------
# Kinds whose typed rule accepts a regional "scope", and kinds that accept "adherence".
TYPED_SCOPE_KINDS = {"closure", "curfew", "stay_home_age", "teleworking", "masks", "access_certificate", "capacity"}
TYPED_ADHERENCE_KINDS = {"curfew", "stay_home_age", "access_certificate"}
TESTING_FIELDS = ["random", "home", "work", "school", "hospital", "nursingHome"]
WORK_LOCATION_TYPE = 4
MAX_TYPED_AGE = 255  # stayHome target ages are 0-255
PANSIM_MAX_REGION_CODES = 64  # PanSim accepts at most 64 distinct region codes in "scope" members per rule file


def region_codes(rules: dict[str, list[dict[str, Any]]]) -> list[str]:
    """Distinct region codes used in the rules' scopes (PanSim needs them in its --regions file)."""
    return sorted({c for r in rules["rules"] for c in r.get("scope", {}).get("regions", [])})


def _trigger(start: str, end: str, day0: str) -> dict[str, Any]:
    return {
        "type": "dateRange",
        "startDay": int((_d(start) - _d(day0)).days),
        "durationDays": int((_d(end) - _d(start)).days + 1),
    }


def _typed(
    type_: str,
    name: str,
    start: str,
    end: str,
    day0: str,
    scope: tuple[str, ...] = (),
    adherence: float | None = None,
    **members: Any,
) -> dict[str, Any]:
    r: dict[str, Any] = {"type": type_, "name": name, "trigger": _trigger(start, end, day0)}
    r.update(members)
    if scope:
        r["scope"] = {"regions": list(scope)}
    if adherence is not None and float(adherence) < 1.0:
        r["adherence"] = float(adherence)
    return r


def _segments(regimes: list[dict[str, Any]], start: str, end: str, key_from: str, key_until: str) -> list[tuple[str, str, str, str]]:
    """Dated (start, end, from, until) segments of the regimes that give both times; a later regime ends the previous one."""
    segs = sorted(
        [x for x in regimes if x.get(key_from) and x.get(key_until) and x.get("age_min") is None and x.get("age_max") is None
         and not x.get("risk_group")],
        key=lambda x: x.get("date_from") or "",
    )
    out: list[tuple[str, str, str, str]] = []
    for i, x in enumerate(segs):
        s_ = max(x.get("date_from") or start, start)
        e_ = end
        if i + 1 < len(segs) and segs[i + 1].get("date_from"):
            e_ = min(end, (_d(segs[i + 1]["date_from"]) - pd.Timedelta(days=1)).strftime("%Y-%m-%d"))
        if e_ >= s_:
            out.append((s_, e_, str(x[key_from]), str(x[key_until])))
    return out


def export_typed(records: pd.DataFrame, opt: ExportOptions) -> tuple[dict[str, list[dict[str, Any]]], pd.DataFrame]:
    """Typed-rule export (target 'typed'). Same record selection and report as the stock export, but each kind becomes the
    typed rule that represents it, so partial measures (capacity, opening hours, certificates), age-targeted stay-home,
    teleworking and, with ``opt.regional``, sub-national records can be exported."""
    emap = cfg_csv("pansim_export_map.csv").set_index("npi_id")
    df = records[records["country"] == opt.country].copy()
    src = opt.sources
    if src == "auto":
        src = "rmd" if (df["granularity"] == "event").any() else "oxcgrt"
    gran = {"rmd": "event", "oxcgrt": "ordinal level interval", "pansim": "model_input"}[src]
    df = df[df["granularity"] == gran]
    horizon = opt.horizon_end
    report: list[dict[str, Any]] = []
    closures: list[dict[str, Any]] = []
    school: list[dict[str, Any]] = []
    curfews: list[dict[str, Any]] = []
    singles: list[tuple[dict[str, Any], dict[str, Any], str]] = []

    def log(rec: dict[str, Any], decision: str, reason: str = "", kind: str = "", note: str = "") -> None:
        report.append(
            dict(
                record_id=rec["record_id"],
                npi_id=rec["npi_id"],
                start="" if is_missing(rec.get("start")) else rec["start"],
                end="" if is_missing(rec.get("end")) else rec["end"],
                decision=decision,
                reason=reason,
                rule_kind=kind,
                note=note,
            )
        )

    for rec in df.sort_values(["start", "record_id"]).to_dict("records"):
        npi = str(rec["npi_id"])
        if npi not in emap.index:
            log(rec, "skipped", "record-only measure (no PanSim mechanism: grade E/X or unmapped)")
            continue
        e = emap.loc[npi]
        kind, avail = str(e["rule_kind"]), str(e["availability"])
        regimes = _load(rec, "regimes_json") or []
        params = _load(rec, "pansim_params_json") or {}
        uparams = opt.params.get(npi, {})
        adherence = params.get("adherence", uparams.get("adherence"))
        if kind == "unsupported":
            log(rec, "skipped", f"no mechanism ({avail}): {e['note']}", kind)
            continue
        if rec.get("enforcement") == "voluntary":
            if adherence is None or kind not in TYPED_ADHERENCE_KINDS:
                log(
                    rec,
                    "skipped",
                    "voluntary / recommended: export needs an adherence share in --params "
                    "(typed curfew, stayHome and accessCertificate rules take one)",
                    kind,
                )
                continue
        if adherence is not None and kind not in TYPED_ADHERENCE_KINDS:
            adherence = None  # only curfew, stayHome and accessCertificate rules take an adherence share
        scope: tuple[str, ...] = ()
        geo_lvl = "" if is_missing(rec.get("geo_nuts_level")) else str(rec.get("geo_nuts_level"))
        if geo_lvl not in ("0", "") and src != "pansim":
            codes = tuple(c for c in str(rec.get("geo_code", "")).split(";") if c)
            if not opt.regional:
                log(
                    rec,
                    "skipped",
                    f"sub-national scope ({rec.get('geo_code', '')}): use --regional to export it with a region scope",
                    kind,
                )
                continue
            if kind not in TYPED_SCOPE_KINDS:
                log(rec, "skipped", f"sub-national scope ({rec.get('geo_code', '')}): PanSim has no regional '{kind}' (global state)", kind)
                continue
            if not codes:
                log(rec, "skipped", "sub-national record without a region code", kind)
                continue
            scope = codes
        ox_flag = rec.get("ox_flag")
        if (
            not is_missing(ox_flag)
            and str(ox_flag) in ("0", "0.0")
            and rec.get("granularity") == "ordinal level interval"
            and kind in ("closure", "school_age", "curfew", "stay_home_age")
        ):
            log(rec, "skipped", "OxCGRT flag 0: measure targeted to some regions or groups; the data do not say which", kind)
            continue
        raw_start = "" if is_missing(rec.get("start")) else str(rec["start"])
        raw_end = "" if is_missing(rec.get("end")) else str(rec["end"])
        if not raw_start:
            log(rec, "skipped", "no start date", kind)
            continue
        start = max(raw_start, opt.day0)
        end = min(raw_end or horizon, horizon)
        if end < opt.day0:
            log(rec, "skipped", "ends before simulation day 0", kind)
            continue
        clipped = "clipped to day0/horizon" if (start != raw_start or end != (raw_end or horizon)) else ""
        notes = [n for n in (clipped, f"region scope {';'.join(scope)} (PanSim needs --regions)" if scope else "") if n]
        partial = ("" if is_missing(rec.get("implementation")) else str(rec.get("implementation"))) == "Partial"
        inputs_note = f"needs inputs: {e['note']}" if avail == "typed+inputs" else ""

        def emit(
            rule: dict[str, Any], note: str = "", rec: dict[str, Any] = rec, inputs_note: str = inputs_note, notes: list[str] = notes
        ) -> None:
            singles.append((rule, rec, "; ".join(n for n in [note, inputs_note, *notes] if n)))

        if kind == "closure":
            types = params.get("location_types") or [int(t) for t in str(e["location_types"]).split(",") if t]
            if npi == "SOC-GYM" and opt.gym_fallback_type is not None:
                types = [opt.gym_fallback_type]
            if partial:
                # A partial closure is the set of its typed sub-restrictions; each representable one becomes a rule.
                made = []
                cap = [x for x in regimes if x.get("capacity_percent") is not None and x.get("mode") == "open_with_limits"]
                if cap:
                    share = float(cap[0]["capacity_percent"]) / 100.0
                    if 0.0 < share <= 1.0:
                        emit(_typed("capacityLimit", f"{npi} capacity", start, end, opt.day0, scope, None, locationTypes=types, share=share),
                             "capacity share of normal occupancy")
                        made.append("capacity")
                for s_, e_, f, u in _segments(regimes, start, end, "restricted_hours_from", "restricted_hours_until"):
                    if f != u:
                        emit(_typed("openingHours", f"{npi} closed {f}-{u}", s_, e_, opt.day0, scope, None, locationTypes=types,
                                    closedFrom=f, closedUntil=u), "closing hours")
                        made.append("opening hours")
                conds = {c for x in regimes for c in (x.get("access_condition") or [])}
                if conds & {"vaccination_certificate", "recovery_certificate"}:
                    req = "vaccinatedOrRecovered" if "recovery_certificate" in conds else "vaccinated"
                    emit(_typed("accessCertificate", f"{npi} certificate", start, end, opt.day0, scope, adherence, locationTypes=types,
                                requires=req), "access by certificate only")
                    made.append("certificate")
                if made:
                    continue
                if opt.partial_policy == "skip":
                    fam = ("" if is_missing(rec.get("partial_kind")) else str(rec.get("partial_kind"))) or "unspecified"
                    log(rec, "skipped", f"partial implementation, typed sub-restriction not representable: {fam}", kind)
                    continue
            closures.append(dict(start=start, end=end, types=types, rec=rec, scope=scope, note="; ".join(n for n in [inputs_note, *notes] if n)))
        elif kind == "capacity":
            types = params.get("location_types") or uparams.get("location_types") or [int(t) for t in str(e["location_types"]).split(",") if t]
            cap = [x for x in regimes if x.get("capacity_percent") is not None]
            if not cap or not types:
                log(rec, "skipped", "capacity limit needs a capacity percentage and location types (--params location_types)", kind)
                continue
            share = float(cap[0]["capacity_percent"]) / 100.0
            if not 0.0 < share <= 1.0:
                log(rec, "skipped", f"capacity share {share:g} outside (0, 1]", kind)
                continue
            emit(_typed("capacityLimit", f"{npi} capacity", start, end, opt.day0, scope, None, locationTypes=types, share=share))
        elif kind == "school_age":
            age = params.get("age_limit")
            if age is None and npi == "SOC-SCH":
                lv = {lvl for x in regimes for lvl in (x.get("education_levels") or [])}
                ages = [
                    opt.school_min_age[{"daycare": "SOC-SCH-DAY", "primary": "SOC-SCH-PRI", "secondary": "SOC-SCH-SEC", "all": "SOC-SCH"}[lvl]]
                    for lvl in lv
                    if lvl in ("daycare", "primary", "secondary", "all")
                ]
                ox_lvl = "" if is_missing(rec.get("ox_level")) else str(rec.get("ox_level"))
                if ox_lvl in ("3", "3.0"):
                    age = opt.school_min_age["SOC-SCH"]
                elif ages:
                    age = min(ages)
                else:
                    log(rec, "skipped", "school level unspecified (OxCGRT level 1-2): take the closed levels from RMD or notes", kind)
                    continue
            if age is None:
                age = opt.school_min_age.get(npi)
            if age is None:
                log(rec, "skipped", f"no school age limit configured for {npi}", kind)
                continue
            school.append(dict(start=start, end=end, age=int(age), rec=rec))
        elif kind == "curfew":
            if params.get("curfew"):
                win = str(params["curfew"])
                curfews.append(dict(start=start, end=end, f=f"{win[0:2]}:{win[2:4]}", u=f"{win[5:7]}:{win[7:9]}", rec=rec, scope=scope,
                                    adherence=adherence, notes=notes))
                continue
            allsegs = [x for x in regimes if x.get("restricted_hours_from") and x.get("restricted_hours_until")]
            segs = _segments(regimes, start, end, "restricted_hours_from", "restricted_hours_until")
            if allsegs and not segs:
                log(rec, "skipped", "curfew targeted at an age or risk group (e.g. 65+): PanSim has no age-targeted curfew window", kind)
                continue
            if not segs:
                log(rec, "skipped", "no curfew hours extracted (general stay-at-home: needs ReduceMovement fraction)", kind)
                continue
            for s_, e_, f, u in segs:
                if f == u:
                    continue
                curfews.append(dict(start=s_, end=e_, f=f, u=u, rec=rec, scope=scope, adherence=adherence, notes=notes))
        elif kind == "holiday":
            emit(_typed("holidayMode", "holiday", start, end, opt.day0))
        elif kind in ("reduce_movement", "testing", "masks", "quarantine_policy", "expose_mutation"):
            p = params.get("parameter", uparams.get("parameter"))
            label = {"reduce_movement": "reduceMovement", "testing": "testingProbabilities", "masks": "masks",
                     "quarantine_policy": "quarantinePolicy", "expose_mutation": "seedVariant"}[kind]
            if p is None:
                log(rec, "skipped", f"{label} parameter is a calibration result: supply it in --params (see examples/calibration_params.example.json)", kind)
                continue
            if kind == "reduce_movement":
                emit(_typed("reduceMovement", "reduce movement", start, end, opt.day0, fraction=float(p)))
            elif kind == "testing":
                values = [float(v) for v in str(p).split(",")]
                if len(values) != len(TESTING_FIELDS):
                    log(rec, "skipped", f"testing probabilities need {len(TESTING_FIELDS)} values ({', '.join(TESTING_FIELDS)}), got {len(values)}", kind)
                    continue
                probs: dict[str, Any] = dict(zip(TESTING_FIELDS, values, strict=True))
                emit(_typed("testingProbabilities", "testing", start, end, opt.day0, **probs), "reverts to --testingProbabilities when it ends")
            elif kind == "quarantine_policy":
                emit(_typed("quarantinePolicy", "quarantine policy", start, end, opt.day0, level=int(float(p))),
                     "reverts to --quarantinePolicy when it ends")
            elif kind == "expose_mutation":
                variant = params.get("variant", uparams.get("variant"))
                if variant is None:
                    log(rec, "skipped", "seedVariant needs the variant index: supply 'variant' in --params", kind)
                    continue
                emit(_typed("seedVariant", f"seed variant {int(variant)}", start, end, opt.day0, fraction=float(p), variant=int(variant)))
            else:  # masks
                mult = float(p)
                mtypes = params.get("location_types") or uparams.get("location_types")
                if mtypes:
                    if not 0.0 < mult <= 1.0:
                        log(rec, "skipped", "masks multiplier must be in (0, 1] (a multiplier above 1 is the legacy inverted rule: give no location_types)", kind)
                        continue
                    emit(_typed("masks", "masks", start, end, opt.day0, scope, None, multiplier=mult, locationTypes=mtypes),
                         "setting-scoped masks; the baseline must be calibrated without masks")
                elif scope:
                    log(rec, "skipped", "regional masks need location_types in --params (the legacy masks rule is national)", kind)
                    continue
                else:
                    emit(_typed("masksLegacy", "masks (legacy)", start, end, opt.day0, multiplier=mult),
                         "legacy masks rule: multiplier >1 models mask REMOVAL against a baseline calibrated with masks")
        elif kind == "teleworking":
            share = uparams.get("share")
            onsite = [x["capacity_percent"] for x in regimes if x.get("capacity_percent") is not None]
            if share is None and onsite:
                share = 1.0 - float(onsite[0]) / 100.0
            if share is None:
                log(rec, "skipped", "no teleworking share (supply in --params or extract on-site share)", kind)
                continue
            emit(_typed("teleworking", "teleworking", start, end, opt.day0, scope, None, share=float(share)),
                 "workers of essential workplaces exempt")
        elif kind == "stay_home_age":
            rmd_l3 = "" if is_missing(rec.get("rmd_l3")) else str(rec.get("rmd_l3"))
            if "Protected hours" in rmd_l3 or any(x.get("reserved_hours_from") for x in regimes):
                log(rec, "skipped", "reserved opening hours for older people: not a stay-home (PanSim has no reserved hours)", kind)
                continue
            target: dict[str, Any] = {}
            ranges = [(x.get("age_min"), x.get("age_max")) for x in regimes if x.get("age_min") is not None or x.get("age_max") is not None]
            if ranges:
                lo, hi = ranges[0]
                if lo is not None and int(lo) > 0:
                    target["ageMin"] = min(int(lo), MAX_TYPED_AGE)
                if hi is not None and int(hi) < MAX_TYPED_AGE:
                    target["ageMax"] = int(hi)
            preconditions = params.get("preconditions", uparams.get("preconditions"))
            if any(x.get("risk_group") for x in regimes) and preconditions:
                target["preconditions"] = [int(p_) for p_ in preconditions]
            if not target:
                log(rec, "skipped", "no age range extracted (risk groups need precondition ids in --params 'preconditions')", kind)
                continue
            allow = params.get("allow_location_types", uparams.get("allow_location_types", []))
            emit(_typed("stayHome", f"stay home {npi}", start, end, opt.day0, scope, adherence, target=target,
                        allowLocationTypes=[int(t) for t in allow]),
                 "allowed location types from --params 'allow_location_types'" if allow else "no trips except home (set allow_location_types)")
        elif kind == "access_certificate":
            conds = {c for x in regimes for c in (x.get("access_condition") or [])}
            if not conds & {"vaccination_certificate", "recovery_certificate"}:
                log(rec, "skipped", "only vaccination/recovery certificates are modelled (negative-test access is not)", kind)
                continue
            types = uparams.get("location_types") or [int(t) for t in str(e["location_types"]).split(",") if t]
            req = "vaccinatedOrRecovered" if "recovery_certificate" in conds else "vaccinated"
            emit(_typed("accessCertificate", "access certificate", start, end, opt.day0, scope, adherence, locationTypes=types, requires=req),
                 "no certificate expiry")
        else:
            log(rec, "skipped", f"rule kind '{kind}' not implemented in the exporter", kind)
            continue

    rules: list[dict[str, Any]] = []
    # closures: per region scope, union of intervals per location type; types with identical windows share one rule
    by_scope: dict[tuple[str, ...], list[dict[str, Any]]] = {}
    for c in closures:
        by_scope.setdefault(c["scope"], []).append(c)
    for scope_key, group in sorted(by_scope.items()):
        per_type: dict[int, list[list[str]]] = {}
        for c in sorted(group, key=lambda c: c["start"]):
            for t in c["types"]:
                iv = per_type.setdefault(int(t), [])
                if iv and c["start"] <= (_d(iv[-1][1]) + pd.Timedelta(days=1)).strftime("%Y-%m-%d"):
                    iv[-1][1] = max(iv[-1][1], c["end"])
                else:
                    iv.append([c["start"], c["end"]])
        by_window: dict[tuple[str, str], set[int]] = {}
        for t, ivs in per_type.items():
            for s_, e_ in ivs:
                by_window.setdefault((s_, e_), set()).add(t)
        suffix = f"_{'+'.join(scope_key)}" if scope_key else ""
        for (s_, e_), types_set in sorted(by_window.items()):
            types_sorted = sorted(types_set)
            members: dict[str, Any] = {"locationTypes": types_sorted}
            if WORK_LOCATION_TYPE in types_sorted:
                members["enforceForWorkers"] = True
            rules.append(_typed("closeLocations", f"closure_{s_}_{e_}{suffix}", s_, e_, opt.day0, scope_key, None, **members))
        for c in group:
            covering = [w for w, ts in by_window.items() if set(c["types"]) & ts and w[0] <= c["start"] and c["end"] <= w[1]]
            w = covering[0] if covering else (c["start"], c["end"])
            extra = "; workers of non-essential workplaces stay home (needs essential flags)" if WORK_LOCATION_TYPE in c["types"] else ""
            log(c["rec"], "emitted", "", "closeLocations",
                f"rule closure_{w[0]}_{w[1]}{suffix} types {sorted(c['types'])}{extra}" + (f"; {c['note']}" if c["note"] else ""))

    # school age: non-overlapping ladder (lowest closed level wins), as for the stock target
    if school:
        pts = sorted({s["start"] for s in school} | {(_d(s["end"]) + pd.Timedelta(days=1)).strftime("%Y-%m-%d") for s in school})
        ladder: list[list[Any]] = []
        for a, b in zip(pts[:-1], pts[1:], strict=True):
            act = [s for s in school if s["start"] <= a and (_d(s["end"]) + pd.Timedelta(days=1)).strftime("%Y-%m-%d") >= b]
            if act:
                age = min(s["age"] for s in act)
                last = (_d(b) - pd.Timedelta(days=1)).strftime("%Y-%m-%d")
                if ladder and ladder[-1][2] == age and (_d(ladder[-1][1]) + pd.Timedelta(days=1)).strftime("%Y-%m-%d") == a:
                    ladder[-1][1] = last
                else:
                    ladder.append([a, last, age])
        for a, b, age in ladder:
            rules.append(_typed("schoolAgeLimit", f"school age limit {age}", a, b, opt.day0, minAgeExcluded=int(age)))
        for s in school:
            log(s["rec"], "emitted", "", "schoolAgeLimit", f"limit {s['age']} (ladder merge: lowest closed level wins)")

    # curfews: per region scope, a later start ends the previous curfew (PanSim applies the active curfew listed last)
    by_scope_c: dict[tuple[str, ...], list[dict[str, Any]]] = {}
    for c in curfews:
        by_scope_c.setdefault(c["scope"], []).append(c)
    for scope_key, group in sorted(by_scope_c.items()):
        cs = sorted(group, key=lambda c: c["start"])
        for i, c in enumerate(cs):
            e_ = c["end"]
            if i + 1 < len(cs) and cs[i + 1]["start"] <= e_:
                e_ = (_d(cs[i + 1]["start"]) - pd.Timedelta(days=1)).strftime("%Y-%m-%d")
            if e_ < c["start"]:
                log(c["rec"], "skipped", "curfew superseded by a later one starting the same day", "curfew")
                continue
            suffix = f" {'+'.join(scope_key)}" if scope_key else ""
            rules.append(_typed("curfew", f"curfew {c['f']}-{c['u']}{suffix}", c["start"], e_, opt.day0, scope_key, c["adherence"],
                                **{"from": c["f"], "until": c["u"]}))
            log(c["rec"], "emitted", "", "curfew", "; ".join([f"window {c['f']}-{c['u']}", *c["notes"]]))

    single_keys = [json.dumps(r, sort_keys=True) for r, _, _ in singles]
    key_counts = Counter(single_keys)
    seen: set[str] = set()
    for (r, rec, note), key in zip(singles, single_keys, strict=True):
        if key not in seen:
            rules.append(r)
            seen.add(key)
        dedup_note = "" if key_counts[key] == 1 else "; identical rule from several records written once"
        log(rec, "emitted", "", r["type"], note + dedup_note)

    rules.sort(key=lambda r: (r["trigger"]["startDay"], r["type"], r["name"]))
    return {"rules": rules}, pd.DataFrame(report, columns=REPORT_COLUMNS)


# ---- reverse direction: PanSim rule table -> standard records ---------------------------------------------------------------
_CURFEW_RE = re.compile(r"^(\d{4})-(\d{4})$")


def pansim_rules_to_records(rules: pd.DataFrame, country: str) -> pd.DataFrame:
    """Express a PanSim rule file as standard records (granularity 'model_input'), keeping the exact parameters.

    Generic closures are split by location type (a rule listing [6,22] becomes ENT and VIS records with the same dates).
    """
    cat = cfg_csv("npi_catalogue.csv").set_index("npi_id")
    rows: list[dict[str, Any]] = []

    def add(rule: Any, npi: str, params: dict[str, Any], label_extra: str = "") -> None:
        c = cat.loc[npi]
        rows.append(
            dict(
                record_id=f"{country}-PS{int(rule.rule_no) + 1:02d}-{npi}",
                npi_id=npi,
                label=str(c["label"]) + label_extra,
                who_l2=str(c.get("who_l2", "")),
                country=country,
                granularity="model_input",
                source_dataset="PanSim closure rule file",
                source_url="",
                start="" if is_missing(rule.start) else str(rule.start),
                end="" if is_missing(rule.end) else str(rule.end),
                status="as encoded in PanSim file (not verified against law)",
                enforcement="model_input",
                implementation="",
                target_group="",
                partial_kind="",
                partial_unspecified=False,
                geo_level="National",
                nuts0=country,
                geo_code=country,
                geo_scheme="NUTS2021",
                geo_nuts_level="0",
                pansim_grade=str(c["grade_code"]),
                mechanism_status=str(c["v1_mechanism_status"]),
                regimes_json="[]",
                pansim_params_json=json.dumps(params),
            )
        )

    for rule in rules.itertuples():
        n, p = str(rule.name), str(rule.parameter)
        types = [int(t) for t in str(rule.location_types).split(",") if t]
        if n == "Curfew":
            m = _CURFEW_RE.match(p.strip())
            if m:
                f, u = m.group(1), m.group(2)
                add(rule, "SOC-CUR", {"curfew": f"{f}-{u}"})
                rows[-1]["regimes_json"] = json.dumps(
                    [
                        {
                            "mode": "closed",
                            "restricted_hours_from": f"{f[:2]}:{f[2:]}",
                            "restricted_hours_until": f"{u[:2]}:{u[2:]}",
                        }
                    ]
                )
            else:
                add(rule, "SOC-CUR", {"curfew": p})
        elif n == "HolidayMode":
            add(rule, "SOC-HOL", {"parameter": p})
        elif n == "SchoolAgeRestriction":
            age = int(float(p))
            add(rule, "SOC-SCH-SEC" if age >= 14 else ("SOC-SCH-PRI" if age >= 6 else "SOC-SCH"), {"age_limit": age})
        elif n == "Masks":
            add(rule, "PPM-MSK", {"parameter": p}, " (legacy inverted rule)")
        elif n == "ReduceMovement":
            add(rule, "SOC-STH", {"parameter": p})
        elif n == "TestingProb":
            add(rule, "ACF-TST", {"parameter": p})
        elif n == "QuarantinePolicy":
            add(rule, "ACF-QUA", {"parameter": p, "location_types": types})
        elif n == "ExposeToMutation":
            variant = rule.threshold2
            params: dict[str, Any] = {"parameter": p, "location_types": types}
            if not is_missing(variant):
                params["variant"] = int(float(variant))  # PanSim reads the variant index from threshold2
            add(rule, "SEED-VAR", params)
        elif n in ("QuarantineImmune", "LockdownNonvacc"):
            add(rule, "GEN-OTH", {"parameter": p}, f" ({n})")
        else:  # generic closure of listed types
            groups: dict[str, list[int]] = {}
            for t in types:
                groups.setdefault(LOCTYPE_TO_NPI.get(t, "GEN-OTH"), []).append(t)
            for npi, ts in groups.items():
                add(rule, npi, {"location_types": ts})
    return pd.DataFrame(rows)
