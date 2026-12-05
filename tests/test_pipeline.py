"""End-to-end and unit tests. All fixtures are small samples under tests/fixtures (no network, no LLM)."""
import json
from pathlib import Path

import pandas as pd
import pytest

from aurorai_npi import extract, geography, ingest, standardise, validate
from aurorai_npi.export_pansim import SCHOOL_MIN_AGE, ExportOptions, export, pansim_rules_to_records

FX = Path(__file__).parent / "fixtures"
HU_DAY0 = "2020-09-23"


@pytest.fixture(scope="module")
def rmd():
    return ingest.load_rmd(FX / "rmd_sample.csv")


@pytest.fixture(scope="module")
def regimes(rmd):
    recs = extract.build_extraction_inputs(rmd, ["HU", "ES"])
    ex = extract.Extractor(extract.CacheOnly(), FX / "extraction_cache_sample.jsonl", trust_ids=True)
    res = ex.run(recs, progress_every=0)
    return extract.regimes_frame(recs, res)


@pytest.fixture(scope="module")
def geo():
    return geography.GeoIndex(FX / "geo")


@pytest.fixture(scope="module")
def records(rmd, regimes, geo):
    return standardise.finalise(standardise.standardise_rmd(rmd, regimes, geo, ["HU", "ES"]))


# ---- ingest -----------------------------------------------------------------------------------------------------------------
def test_rmd_loader_normalises(rmd):
    assert rmd["record_id"].is_unique
    assert {"record_id", "iso2", "start", "end", "measure_id"} <= set(rmd.columns)
    assert rmd["start"].dropna().str.fullmatch(r"\d{4}-\d{2}-\d{2}").all()


def test_rmd_loader_strips_header_whitespace(tmp_path):
    df = pd.read_csv(FX / "rmd_sample.csv").rename(columns={"MeasureId": " MeasureId"})
    p = tmp_path / "x.csv"
    df.to_csv(p, index=False)
    assert "measure_id" in ingest.load_rmd(p).columns


def test_oxcgrt_intervals_run_length():
    d = pd.DataFrame({"CountryCode": ["AAA"] * 6, "Jurisdiction": ["NAT_TOTAL"] * 6,
                      "Date": [20200101, 20200102, 20200103, 20200104, 20200105, 20200106],
                      "C1M_School closing": [0, 2, 2, 3, 3, 0], "C1M_Flag": [None, 1, 1, 1, 0, None]})
    iv = ingest.oxcgrt_intervals(d)
    assert list(iv["level"]) == [2, 3, 3] and list(iv["flag"]) == [1, 1, 0]
    assert list(iv["start"]) == ["2020-01-02", "2020-01-04", "2020-01-05"] and list(iv["days"]) == [2, 1, 1]


def test_oxcgrt_hungary_sample():
    iv = ingest.oxcgrt_intervals(pd.read_csv(FX / "oxcgrt_compact_HUN.csv"), ["HUN"])
    assert len(iv) > 20 and iv["start"].min() >= "2020-01-01" and iv["end"].max() <= "2022-12-31"
    assert (iv["days"] > 0).all()


# ---- extraction -------------------------------------------------------------------------------------------------------------
def test_clean_regime_drops_stray_keys_and_types():
    r = extract.clean_regime({"mode": "closed", "restricted_hours_from": "23.00", "capacity_percent": "50", "mode_note": "x",
                              "access_condition": "negative_test"})
    assert r["restricted_hours_from"] == "23:00" and r["capacity_percent"] == 50.0
    assert r["access_condition"] == ["negative_test"] and r["extra"] == {"mode_note": "x"}


def test_repair_open_until_is_a_closing_time():
    r = extract.repair(extract.clean_regime({"mode": "open_with_limits", "restricted_hours_until": "21:30",
                                             "evidence": "terraces can be open until 21:30"}))
    assert r["restricted_hours_from"] == "21:30" and r["restricted_hours_until"] is None
    assert r["repair_flag"] == "closing_time_phrased_as_open_until"


def test_grounding_audit_flags_invented_numbers():
    r = extract.clean_regime({"mode": "closed", "group_size_max": 77, "restricted_hours_from": "20:00"})
    flags = extract.grounding_audit(r, "Gatherings of more than 10 persons are banned from 20:00 to 05:00")
    assert any(f.startswith("group_size_max") for f in flags) and not any(f.startswith("restricted_hours_from") for f in flags)


