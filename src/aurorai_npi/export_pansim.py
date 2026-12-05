"""Export standard NPI records to a PanSim closure-rule JSON, and the reverse (PanSim rules -> standard records).

Rule format (include/IO/inputFormats/closuresFormat.h): {"rules":[{name, conditionType, threshold, threshold2, parameter,
closeAfter, openAfter, locationTypesToClose}]}. Stock PanSim knows 10 named rule types; any other name closes the listed
location types (at most 9 types per generic closure rule). Extended rule types (for `--target patched`) are driven by
the same `parameter` string.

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
    15: "SOC-GYM",
    16: "SOC-ACC",
    3: "SOC-SCH",
    33: "SOC-SCH",
}

REPORT_COLUMNS = ["record_id", "npi_id", "start", "end", "decision", "reason", "rule_kind", "note"]


@dataclass
class ExportOptions:
    day0: str
    country: str
    target: str = "stock"  # "stock" PanSim or "patched" (extended PanSim)
    sources: str = "auto"  # auto | rmd | oxcgrt | pansim
    horizon_end: str = DEFAULT_HORIZON_END
    partial_policy: str = "skip"  # skip | full
    params: dict[str, Any] = field(default_factory=dict)  # calibrated parameters per npi_id, see examples/calibration_params.example.json
    gym_fallback_type: int | None = None  # e.g. 8 to close gyms together with shops in stock PanSim
    school_min_age: dict[str, int] = field(default_factory=lambda: dict(SCHOOL_MIN_AGE))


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


def export(records: pd.DataFrame, opt: ExportOptions) -> tuple[dict[str, list[dict[str, Any]]], pd.DataFrame]:
    """Return (rules, report). `records` is the standard-record table (npi_standard_records.csv)."""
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
        if avail in ("patch", "patch+inputs") and opt.target == "stock":
            if not (npi == "SOC-GYM" and opt.gym_fallback_type is not None):
                log(rec, "skipped", f"requires patched PanSim: {e['note']}", kind)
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
            cap = [x for x in regimes if x.get("capacity_percent") is not None]
            if kind == "closure" and cap and opt.target == "patched":
                pass  # handled below as Capacity
            elif kind == "curfew" and any(x.get("restricted_hours_from") for x in regimes):
                pass  # curfew hours are exactly the typed partial restriction we can represent
            else:
                log(rec, "skipped", f"partial implementation, typed sub-restriction not representable: {fam}", kind)
                continue

        if kind == "closure":
            types = params.get("location_types") or [int(t) for t in str(e["location_types"]).split(",") if t]
            if npi == "SOC-GYM" and opt.target == "stock" and opt.gym_fallback_type is not None:
                types = [opt.gym_fallback_type]
            cap = [x for x in regimes if x.get("capacity_percent") is not None and x.get("mode") == "open_with_limits"]
            if partial and cap and opt.target == "patched":
                share = float(cap[0]["capacity_percent"]) / 100.0
                singles.append((_rule("Capacity", start, end, opt.day0, f"{share:g}", types), rec, "Capacity share basis (patched)"))
            else:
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
            if kind == "masks" and opt.target == "patched" and opt.params.get(npi, {}).get("location_types"):
                mult = float(p)
                if mult > 1:
                    log(
                        rec,
                        "skipped",
                        "MasksSetting multiplier must be <= 1 (legacy inverted masks need target=stock)",
                        kind,
                    )
                    continue
                singles.append(
                    (
                        _rule("MasksSetting", start, end, opt.day0, f"{mult:g}", opt.params[npi]["location_types"]),
                        rec,
                        "setting-scoped masks; baseline must be recalibrated",
                    )
                )
            else:
                extra = (
                    "legacy Masks rule is inverted (multiplier >1 models mask REMOVAL): baseline must already include masks"
                    if kind == "masks"
                    else ""
                )
                singles.append(
                    (
                        _rule(
                            name,
                            start,
                            end,
                            opt.day0,
                            str(p),
                            params.get("location_types") or ([2] if kind == "quarantine_policy" else []),
                        ),
                        rec,
                        extra,
                    )
                )
        elif kind == "teleworking":
            share = opt.params.get(npi, {}).get("share")
            onsite = [x["capacity_percent"] for x in regimes if x.get("capacity_percent") is not None]
            if share is None and onsite:
                share = 1.0 - float(onsite[0]) / 100.0
            if share is None:
                log(rec, "skipped", "no teleworking share (supply in --params or extract on-site share)", kind)
                continue
            singles.append((_rule("Teleworking", start, end, opt.day0, f"{share:g}"), rec, "no essential-sector exemption"))
        elif kind == "stay_home_age":
            rmd_l3 = "" if is_missing(rec.get("rmd_l3")) else str(rec.get("rmd_l3"))
            if "Protected hours" in rmd_l3 or any(x.get("reserved_hours_from") for x in regimes):
                log(
                    rec,
                    "skipped",
                    "reserved opening hours for older people: not a stay-home (opening-hours windows are spec-only)",
                    kind,
                )
                continue
            age_ranges = [
                (x.get("age_min"), x.get("age_max"))
                for x in regimes
                if x.get("age_min") is not None or x.get("age_max") is not None
            ]
            if not age_ranges:
                log(rec, "skipped", "no age range extracted (risk-group targeting throws in PanSim)", kind)
                continue
            lo, hi = age_ranges[0]
            lo_i = 0 if lo is None else int(lo)
            hi_i = 999 if hi is None else int(hi)
            singles.append((_rule("StayHomeAge", start, end, opt.day0, f"{lo_i}-{hi_i}"), rec, ""))
        elif kind == "access_certificate":
            conds = {c for x in regimes for c in (x.get("access_condition") or [])}
            if not conds & {"vaccination_certificate", "recovery_certificate"}:
                log(
                    rec,
                    "skipped",
                    "only vaccination/recovery certificates are modelled (negative-test access is not)",
                    kind,
                )
                continue
            types = opt.params.get(npi, {}).get("location_types") or [
                int(t) for t in str(e["location_types"]).split(",") if t
            ]
            singles.append((_rule("AccessCertificate", start, end, opt.day0, "immune", types), rec, "immune-only access; no expiry"))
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
                f"curfew window {c['win']} lies inside one calendar day: stock PanSim would confine agents all day (needs the curfew fix patch)",
                "curfew",
            )
            continue
        rules.append(_rule("Curfew", c["start"], e_, opt.day0, c["win"]))
        log(
            c["rec"],
            "emitted",
            "",
            "curfew",
            f"window {c['win']}" + ("; needs patch for midnight-start semantics" if c["midnight"] else ""),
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
            add(rule, "SEED-VAR", {"parameter": p, "location_types": types})
        elif n in ("QuarantineImmune", "LockdownNonvacc"):
            add(rule, "GEN-OTH", {"parameter": p}, f" ({n})")
        else:  # generic closure of listed types
            groups: dict[str, list[int]] = {}
            for t in types:
                groups.setdefault(LOCTYPE_TO_NPI.get(t, "GEN-OTH"), []).append(t)
            for npi, ts in groups.items():
                add(rule, npi, {"location_types": ts})
    return pd.DataFrame(rows)
