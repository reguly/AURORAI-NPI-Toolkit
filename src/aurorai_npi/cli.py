"""Command line interface: aurorai-npi <command>. See docs/PIPELINE.md."""
from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path
from typing import Any

import pandas as pd
import yaml

from . import __version__
from .common import list_schemas, load_schema
from .provenance import build_manifest, describe_file, write_manifest

RMD_URL = "https://www.ecdc.europa.eu/sites/default/files/documents/ECDC_JRC_Response_Measures_Database_01-10-2022.xlsx"
RMD_TERM_URL = "https://www.ecdc.europa.eu/sites/default/files/documents/ECDC_JRC_Response_Measures_Database_Terminology_01-10-2022.xlsx"
OX_BASE = "https://raw.githubusercontent.com/OxCGRT/covid-policy-dataset/main/data/"
PANSIM_BASE = "https://raw.githubusercontent.com/reguly/pansim/main/"
PANSIM_FILES = [
    "inputConfigFiles/closureJun6_real_later3_delta_omicronBA2_earlier8.json",
    "inputConfigFiles/locationTypes.json",
    "inputConfigFiles/closureRules.json",
    "INPUTS.md",
    "ARCHITECTURE.md",
]
ISO3 = {"HU": "HUN", "BE": "BEL", "ES": "ESP", "IT": "ITA", "TR": "TUR", "BR": "BRA"}


def _csv_list(s: str | None) -> list[str]:
    return [x.strip() for x in s.split(",") if x.strip()] if s else []


def _download(url: str, dest: str | Path, retries: int = 6) -> Path:
    import requests

    dest_p = Path(dest)
    dest_p.parent.mkdir(parents=True, exist_ok=True)
    if dest_p.exists() and dest_p.stat().st_size > 0:
        print(f"have {dest_p}")
        return dest_p
    for i in range(retries):
        r = requests.get(url, timeout=600)
        if r.status_code in (429, 502, 503):  # ECDC rate-limits (429); retry after a pause
            time.sleep(10 * (i + 1))
            continue
        r.raise_for_status()
        dest_p.write_bytes(r.content)
        print(f"downloaded {dest_p} ({len(r.content)} bytes)")
        return dest_p
    raise RuntimeError(f"giving up on {url}")


def cmd_fetch(a: argparse.Namespace) -> None:
    out = Path(a.out)
    what = set(_csv_list(a.what)) or {"rmd", "oxcgrt-compact", "pansim"}
    outputs: list[dict[str, Any]] = []
    source_ids: set[str] = set()
    if "rmd" in what:
        source_ids.add("ecdc_jrc_rmd")
        p1 = _download(RMD_URL, out / "ECDC_JRC_Response_Measures_Database_01-10-2022.xlsx")
        p2 = _download(RMD_TERM_URL, out / "ECDC_JRC_Response_Measures_Database_Terminology_01-10-2022.xlsx")
        outputs.append(describe_file("rmd_workbook", p1, is_output=True))
        outputs.append(describe_file("rmd_terminology", p2, is_output=True))
    if "oxcgrt-compact" in what:
        source_ids.add("oxcgrt")
        p = _download(OX_BASE + "OxCGRT_compact_national_v1.csv", out / "OxCGRT_compact_national_v1.csv")
        outputs.append(describe_file("oxcgrt_compact", p, is_output=True))
    if "oxcgrt-notes" in what:
        source_ids.add("oxcgrt")
        for y in (2020, 2021, 2022):
            p = _download(
                OX_BASE + f"OxCGRT_fullwithnotes_national_{y}_v1.csv",
                out / f"OxCGRT_fullwithnotes_national_{y}_v1.csv",
            )
            outputs.append(describe_file(f"oxcgrt_notes_{y}", p, is_output=True))
    if "pansim" in what:
        source_ids.add("pansim")
        for f in PANSIM_FILES:
            p = _download(PANSIM_BASE + f, out / "pansim" / Path(f).name)
            outputs.append(describe_file(f"pansim_{Path(f).name}", p, is_output=True))
    manifest = build_manifest(
        "fetch",
        inputs=[],
        outputs=outputs,
        source_ids=source_ids,
        parameters={"what": sorted(what)},
    )
    write_manifest(manifest, out / "MANIFEST.json")