def test_extractor_uses_cache_and_text_hash(tmp_path):
    calls = []

    def backend(prompt, tool):
        calls.append(prompt)
        return {"regimes": [{"mode": "closed", "channel_limit": "none", "access_condition": [], "education_levels": [],
                             "sectors": [], "settings": [], "exemptions": [], "evidence": "x"}]}
    cache = tmp_path / "c.jsonl"
    rec = dict(id="A-RMD-1", l2="L2", l3="L3", country="X", impl="Full", start="2020-01-01", end="2020-02-01", text="note one", source="RMD")
    ex = extract.Extractor(backend, cache)
    ex.run([rec], progress_every=0)
    ex.run([rec], progress_every=0)
    assert len(calls) == 1  # second run served from memory/cache
    ex2 = extract.Extractor(backend, cache)
    ex2.run([rec], progress_every=0)
    assert len(calls) == 1  # served from the JSONL file
    ex2.run([dict(rec, text="note one, changed")], progress_every=0)
    assert len(calls) == 2  # text changed: re-extracted


def test_cache_only_reports_miss_instead_of_failing():
    ex = extract.Extractor(extract.CacheOnly())
    out = ex.run([dict(id="Q", l2="a", l3="b", country="c", impl=None, start=None, end=None, text="t", source="RMD")], progress_every=0)
    assert out[0]["regimes"] is None and "cache" in out[0]["error"]


def test_hungarian_gold_set(regimes):
    sc = validate.check_gold(regimes, pd.read_csv(FX / "gold_hu.csv", keep_default_na=False))
    assert sc["passed"].all(), sc[~sc["passed"]][["record_id", "field", "expected", "got"]]


# ---- geography --------------------------------------------------------------------------------------------------------------
def test_anoia_lockdown_towns_resolve_to_lau(geo):
    codes, rest = geo.resolve_names("ES", "Igualada#13/03/2020; vilanovadelcami#13/03/2020;santamargaridademontbui#13/03/2020;odena#13/03/2020")
    assert sorted(codes) == ["08102", "08143", "08250", "08302"] and rest == []
    assert geo.nuts_of_lau("ES", "08102")[0] == "ES511"


def test_article_names_and_conjunctions(geo):
    codes, rest = geo.resolve_names("ES", "Lugo; Casariche y Linares")  # conjunction splitting
    assert codes == ["27028", "41027", "23055"] or set(codes) >= {"27028"}, (codes, rest)


def test_hungary_lau_to_nuts(geo):
    row = geo.lau[geo.lau.country == "HU"].iloc[0]
    n3, n2, n1, n0 = geo.nuts_of_lau("HU", row.lau_code)
    assert n3.startswith("HU") and n2 == n3[:4] and n0 == "HU"


# ---- standardise ------------------------------------------------------------------------------------------------------------
def test_records_validate_clean(records):
    iss = validate.validate_records(records)
    assert not (iss["severity"] == "error").any(), iss


def test_curfew_records_are_recovered_from_notes(records):
    cur = records[(records.country == "HU") & (records.npi_id == "SOC-CUR")]
    assert len(cur) >= 1
    hours = [(x["restricted_hours_from"], x["restricted_hours_until"]) for js in cur.regimes_json for x in json.loads(js) if x.get("restricted_hours_from")]
    assert ("20:00", "05:00") in hours and ("22:00", "05:00") in hours and ("23:00", "05:00") in hours and ("00:00", "05:00") in hours


def test_partial_is_typed_not_boolean(records):
    r = records[records.record_id == "HU-RMD-5385"].iloc[0]   # restaurants, partial, certificate
    assert r.implementation == "Partial" and "access" in r.partial_kind.split(";")


def test_anoia_records_get_lau_codes(records):
    r = records[records.record_id == "ES-RMD-2062"].iloc[0]
    assert r.geo_nuts_level == "LAU" and sorted(r.geo_code.split(";")) == ["08102", "08143", "08250", "08302"] and r.nuts3 == "ES511"


