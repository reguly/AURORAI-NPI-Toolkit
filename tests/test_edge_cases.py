"""Regression and edge-case tests across all modules and CLI commands."""
from __future__ import annotations

import io
import json
from pathlib import Path

import pandas as pd
import pytest

from aurorai_npi import cli, common, extract, geography, ingest, standardise, validate
from aurorai_npi.export_pansim import ExportOptions, export

FX = Path(__file__).parent / "fixtures"


def _base_record(**overrides: object) -> dict[str, object]:
    rec: dict[str, object] = {
        "record_id": "XX-RMD-1",
        "npi_id": "SOC-RST",
        "label": "Restaurants, cafes, pubs closed",
        "who_l2": "14.1 Modifications to access",
        "country": "XX",
        "granularity": "event",
        "source_dataset": "test",
        "source_url": "",
        "rmd_l2": "",
        "rmd_l3": "",
        "ox_indicator": "",
        "ox_level": "",
        "ox_flag": "",
        "start": "2020-11-01",
        "end": "2020-11-30",
        "status": "observed",
        "enforcement": "mandatory",
        "implementation": "Full",
        "target_group": "",
        "partial_kind": "",
        "partial_unspecified": False,
        "geo_level": "National",
        "nuts0": "XX",
        "nuts1": "",
        "nuts2": "",
        "nuts3": "",
        "geo_code": "XX",
        "geo_scheme": "NUTS2021",
        "geo_nuts_level": "0",
        "geo_area": "",
        "geo_resolution_needed": "",
        "lau_codes_resolved": "",
        "lau_names_unresolved": "",
        "pansim_grade": "A",
        "mechanism_status": "",
        "regimes_json": "[]",
        "pansim_params_json": "",
    }
    rec.update(overrides)
    return rec


def test_nan_dates_handled_safely_in_validate_and_export() -> None:
    """Regression test for pandas 3.x float('nan') in open-ended date columns."""
    df = pd.DataFrame([_base_record(record_id="XX-RMD-1", end=float("nan"))])
    iss = validate.validate_records(df)
    assert not (iss["severity"] == "error").any(), iss

    rules, rep = export(df, ExportOptions(day0="2020-10-01", country="XX", horizon_end="2020-12-31"))
    assert len(rules["rules"]) == 1
    assert rep.iloc[0]["decision"] == "emitted"
    assert validate.validate_pansim_rules(rules) == []


def test_invalid_calendar_dates_are_rejected() -> None:
    assert common.to_iso_date("31/02/2020") is None
    assert common.to_iso_date("2020-02-30") is None
    assert common.to_iso_date("29/02/2020") == "2020-02-29"

    df = pd.DataFrame([_base_record(start="2020-02-30", end="2020-03-10")])
    iss = validate.validate_records(df)
    assert (iss["severity"] == "error").any()


def test_falsy_zero_parameters_are_preserved_in_export() -> None:
    """Regression test: parameter=0, capacity_percent=0, age_min=0 must not be treated as missing."""
    recs = pd.DataFrame(
        [
            _base_record(
                record_id="q0",
                npi_id="ACF-QUA",
                pansim_params_json=json.dumps({"parameter": 0}),
            ),
            _base_record(
                record_id="tel0",
                npi_id="SOC-WRK-TEL",
                regimes_json=json.dumps([{"mode": "open_with_limits", "capacity_percent": 0}]),
            ),
            _base_record(
                record_id="age0",
                npi_id="SOC-ELD",
                regimes_json=json.dumps([{"mode": "closed", "age_min": 0, "age_max": 18}]),
            ),
        ]
    )
    rules, rep = export(recs, ExportOptions(day0="2020-10-01", country="XX", target="patched"))
    by_name = {r["name"]: r for r in rules["rules"]}
    assert by_name["QuarantinePolicy"]["parameter"] == "0"
    assert by_name["Teleworking"]["parameter"] == "1"  # 0% on-site -> 100% teleworking
    assert by_name["StayHomeAge"]["parameter"] == "0-18"
    assert (rep["decision"] == "emitted").all()
    assert validate.validate_pansim_rules(rules) == []