def cmd_build_geography(a: argparse.Namespace) -> None:
    from .geography import build_geography

    countries = tuple(_csv_list(a.countries))
    with_jaras = "HU" in countries and not a.no_jaras
    out = build_geography(
        a.out,
        countries=countries,
        with_catalonia=not a.no_catalonia,
        with_jaras=with_jaras,
        ksh_year=a.ksh_year,
        boundaries=a.boundaries,
    )
    sids = {"eurostat_lau_nuts", "gisco_nuts"}
    outputs = [
        describe_file("nuts_2021", out / "nuts_2021.csv", is_output=True),
        describe_file("lau_hierarchy", out / "lau_hierarchy.csv", is_output=True),
    ]
    if not a.no_catalonia and "ES" in countries:
        sids.add("idescat_emex")
        if (out / "catalonia_comarca_municipality.csv").exists():
            outputs.append(
                describe_file("catalonia_comarca", out / "catalonia_comarca_municipality.csv", is_output=True)
            )
    if with_jaras and (out / "hungary_jaras_municipality.csv").exists():
        sids.add("ksh_gazetteer")
        outputs.append(describe_file("hungary_jaras", out / "hungary_jaras_municipality.csv", is_output=True))
    if a.boundaries:
        sids |= {"gisco_lau_boundaries", "gisco_nuts_boundaries"}
        outputs.append(describe_file("lau_boundaries", out / "lau_boundaries.geojson", is_output=True))
        outputs.append(describe_file("nuts3_boundaries", out / "nuts3_boundaries.geojson", is_output=True))
    manifest = build_manifest(
        "build-geography",
        inputs=[],
        outputs=outputs,
        source_ids=sids,
        parameters={
            "countries": list(countries),
            "with_catalonia": not a.no_catalonia,
            "with_jaras": with_jaras,
            "ksh_year": a.ksh_year,
            "boundaries": a.boundaries,
        },
    )
    write_manifest(manifest, out / "MANIFEST.json")
    h = pd.read_csv(out / "lau_hierarchy.csv", dtype=str, keep_default_na=False)
    for c in countries:
        hc = h[h["country"] == c]
        inter = hc["intermediate_kind"].replace("", pd.NA).dropna() if "intermediate_kind" in hc else pd.Series([], dtype=str)
        line = f"  {c}: {len(hc)} LAU"
        if len(inter):
            line += f", {hc.loc[inter.index, 'intermediate_id'].nunique()} {inter.iloc[0]} units"
        if len(hc) == 0:
            line += " (none in the Eurostat workbook; pansim-regions uses NUTS3)"
        print(line)
    print("geography tables written to", a.out)
    if a.boundaries:
        print("boundaries: (c) EuroGeographics for the administrative boundaries (non-commercial use; do not redistribute)")


def cmd_pansim_regions(a: argparse.Namespace) -> None:
    from .regions import build_pansim_regions

    res = build_pansim_regions(
        a.locations, a.country, a.crs, a.geo_dir, a.out, axis_order=a.axis_order, snap_km=a.snap_km
    )
    s = res.summary
    out = Path(a.out)
    print(
        f"{s['locations']} locations: {s['assigned_within']} inside a {s['level']} polygon, "
        f"{s['assigned_nearest']} snapped (within {s['snap_km']} km), {s['unassigned']} unassigned; "
        f"{s['units']} {s['level']} units"
    )
    if s["assigned_nearest"]:
        far = res.table[res.table["method"] == "nearest"]["distance_m"].max()
        print(f"  largest snap distance: {far:.0f} m")
    if s["unassigned"]:
        print(f"  unassigned locations are listed in {out.with_suffix('.assignment.csv')} (method 'unassigned')")
    if "hint" in s:
        print("warning:", s["hint"])
    counts = res.table[res.table["unit"] != ""].groupby("codes").size().sort_values(ascending=False)
    for codes, n in counts.head(a.show).items():
        print(f"  {n:7d}  {codes}")
    if len(counts) > a.show:
        print(f"  ... {len(counts) - a.show} more units")
    sids = {"gisco_nuts", "eurostat_lau_nuts"}
    sids.add("gisco_lau_boundaries" if s["level"] == "LAU" else "gisco_nuts_boundaries")
    if a.country == "HU":
        sids.add("ksh_gazetteer")
    if a.country == "ES":
        sids.add("idescat_emex")
    manifest = build_manifest(
        "pansim-regions",
        inputs=[describe_file("pansim_locations", Path(a.locations))],
        outputs=[
            describe_file("pansim_regions", out, is_output=True),
            describe_file("pansim_regions_assignment", out.with_suffix(".assignment.csv"), is_output=True),
        ],
        source_ids=sids,
        parameters={k: v for k, v in s.items() if k != "hint"},
    )
    write_manifest(manifest, out.with_suffix(".manifest.json"))
    print("PanSim regions file written to", out, "(run PanSim with --regions", str(out) + ")")