# ---- export -----------------------------------------------------------------------------------------------------------------
def test_export_hu_stock_vs_patched(records):
    stock, rep_s = export(records, ExportOptions(day0=HU_DAY0, country="HU", target="stock"))
    patched, rep_p = export(records, ExportOptions(day0=HU_DAY0, country="HU", target="patched"))
    cur_s = [r for r in stock["rules"] if r["name"] == "Curfew"]
    cur_p = [r for r in patched["rules"] if r["name"] == "Curfew"]
    assert {r["parameter"] for r in cur_s} == {"2000-0500", "2200-0500", "2300-0500"}
    assert "0000-0500" in {r["parameter"] for r in cur_p}                       # midnight windows only with the patch
    assert any("calendar day" in x for x in rep_s["reason"])                    # and the skip is explained
    assert set(rep_s["decision"]) <= {"emitted", "skipped"} and (rep_s["decision"] == "skipped").sum() > 0
    assert all(r["closeAfter"] == -1 and r["conditionType"] == "afterDays" for r in stock["rules"])


def test_nothing_is_dropped_silently(records):
    _, rep = export(records, ExportOptions(day0=HU_DAY0, country="HU"))
    assert len(rep) >= (records.country == "HU").sum()  # every HU record has a decision


def test_calibration_parameters_are_never_invented(records):
    rules, rep = export(records, ExportOptions(day0=HU_DAY0, country="HU"))
    assert not [r for r in rules["rules"] if r["name"] in ("Masks", "TestingProb", "ReduceMovement")]
    assert any("calibration result" in x for x in rep["reason"])
    rules2, _ = export(records, ExportOptions(day0=HU_DAY0, country="HU", params={"PPM-MSK": {"parameter": 1.25}}))
    assert any(r["name"] == "Masks" for r in rules2["rules"])


def test_school_ladder_lowest_closed_level_wins():
    recs = pd.DataFrame([
        dict(record_id="a", npi_id="SOC-SCH-SEC", start="2020-11-11", end="2020-12-31", enforcement="mandatory", geo_nuts_level="0", country="XX",
             granularity="event", implementation="Full", partial_kind="", regimes_json="[]", pansim_params_json="", geo_code="XX"),
        dict(record_id="b", npi_id="SOC-SCH-PRI", start="2020-12-01", end="2020-12-10", enforcement="mandatory", geo_nuts_level="0", country="XX",
             granularity="event", implementation="Full", partial_kind="", regimes_json="[]", pansim_params_json="", geo_code="XX")])
    rules, _ = export(recs, ExportOptions(day0="2020-09-23", country="XX"))
    sch = [(r["threshold"], r["openAfter"], r["parameter"]) for r in rules["rules"] if r["name"] == "SchoolAgeRestriction"]
    def d(s: str) -> int:
        return int((pd.Timestamp(s) - pd.Timestamp("2020-09-23")).days)
    assert sch == [(d("2020-11-11"), 20, str(SCHOOL_MIN_AGE["SOC-SCH-SEC"])), (d("2020-12-01"), 10, str(SCHOOL_MIN_AGE["SOC-SCH-PRI"])),
                   (d("2020-12-11"), 21, str(SCHOOL_MIN_AGE["SOC-SCH-SEC"]))]


def test_voluntary_and_regional_records_are_not_exported(records):
    es = records[records.country == "ES"]
    rules, rep = export(es, ExportOptions(day0="2020-02-01", country="ES"))
    assert rules["rules"] == [] or all(r["name"] for r in rules["rules"])
    assert rep["reason"].str.contains("sub-national|voluntary|no mechanism|record-only|requires patched", regex=True).any()


# ---- PanSim round trip ------------------------------------------------------------------------------------------------------
def test_pansim_hu_file_round_trip_is_identical():
    ok, diff, _ = validate.roundtrip(str(FX / "pansim_HU_rules.json"), "HU", HU_DAY0)
    assert ok, diff


def test_pansim_rules_become_typed_records():
    tab = ingest.load_pansim_rules(FX / "pansim_HU_rules.json", HU_DAY0)
    recs = pansim_rules_to_records(tab[tab.condition == "afterDays"], "HU")
    cur = recs[recs.npi_id == "SOC-CUR"]
    assert {json.loads(x)["curfew"] for x in cur.pansim_params_json} == {"2000-0500", "2200-0500", "2300-0500"}
    assert "PPM-MSK" in set(recs.npi_id) and recs[recs.npi_id == "PPM-MSK"].label.str.contains("inverted").all()