def test_closure_rule_chunks_more_than_nine_location_types() -> None:
    """PanSim throws at >= 10 locationTypesToClose; exporter must chunk into <= 9."""
    recs = pd.DataFrame(
        [
            _base_record(
                record_id="many",
                npi_id="SOC-RST",
                pansim_params_json=json.dumps({"location_types": [1, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12]}),
            )
        ]
    )
    rules, _ = export(recs, ExportOptions(day0="2020-10-01", country="XX"))
    assert len(rules["rules"]) == 2
    assert all(len(r["locationTypesToClose"]) <= 9 for r in rules["rules"])
    assert sorted(t for r in rules["rules"] for t in r["locationTypesToClose"]) == [1, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12]
    assert validate.validate_pansim_rules(rules) == []


def test_patched_export_modes_masks_setting_capacity_certificate() -> None:
    recs = pd.DataFrame(
        [
            _base_record(
                record_id="cap",
                npi_id="SOC-RST",
                implementation="Partial",
                partial_kind="capacity",
                regimes_json=json.dumps([{"mode": "open_with_limits", "capacity_percent": 50}]),
            ),
            _base_record(
                record_id="crt_ok",
                npi_id="SOC-CRT",
                regimes_json=json.dumps([{"mode": "open_with_limits", "access_condition": ["vaccination_certificate"]}]),
            ),
            _base_record(
                record_id="crt_test_only",
                npi_id="SOC-CRT",
                regimes_json=json.dumps([{"mode": "open_with_limits", "access_condition": ["negative_test"]}]),
            ),
            _base_record(record_id="msk", npi_id="PPM-MSK"),
        ]
    )
    # MasksSetting rejects multiplier > 1
    rules_bad_msk, rep_bad = export(
        recs,
        ExportOptions(
            day0="2020-10-01",
            country="XX",
            target="patched",
            params={"PPM-MSK": {"parameter": 1.25, "location_types": [5, 6]}},
        ),
    )
    assert rep_bad.set_index("record_id").loc["msk", "decision"] == "skipped"
    assert rep_bad.set_index("record_id").loc["crt_test_only", "decision"] == "skipped"
    assert {r["name"] for r in rules_bad_msk["rules"]} == {"Capacity", "AccessCertificate"}

    # MasksSetting accepts multiplier <= 1
    rules_ok, _ = export(
        recs,
        ExportOptions(
            day0="2020-10-01",
            country="XX",
            target="patched",
            params={"PPM-MSK": {"parameter": 0.75, "location_types": [5, 6]}},
        ),
    )
    by_name = {r["name"]: r for r in rules_ok["rules"]}
    assert by_name["MasksSetting"]["parameter"] == "0.75"
    assert by_name["MasksSetting"]["locationTypesToClose"] == [5, 6]
    assert validate.validate_pansim_rules(rules_ok) == []


def test_grounding_audit_catches_hallucinated_hour_even_when_zero_minutes_in_text() -> None:
    r = extract.clean_regime({"mode": "closed", "restricted_hours_from": "19:00", "restricted_hours_until": "05:00"})
    flags = extract.grounding_audit(r, "Curfew from 00:00 to 05:00.")
    assert "restricted_hours_from:19:00" in flags
    assert "restricted_hours_until:05:00" not in flags


def test_clean_regime_normalises_unknown_enums_and_deduplicates_lists() -> None:
    r = extract.clean_regime(
        {
            "mode": "other",
            "channel_limit": "curbside",
            "education_levels": ["primary", "primary", "other"],
            "access_condition": ["vaccination_certificate", "vaccination_certificate"],
        }
    )
    assert r["mode"] == "not_stated"
    assert r["channel_limit"] == "other"
    assert r["education_levels"] == ["primary"]
    assert r["access_condition"] == ["vaccination_certificate"]
    assert r["extra"]["raw_mode"] == "other"
    assert r["extra"]["raw_channel_limit"] == "curbside"
    assert r["extra"]["unmapped_education_levels"] == ["other"]
    assert validate.validate_regime({k: v for k, v in r.items() if k != "extra"}) == []


def test_country_iso3_to_2_complete_mapping() -> None:
    assert common.country_iso3_to_2("POL") == "PL"
    assert common.country_iso3_to_2("AUT") == "AT"
    assert common.country_iso3_to_2("SWE") == "SE"
    assert common.country_iso3_to_2("DNK") == "DK"
    assert common.country_iso3_to_2("PRT") == "PT"
    assert common.country_iso3_to_2("TUR") == "TR"


def test_cfg_csv_cache_is_safe_from_mutation() -> None:
    df1 = common.cfg_csv("npi_catalogue.csv")
    orig = df1.iloc[0]["npi_id"]
    df1.loc[0, "npi_id"] = "MUTATED"
    df2 = common.cfg_csv("npi_catalogue.csv")
    assert df2.iloc[0]["npi_id"] == orig