def _load_ox_notes(a: argparse.Namespace) -> pd.DataFrame | None:
    """OxCGRT dated notes: from fullwithnotes files (--ox-notes) or from a table written earlier (--ox-notes-csv)."""
    from .ingest import oxcgrt_dated_notes

    if getattr(a, "ox_notes_csv", None):
        return pd.read_csv(a.ox_notes_csv, keep_default_na=False)
    paths = a.ox_notes or []
    if not paths:
        return None
    df = oxcgrt_dated_notes(paths, [ISO3[c] for c in _csv_list(a.ox_countries)])
    if getattr(a, "save_ox_notes", None):
        Path(a.save_ox_notes).parent.mkdir(parents=True, exist_ok=True)
        df.to_csv(a.save_ox_notes, index=False)
    return df


def cmd_extract(a: argparse.Namespace) -> None:
    from .extract import AnthropicBackend, CacheOnly, Extractor, build_extraction_inputs, regimes_frame
    from .ingest import load_rmd

    rmd = load_rmd(a.rmd)
    recs = build_extraction_inputs(rmd, _csv_list(a.countries), _load_ox_notes(a))
    backend: Any = AnthropicBackend(a.llm_model, max_tokens=a.max_tokens) if a.llm_model else CacheOnly()
    ex = Extractor(backend, a.cache, trust_ids=a.trust_ids)
    results = ex.run(recs, max_workers=a.workers)
    failed = [r for r in results if r.get("regimes") is None]
    df = regimes_frame(recs, results)
    out_path = Path(a.out)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    df.to_csv(out_path, index=False)
    print(
        f"{len(recs)} notes -> {len(df)} regimes; {len(failed)} notes without result"
        + (" (offline mode: add --llm-model to extract them)" if failed and not a.llm_model else "")
    )
    failed_path = out_path.with_name("extraction_failed.csv")
    if failed:
        pd.DataFrame([{"id": r["id"], "error": r["error"]} for r in failed]).to_csv(failed_path, index=False)

    inputs = [describe_file("rmd", a.rmd, source_id="ecdc_jrc_rmd")]
    if getattr(a, "ox_notes_csv", None):
        inputs.append(describe_file("ox_notes_csv", a.ox_notes_csv, source_id="oxcgrt"))
    for p in getattr(a, "ox_notes", None) or []:
        inputs.append(describe_file("ox_notes", p, source_id="oxcgrt"))
    if a.cache and Path(a.cache).exists():
        inputs.append(describe_file("extraction_cache", a.cache))
    outputs = [describe_file("npi_regimes", out_path, records=len(df), is_output=True)]
    if failed:
        outputs.append(describe_file("extraction_failed", failed_path, records=len(failed), is_output=True))
    manifest = build_manifest(
        "extract",
        inputs=inputs,
        outputs=outputs,
        parameters={
            "countries": _csv_list(a.countries),
            "ox_countries": _csv_list(getattr(a, "ox_countries", "")),
            "llm_model": a.llm_model,
            "max_tokens": a.max_tokens,
            "trust_ids": bool(a.trust_ids),
        },
    )
    if not getattr(a, "_skip_manifest", False):
        write_manifest(manifest, out_path.parent / "MANIFEST.json")