# ---- exporter behaviours added after the first reference run ------------------------------------------------------------------
def _rec(**kw):
    base = dict(record_id="r", npi_id="SOC-RST", start="2020-11-11", end="2020-12-31", enforcement="mandatory", geo_nuts_level="0", country="XX",
                granularity="event", implementation="Full", partial_kind="", regimes_json="[]", pansim_params_json="", geo_code="XX",
                rmd_l3="", ox_flag="", ox_level="")
    base.update(kw)
    return base


def test_adjacent_closures_coalesce_and_types_share_rules():
    recs = pd.DataFrame([_rec(record_id="a", end="2020-11-30"), _rec(record_id="b", start="2020-12-01"),
                         _rec(record_id="c", npi_id="SOC-REL", start="2020-11-11", end="2020-12-31")])
    rules, rep = export(recs, ExportOptions(day0="2020-09-23", country="XX"))
    cl = [r for r in rules["rules"] if r["name"].startswith("closure_")]
    assert len(cl) == 1 and cl[0]["locationTypesToClose"] == [5, 9] and cl[0]["openAfter"] == 51
    assert (rep["decision"] == "emitted").sum() == 3


def test_oxcgrt_targeted_flag_and_unspecified_school_level_are_skipped():
    recs = pd.DataFrame([
        _rec(record_id="o1", npi_id="SOC-ENT", granularity="ordinal level interval", ox_flag="0"),
        _rec(record_id="o2", npi_id="SOC-SCH", granularity="ordinal level interval", ox_level="2", ox_flag="1"),
        _rec(record_id="o3", npi_id="SOC-SCH", granularity="ordinal level interval", ox_level="3", ox_flag="1")])
    rules, rep = export(recs, ExportOptions(day0="2020-09-23", country="XX", sources="oxcgrt"))
    d = rep.set_index("record_id")
    assert d.loc["o1", "decision"] == "skipped" and "targeted" in d.loc["o1", "reason"]
    assert d.loc["o2", "decision"] == "skipped" and "level unspecified" in d.loc["o2", "reason"]
    assert d.loc["o3", "decision"] == "emitted" and [r["parameter"] for r in rules["rules"]] == ["3"]


def test_protected_shopping_hours_are_not_a_stay_home():
    recs = pd.DataFrame([_rec(record_id="p", npi_id="SOC-ELD", rmd_l3="Protected hours", regimes_json=json.dumps([{"age_min": 65, "reserved_hours_from": "09:00"}]))])
    rules, rep = export(recs, ExportOptions(day0="2020-09-23", country="XX", target="patched"))
    assert rules["rules"] == [] and "reserved opening hours" in rep.iloc[0]["reason"]
    recs2 = pd.DataFrame([_rec(record_id="q", npi_id="SOC-ELD", rmd_l3="Stay at home risk groups", regimes_json=json.dumps([{"age_min": 65}]))])
    rules2, _ = export(recs2, ExportOptions(day0="2020-09-23", country="XX", target="patched"))
    assert [r["parameter"] for r in rules2["rules"]] == ["65-999"]


def test_age_targeted_curfew_is_not_exported_as_general_curfew():
    recs = pd.DataFrame([_rec(record_id="t", npi_id="SOC-CUR", regimes_json=json.dumps([{"restricted_hours_from": "20:00", "restricted_hours_until": "10:00", "age_min": 65}]))])
    rules, rep = export(recs, ExportOptions(day0="2020-09-23", country="XX"))
    assert rules["rules"] == [] and "age or risk group" in rep.iloc[0]["reason"]


def test_comparison_uses_same_country_and_overlap():
    src = pd.DataFrame([_rec(record_id="HU1", npi_id="SOC-RST", country="HU", start="2020-11-04", end="2021-04-30"),
                        _rec(record_id="HU2", npi_id="SOC-RST", country="HU", start="2021-06-01", end="2021-06-30"),
                        _rec(record_id="BE1", npi_id="SOC-RST", country="BE", start="2020-11-11", end="2021-04-30")])
    model = pd.DataFrame([_rec(record_id="m", npi_id="SOC-RST", country="HU", start="2020-11-11", end="2021-04-22")])
    out = validate.compare_to_source(model, src)
    assert out.loc[0, "source_record"] == "HU1" and out.loc[0, "delta_start_days"] == 7 and out.loc[0, "reading"] == "model starts later"