def test_empty_dataframes_preserve_columns(tmp_path: Path) -> None:
    assert list(extract.regimes_frame([], []).columns) == extract.REGIME_COLUMNS
    assert list(standardise.finalise(pd.DataFrame()).columns) == standardise.RECORD_COLUMNS
    assert list(standardise.grade_summary(pd.DataFrame()).columns) == ["country", "total"]
    empty_rules = tmp_path / "empty.json"
    empty_rules.write_text('{"rules": []}', encoding="utf8")
    assert list(ingest.load_pansim_rules(empty_rules, "2020-09-23").columns) == ingest.PANSIM_RULE_COLUMNS


def test_cli_version_schema_and_validate_commands(capsys: pytest.CaptureFixture[str], tmp_path: Path) -> None:
    with pytest.raises(SystemExit) as exc:
        cli.main(["--version"])
    assert exc.value.code == 0
    assert "aurorai-npi" in capsys.readouterr().out

    cli.main(["schema", "--list"])
    out_list = capsys.readouterr().out
    assert "npi_standard_record.schema.yaml" in out_list
    assert "pansim_closure_rules.schema.yaml" in out_list

    out_json = tmp_path / "record.schema.json"
    cli.main(["schema", "--name", "npi_standard_record", "--format", "json", "--out", str(out_json)])
    parsed = json.loads(out_json.read_text(encoding="utf8"))
    assert parsed["title"] == "AURORAI Standard NPI Record (Schema v1)"

    with pytest.raises(SystemExit) as exc_ok:
        cli.main(["validate", "--pansim-json", str(FX / "pansim_HU_rules.json"), "--out", str(tmp_path / "val")])
    assert exc_ok.value.code == 0

    bad_json = tmp_path / "bad_rules.json"
    bad_json.write_text('{"rules": [{"name": "Curfew"}]}', encoding="utf8")
    with pytest.raises(SystemExit) as exc_bad:
        cli.main(["validate", "--pansim-json", str(bad_json), "--out", str(tmp_path / "val")])
    assert exc_bad.value.code == 1


def test_build_geography_skips_missing_tr_lau_sheet_and_preserves_utf8(tmp_path: Path) -> None:
    """Regression test: TR is absent from Eurostat EU-27 LAU xlsx, and GISCO CSV must decode as UTF-8."""
    nuts_csv = "NUTS_ID,NUTS_NAME,CNTR_CODE\nTR100,İstanbul,TR\nES111,A Coruña,ES\nHU110,Budapest,HU\n".encode()
    xl_buf = io.BytesIO()
    with pd.ExcelWriter(xl_buf, engine="openpyxl") as writer:
        pd.DataFrame(
            [
                {
                    "NUTS 3 CODE": "HU110",
                    "LAU CODE": "13578",
                    "LAU NAME NATIONAL": "Budapest",
                    "POPULATION": "1723836",
                    "DEGURBA": "1",
                }
            ]
        ).to_excel(writer, sheet_name="HU", index=False)
    xl_bytes = xl_buf.getvalue()

    class FakeResp:
        def __init__(self, content: bytes) -> None:
            self.content = content
            # Simulate requests' ISO-8859-1 fallback when server omits charset
            self.text = content.decode("latin-1")

        def raise_for_status(self) -> None:
            return None

    class FakeSession:
        def get(self, url: str, timeout: int = 60) -> FakeResp:
            if "NUTS_AT_2021" in url:
                return FakeResp(nuts_csv)
            if "EU-27-LAU" in url:
                return FakeResp(xl_bytes)
            raise AssertionError(f"unexpected url: {url}")

    out1 = geography.build_geography(tmp_path / "g1", countries=("HU", "TR"), with_catalonia=False, session=FakeSession())
    nuts = pd.read_csv(out1 / "nuts_2021.csv", dtype=str)
    assert set(nuts["name"]) == {"İstanbul", "A Coruña", "Budapest"}
    lau = pd.read_csv(out1 / "lau_hierarchy.csv", dtype=str)
    assert list(lau["country"]) == ["HU"]

    # Also works cleanly when ALL requested countries have no EU-27 LAU sheet
    out2 = geography.build_geography(tmp_path / "g2", countries=("TR",), with_catalonia=False, session=FakeSession())
    lau2 = pd.read_csv(out2 / "lau_hierarchy.csv", dtype=str)
    assert len(lau2) == 0 and "lau_code" in lau2.columns