def cmd_standardise(a: argparse.Namespace) -> None:
    from .geography import GeoIndex
    from .ingest import load_rmd, oxcgrt_intervals
    from .standardise import finalise, grade_summary, standardise_oxcgrt, standardise_rmd

    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    regimes = pd.read_csv(a.regimes) if a.regimes and Path(a.regimes).exists() else None
    geo = GeoIndex(a.geo_dir) if a.geo_dir and Path(a.geo_dir).exists() else None
    parts: list[pd.DataFrame] = []
    inputs: list[dict[str, Any]] = []
    outputs: list[dict[str, Any]] = []
    source_ids: set[str] = {"who_phsm_taxonomy"}

    if a.rmd:
        inputs.append(describe_file("rmd", a.rmd, source_id="ecdc_jrc_rmd"))
        parts.append(standardise_rmd(load_rmd(a.rmd), regimes, geo, _csv_list(a.countries)))
    if a.ox_compact:
        inputs.append(describe_file("ox_compact", a.ox_compact, source_id="oxcgrt"))
        comp = pd.read_csv(a.ox_compact, low_memory=False)
        iv = oxcgrt_intervals(comp, [ISO3[c] for c in _csv_list(a.ox_countries)])
        iv_path = out / "ox_level_intervals.csv"
        iv.to_csv(iv_path, index=False)
        outputs.append(describe_file("ox_level_intervals", iv_path, records=len(iv), is_output=True))
        parts.append(standardise_oxcgrt(iv, regimes))
    if a.regimes and Path(a.regimes).exists():
        inputs.append(describe_file("regimes", a.regimes))
    if geo is not None and a.geo_dir:
        gdir = Path(a.geo_dir)
        inputs.append(describe_file("nuts_2021", gdir / "nuts_2021.csv", source_id="gisco_nuts"))
        inputs.append(describe_file("lau_hierarchy", gdir / "lau_hierarchy.csv", source_id="eurostat_lau_nuts"))

    rec = finalise(pd.concat(parts, ignore_index=True)) if parts else finalise(pd.DataFrame())
    rec_path = out / "npi_standard_records.csv"
    rec.to_csv(rec_path, index=False)
    outputs.append(describe_file("npi_standard_records", rec_path, records=len(rec), is_output=True))
    if regimes is not None:
        reg_path = out / "npi_regimes.csv"
        regimes.to_csv(reg_path, index=False)
        outputs.append(describe_file("npi_regimes", reg_path, records=len(regimes), is_output=True))
    gs = grade_summary(rec)
    gs_path = out / "grade_summary.csv"
    gs.to_csv(gs_path, index=False)
    outputs.append(describe_file("grade_summary", gs_path, records=len(gs), is_output=True))

    if not getattr(a, "_skip_manifest", False):
        manifest = build_manifest(
            "standardise",
            inputs=inputs,
            outputs=outputs,
            source_ids=source_ids,
            parameters={
                "countries": _csv_list(a.countries),
                "ox_countries": _csv_list(a.ox_countries),
            },
        )
        write_manifest(manifest, out / "MANIFEST.json")
    print(f"{len(rec)} standard records -> {out}")


def cmd_export(a: argparse.Namespace) -> None:
    from .export_pansim import ExportOptions, export

    rec = pd.read_csv(a.records, dtype=str, keep_default_na=False)
    params = json.loads(Path(a.params).read_text(encoding="utf8")) if a.params else {}
    opt = ExportOptions(
        day0=a.day0,
        country=a.country,
        target=a.target,
        sources=a.sources,
        horizon_end=a.horizon_end,
        partial_policy=a.partial_policy,
        params=params,
        gym_fallback_type=a.gym_fallback_type,
        regional=bool(getattr(a, "regional", False)),
    )
    try:
        rules, rep = export(rec, opt)
    except ValueError as err:
        raise SystemExit(f"export-pansim: {err}") from err
    from .export_pansim import PANSIM_MAX_REGION_CODES, region_codes

    codes = region_codes(rules)
    if codes:
        print(f"region scope: {len(codes)} region codes; run PanSim with --regions mapping locations to them: {', '.join(codes)}")
    if len(codes) > PANSIM_MAX_REGION_CODES:
        print(
            f"WARNING: PanSim accepts at most {PANSIM_MAX_REGION_CODES} distinct region codes per rule file; this export uses "
            f"{len(codes)}. Split the records by region and export them separately.",
            file=sys.stderr,
        )
    out = Path(a.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(rules, indent=1), encoding="utf8")
    rep_path = out.with_suffix(".report.csv")
    rep.to_csv(rep_path, index=False)

    if not getattr(a, "_skip_manifest", False):
        inputs = [describe_file("npi_standard_records", a.records)]
        if a.params:
            inputs.append(describe_file("calibration_params", a.params))
        outputs = [
            describe_file("pansim_rules", out, records=len(rules["rules"]), is_output=True),
            describe_file("pansim_export_report", rep_path, records=len(rep), is_output=True),
        ]
        manifest = build_manifest(
            "export-pansim",
            inputs=inputs,
            outputs=outputs,
            source_ids={"pansim"},
            parameters={
                "country": a.country,
                "day0": a.day0,
                "target": a.target,
                "sources": a.sources,
                "horizon_end": a.horizon_end,
                "partial_policy": a.partial_policy,
                "gym_fallback_type": a.gym_fallback_type,
            },
        )
        write_manifest(manifest, out.with_suffix(".manifest.json"))
    print(f"{len(rules['rules'])} rules -> {out}; decisions: {rep['decision'].value_counts().to_dict()}")


def cmd_ingest_pansim(a: argparse.Namespace) -> None:
    from .export_pansim import pansim_rules_to_records
    from .ingest import load_pansim_rules
    from .standardise import finalise

    tab = load_pansim_rules(a.rules, a.day0)
    recs = pansim_rules_to_records(tab, a.country)
    out = Path(a.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    finalise(recs).to_csv(out, index=False)
    print(f"{len(recs)} PanSim rule records -> {out}")


def cmd_validate(a: argparse.Namespace) -> None:
    from .validate import (
        compare_to_source,
        roundtrip,
        validate_manifest,
        validate_pansim_rules,
        validate_records,
    )

    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    rc = 0
    rec: pd.DataFrame | None = None

    if a.records:
        rec = pd.read_csv(a.records, dtype=str, keep_default_na=False)
        iss = validate_records(rec)
        print(
            f"schema: {len(rec)} records, {(iss.severity == 'error').sum()} errors, "
            f"{(iss.severity == 'warning').sum()} warnings"
        )
        iss.to_csv(out / "validation_issues.csv", index=False)
        if (iss.severity == "error").any():
            rc = 1

    if a.pansim_json:
        for pj in a.pansim_json:
            payload = json.loads(Path(pj).read_text(encoding="utf8"))
            errs = validate_pansim_rules(payload)
            print(f"pansim schema ({pj}): {'ok' if not errs else f'{len(errs)} errors'}")
            for err in errs[:20]:
                print(f"  - {err}")
            if errs:
                rc = 1

    if a.manifest:
        mdata = json.loads(Path(a.manifest).read_text(encoding="utf8"))
        merrs = validate_manifest(mdata)
        print(f"manifest schema ({a.manifest}): {'ok' if not merrs else f'{len(merrs)} errors'}")
        for err in merrs[:20]:
            print(f"  - {err}")
        if merrs:
            rc = 1

    if a.pansim_records:
        if rec is None:
            raise ValueError("--pansim-records requires --records")
        cmp_ = compare_to_source(pd.read_csv(a.pansim_records, dtype=str, keep_default_na=False), rec)
        cmp_.to_csv(out / "pansim_vs_source.csv", index=False)
        print("pansim vs source:", cmp_["reading"].value_counts().to_dict())
    if a.roundtrip:
        ok, diff, _ = roundtrip(a.roundtrip, a.country, a.day0)
        diff.to_csv(out / "roundtrip_diff.csv", index=False)
        print("roundtrip:", "identical" if ok else f"{len(diff)} differing rules")
        rc = rc or (0 if ok else 1)
    sys.exit(rc)


def cmd_schema(a: argparse.Namespace) -> None:
    if a.list or not a.name:
        for name in list_schemas():
            print(name)
        return
    schema = load_schema(a.name)
    text = json.dumps(schema, indent=2, ensure_ascii=False) if a.format == "json" else yaml.safe_dump(schema, sort_keys=False, allow_unicode=True)
    if a.out:
        Path(a.out).parent.mkdir(parents=True, exist_ok=True)
        Path(a.out).write_text(text, encoding="utf8")
        print(f"wrote {a.out}")
    else:
        print(text, end="")


def cmd_run_all(a: argparse.Namespace) -> None:
    cfg = json.loads(Path(a.config).read_text(encoding="utf8"))
    base = Path(a.config).parent

    def P(x: str | None) -> str | None:
        return str((base / x).resolve()) if x else None

    out = P(cfg.get("out", "outputs/run"))
    assert out is not None
    ns = argparse.Namespace
    cmd_extract(
        ns(
            rmd=P(cfg["rmd"]),
            countries=cfg["extract_countries"],
            ox_notes=[P(x) for x in cfg.get("ox_notes", [])],
            ox_notes_csv=P(cfg.get("ox_notes_csv")),
            save_ox_notes=None,
            ox_countries=cfg.get("ox_countries", ""),
            llm_model=cfg.get("llm_model"),
            max_tokens=cfg.get("max_tokens", 1500),
            cache=P(cfg["cache"]),
            trust_ids=cfg.get("trust_ids", False),
            workers=cfg.get("workers", 8),
            out=f"{out}/npi_regimes.csv",
            _skip_manifest=True,
        )
    )
    cmd_standardise(
        ns(
            rmd=P(cfg["rmd"]),
            ox_compact=P(cfg.get("ox_compact")),
            countries=cfg["countries"],
            ox_countries=cfg.get("ox_countries", ""),
            regimes=f"{out}/npi_regimes.csv",
            geo_dir=P(cfg.get("geo_dir")),
            out=out,
            _skip_manifest=True,
        )
    )
    export_outputs: list[dict[str, Any]] = []
    export_inputs: list[dict[str, Any]] = []
    for ex in cfg.get("exports", []):
        out_rule = f"{out}/pansim/{ex['country']}_{ex.get('target', 'stock')}_rules.json"
        p_param = P(ex.get("params"))
        cmd_export(
            ns(
                records=f"{out}/npi_standard_records.csv",
                country=ex["country"],
                day0=ex["day0"],
                target=ex.get("target", "stock"),
                sources=ex.get("sources", "auto"),
                horizon_end=ex.get("horizon_end", "2022-12-31"),
                partial_policy=ex.get("partial_policy", "skip"),
                params=p_param,
                gym_fallback_type=ex.get("gym_fallback_type"),
                regional=bool(ex.get("regional", False)),
                out=out_rule,
                _skip_manifest=True,
            )
        )
        if p_param:
            export_inputs.append(
                describe_file(f"calibration_params_{ex['country']}_{ex.get('target', 'stock')}", p_param)
            )
        rule_data = json.loads(Path(out_rule).read_text(encoding="utf8"))
        export_outputs.append(
            describe_file(
                f"pansim_{ex['country']}_{ex.get('target', 'stock')}",
                out_rule,
                records=len(rule_data["rules"]),
                is_output=True,
            )
        )

    # Write unified pipeline MANIFEST.json
    inputs: list[dict[str, Any]] = [describe_file("pipeline_config", a.config)]
    if cfg.get("rmd"):
        inputs.append(describe_file("rmd", P(cfg["rmd"]) or "", source_id="ecdc_jrc_rmd"))
    if cfg.get("ox_compact"):
        inputs.append(describe_file("ox_compact", P(cfg["ox_compact"]) or "", source_id="oxcgrt"))
    if cfg.get("ox_notes_csv"):
        inputs.append(describe_file("ox_notes_csv", P(cfg["ox_notes_csv"]) or "", source_id="oxcgrt"))
    if cfg.get("cache") and Path(P(cfg["cache"]) or "").exists():
        inputs.append(describe_file("extraction_cache", P(cfg["cache"]) or ""))
    if cfg.get("geo_dir"):
        gdir = Path(P(cfg["geo_dir"]) or "")
        if (gdir / "nuts_2021.csv").exists():
            inputs.append(describe_file("nuts_2021", gdir / "nuts_2021.csv", source_id="gisco_nuts"))
        if (gdir / "lau_hierarchy.csv").exists():
            inputs.append(describe_file("lau_hierarchy", gdir / "lau_hierarchy.csv", source_id="eurostat_lau_nuts"))
        if (gdir / "catalonia_comarca_municipality.csv").exists():
            inputs.append(
                describe_file(
                    "catalonia_comarca_municipality",
                    gdir / "catalonia_comarca_municipality.csv",
                    source_id="idescat_emex",
                )
            )
    inputs.extend(export_inputs)

    out_dir = Path(out)
    outputs = [
        describe_file("npi_standard_records", out_dir / "npi_standard_records.csv", is_output=True),
        describe_file("npi_regimes", out_dir / "npi_regimes.csv", is_output=True),
        describe_file("grade_summary", out_dir / "grade_summary.csv", is_output=True),
    ]
    if (out_dir / "ox_level_intervals.csv").exists():
        outputs.append(describe_file("ox_level_intervals", out_dir / "ox_level_intervals.csv", is_output=True))
    if (out_dir / "extraction_failed.csv").exists():
        outputs.append(describe_file("extraction_failed", out_dir / "extraction_failed.csv", is_output=True))
    outputs.extend(export_outputs)

    sids = {"who_phsm_taxonomy"}
    if cfg.get("exports"):
        sids.add("pansim")
    manifest = build_manifest(
        "run-all",
        inputs=inputs,
        outputs=outputs,
        source_ids=sids,
        parameters={
            "countries": _csv_list(cfg.get("countries")),
            "extract_countries": _csv_list(cfg.get("extract_countries")),
            "ox_countries": _csv_list(cfg.get("ox_countries")),
            "llm_model": cfg.get("llm_model"),
            "trust_ids": bool(cfg.get("trust_ids", False)),
        },
    )
    write_manifest(manifest, out_dir / "MANIFEST.json")


def main(argv: list[str] | None = None) -> None:
    p = argparse.ArgumentParser(prog="aurorai-npi", description=__doc__)
    p.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    sp = p.add_subparsers(dest="cmd", required=True)

    s = sp.add_parser("fetch", help="download raw inputs")
    s.add_argument("--out", default="inputs/raw")
    s.add_argument("--what", default="rmd,oxcgrt-compact,pansim", help="rmd,oxcgrt-compact,oxcgrt-notes,pansim")
    s.set_defaults(f=cmd_fetch)

    s = sp.add_parser(
        "build-geography", help="build the regional hierarchy (NUTS, LAU, jaras/comarca) and, optionally, boundaries"
    )
    s.add_argument("--out", default="inputs/geography")
    s.add_argument("--countries", default="HU,BE,ES,IT,TR", help="pilot countries (TR has NUTS only)")
    s.add_argument("--no-catalonia", action="store_true", help="skip the Catalan comarca (Idescat)")
    s.add_argument("--no-jaras", action="store_true", help="skip the Hungarian districts (KSH gazetteer)")
    s.add_argument("--ksh-year", type=int, default=2021, help="KSH gazetteer edition (default 2021, matching LAU 2021)")
    s.add_argument(
        "--boundaries", action="store_true", help="also download GISCO LAU/NUTS3 boundaries (needed by pansim-regions)"
    )
    s.set_defaults(f=cmd_build_geography)

    s = sp.add_parser("pansim-regions", help="PanSim locations -> regions file (--regions) for rules with a scope")
    s.add_argument("--locations", required=True, help="PanSim locations file (JSON with 'places')")
    s.add_argument("--country", required=True, help="country of the population, e.g. HU")
    s.add_argument("--crs", required=True, help="CRS of the location coordinates, e.g. EPSG:23700 (EOV) or EPSG:4326")
    s.add_argument(
        "--axis-order",
        choices=["xy", "yx"],
        default="xy",
        help="xy: first coordinate is easting/longitude; yx: first is northing/latitude (Szeged EOV files: yx)",
    )
    s.add_argument("--geo-dir", default="inputs/geography", help="output of build-geography --boundaries")
    s.add_argument("--snap-km", type=float, default=1.0, help="snap points outside every polygon up to this distance")
    s.add_argument("--out", required=True, help="regions CSV to write")
    s.add_argument("--show", type=int, default=10, help="print the most populated units")
    s.set_defaults(f=cmd_pansim_regions)

    s = sp.add_parser("extract", help="extract parameters from notes (LLM or cache)")
    s.add_argument("--rmd", required=True)
    s.add_argument("--countries", default="HU,BE,ES")
    s.add_argument("--ox-notes", nargs="*", help="OxCGRT fullwithnotes national csv files")
    s.add_argument("--ox-notes-csv", help="table of dated notes written by --save-ox-notes")
    s.add_argument("--save-ox-notes", help="write the dated-notes table here")
    s.add_argument("--ox-countries", default="TR")
    s.add_argument("--llm-model", help="model id for the Anthropic backend; omit for cache-only/offline")
    s.add_argument("--max-tokens", type=int, default=1500)
    s.add_argument("--cache", default="outputs/extraction_cache.jsonl")
    s.add_argument("--trust-ids", action="store_true", help="reuse cache by id even if the note text hash differs")
    s.add_argument("--workers", type=int, default=8)
    s.add_argument("--out", default="outputs/npi_regimes.csv")
    s.set_defaults(f=cmd_extract)

    s = sp.add_parser("standardise", help="build standard records")
    s.add_argument("--rmd")
    s.add_argument("--ox-compact")
    s.add_argument("--countries", default="HU,BE,ES,IT")
    s.add_argument("--ox-countries", default="TR")
    s.add_argument("--regimes")
    s.add_argument("--geo-dir", default="inputs/geography")
    s.add_argument("--out", default="outputs")
    s.set_defaults(f=cmd_standardise)

    s = sp.add_parser("export-pansim", help="standard records -> PanSim closure rules")
    s.add_argument("--records", required=True)
    s.add_argument("--country", required=True)
    s.add_argument("--day0", required=True)
    s.add_argument(
        "--target",
        choices=["stock", "typed", "patched"],
        default="stock",
        help="stock: legacy rules (every PanSim); typed: typed rules (PanSim with typed interventions); patched: superseded, rejected",
    )
    s.add_argument(
        "--regional",
        action="store_true",
        help="typed target: export sub-national records with a region scope (run PanSim with --regions mapping their codes)",
    )
    s.add_argument("--sources", choices=["auto", "rmd", "oxcgrt", "pansim"], default="auto")
    s.add_argument("--horizon-end", default="2022-12-31")
    s.add_argument("--partial-policy", choices=["skip", "full"], default="skip")
    s.add_argument("--params")
    s.add_argument("--gym-fallback-type", type=int)
    s.add_argument("--out", required=True)
    s.set_defaults(f=cmd_export)

    s = sp.add_parser("ingest-pansim", help="PanSim rule file -> standard records")
    s.add_argument("--rules", required=True)
    s.add_argument("--country", required=True)
    s.add_argument("--day0", required=True)
    s.add_argument("--out", required=True)
    s.set_defaults(f=cmd_ingest_pansim)

    s = sp.add_parser("validate", help="schema checks, comparison, PanSim JSON/manifest validation and round trip")
    s.add_argument("--records", help="standard records CSV")
    s.add_argument("--pansim-records", help="ingested PanSim records CSV for source comparison")
    s.add_argument("--pansim-json", nargs="*", help="PanSim closure-rule JSON file(s) to validate against schema")
    s.add_argument("--manifest", help="MANIFEST.json file to validate against provenance schema")
    s.add_argument("--roundtrip", help="PanSim rule file")
    s.add_argument("--country", default="HU")
    s.add_argument("--day0")
    s.add_argument("--out", default="outputs/validation")
    s.set_defaults(f=cmd_validate)

    s = sp.add_parser("schema", help="list or print bundled formal YAML/JSON schemas")
    s.add_argument("--list", action="store_true", help="list available schema filenames")
    s.add_argument("--name", help="schema name (e.g. npi_standard_record, npi_regime, pansim_closure_rules, provenance_manifest)")
    s.add_argument("--format", choices=["yaml", "json"], default="yaml")
    s.add_argument("--out", help="optional output file path")
    s.set_defaults(f=cmd_schema)

    s = sp.add_parser("run-all", help="run extract, standardise and exports from a JSON config")
    s.add_argument("--config", required=True)
    s.set_defaults(f=cmd_run_all)

    a = p.parse_args(argv)
    a.f(a)


if __name__ == "__main__":
    main()
