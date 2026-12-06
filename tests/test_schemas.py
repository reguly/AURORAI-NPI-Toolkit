"""Tests for bundled formal YAML JSON Schemas (Draft 2020-12) and config table integrity."""
from __future__ import annotations

import json
from pathlib import Path

import pandas as pd
import pytest
from jsonschema import Draft202012Validator

from aurorai_npi import common, extract, standardise, validate
from aurorai_npi.export_pansim import ExportOptions, export

FX = Path(__file__).parent / "fixtures"


@pytest.mark.parametrize(
    "schema_name",
    [
        "npi_regime.schema.yaml",
        "npi_standard_record.schema.yaml",
        "pansim_closure_rules.schema.yaml",
        "provenance_manifest.schema.yaml",
    ],
)
def test_bundled_yaml_schemas_are_valid_draft_2020_12(schema_name: str) -> None:
    assert schema_name in common.list_schemas()
    schema = common.load_schema(schema_name)
    Draft202012Validator.check_schema(schema)
    assert schema["$schema"] == "https://json-schema.org/draft/2020-12/schema"
    assert "x-schema-version" in schema


def test_standard_record_schema_tabular_columns_match_code() -> None:
    schema = common.load_schema("npi_standard_record")
    assert schema["x-tabular"]["columns"] == standardise.RECORD_COLUMNS


def test_regime_schema_matches_extractor_tool_and_enums() -> None:
    schema = common.load_schema("npi_regime")
    props = schema["properties"]
    tool_props = extract.TOOL["input_schema"]["properties"]["regimes"]["items"]["properties"]

    # Every extractor field must be formally defined in the YAML schema
    assert set(extract.FIELDS) <= set(props)
    assert set(tool_props) == set(extract.FIELDS)

    # Enums must stay strictly in sync between schema and extractor
    assert props["mode"]["enum"] == extract.MODES
    assert props["channel_limit"]["enum"] == extract.CHANNEL_LIMITS
    assert props["access_condition"]["items"]["enum"] == extract.ACCESS_CONDITIONS
    assert props["education_levels"]["items"]["enum"] == extract.EDUCATION_LEVELS
    assert props["settings"]["items"]["enum"] == extract.SETTINGS


def test_config_tables_referential_integrity() -> None:
    cat = common.cfg_csv("npi_catalogue.csv")
    assert cat["npi_id"].is_unique
    assert set(cat["grade_code"]) <= {"A", "B", "C", "D", "E", "X"}
    cat_ids = set(cat["npi_id"])

    for fname in ("rmd_to_npi.csv", "oxcgrt_map.csv", "pansim_export_map.csv"):
        tbl = common.cfg_csv(fname)
        unknown = set(tbl["npi_id"]) - cat_ids
        assert not unknown, f"{fname} references unknown npi_ids: {unknown}"


def test_validate_regime_rejects_invalid_values() -> None:
    assert validate.validate_regime({"mode": "closed", "restricted_hours_from": "20:00", "restricted_hours_until": "05:00"}) == []
    assert validate.validate_regime({"mode": "invalid_mode"})
    assert validate.validate_regime({"mode": "open_with_limits", "capacity_percent": 150})
    assert validate.validate_regime({"mode": "open_with_limits", "restricted_hours_from": "25:00"})
    assert validate.validate_regime({"mode": "closed", "date_from": "2020-02-30"})
    assert validate.validate_regime({"mode": "closed", "age_min": 70, "age_max": 60})
    assert validate.validate_regime({"mode": "closed", "unknown_extra_key": 123})


def test_pansim_closure_rules_schema_accepts_fixture_and_rejects_bad_rules() -> None:
    hu_rules = json.loads((FX / "pansim_HU_rules.json").read_text(encoding="utf8"))
    assert validate.validate_pansim_rules(hu_rules) == []

    # Invalid: 10 locationTypesToClose violates stock PanSim maxItems=9 limit
    too_many = {
        "rules": [
            {
                "name": "closure_test",
                "conditionType": "afterDays",
                "threshold": 0,
                "threshold2": 0,
                "openAfter": 10,
                "closeAfter": -1,
                "parameter": "0",
                "locationTypesToClose": [1, 3, 4, 5, 6, 7, 8, 9, 10, 11],
            }
        ]
    }
    assert validate.validate_pansim_rules(too_many)

    # Invalid Curfew parameter format
    bad_curfew = {
        "rules": [
            {
                "name": "Curfew",
                "conditionType": "afterDays",
                "threshold": 10,
                "threshold2": 10,
                "openAfter": 5,
                "closeAfter": -1,
                "parameter": "20:00-05:00",  # must be HHMM-HHMM without colons
                "locationTypesToClose": [],
            }
        ]
    }
    assert validate.validate_pansim_rules(bad_curfew)


def test_exported_pansim_rules_conform_to_formal_schema() -> None:
    recs = pd.DataFrame(
        [
            dict(
                record_id="XX-RMD-1",
                npi_id="SOC-RST",
                label="Restaurants",
                who_l2="",
                country="XX",
                granularity="event",
                source_dataset="test",
                source_url="",
                rmd_l2="",
                rmd_l3="",
                ox_indicator="",
                ox_level="",
                ox_flag="",
                start="2020-11-01",
                end="2020-11-30",
                status="observed",
                enforcement="mandatory",
                implementation="Full",
                target_group="",
                partial_kind="",
                partial_unspecified=False,
                geo_level="National",
                nuts0="XX",
                nuts1="",
                nuts2="",
                nuts3="",
                geo_code="XX",
                geo_scheme="NUTS2021",
                geo_nuts_level="0",
                geo_area="",
                geo_resolution_needed="",
                lau_codes_resolved="",
                lau_names_unresolved="",
                pansim_grade="A",
                mechanism_status="",
                regimes_json="[]",
                pansim_params_json="",
            )
        ]
    )
    rules, _ = export(recs, ExportOptions(day0="2020-10-01", country="XX"))
    assert validate.validate_pansim_rules(rules) == []


def test_typed_pansim_rules_schema() -> None:
    """Typed rules (PanSim docs/INTERVENTIONS.md): named members per type, scope and adherence only where PanSim takes them."""
    ok = {
        "rules": [
            {"type": "curfew", "name": "c", "trigger": {"type": "dateRange", "startDay": 3, "durationDays": 5}, "from": "00:00",
             "until": "05:00", "scope": {"regions": ["HU110"]}, "adherence": 0.8},
            {"type": "openingHours", "trigger": {"type": "always"}, "locationTypes": [5, 6], "closedFrom": "23:00", "closedUntil": "06:00"},
            {"type": "stayHome", "trigger": {"type": "hospitalizedFraction", "on": 0.002, "onAfterDays": 3, "off": 0.001, "offAfterDays": 7},
             "target": {"vaccinated": False}, "allowLocationTypes": [12]},
            {"type": "holidayMode", "trigger": {"type": "always"}, "_comment": "ignored"},
            {"name": "legacy closure", "conditionType": "afterDays", "threshold": 0, "threshold2": 0, "openAfter": 10, "closeAfter": -1,
             "parameter": 0, "locationTypesToClose": [5]},
        ]
    }
    assert validate.validate_pansim_rules(ok) == []
    bad_rules = [
        {"type": "schoolAgeLimit", "trigger": {"type": "always"}, "minAgeExcluded": 14, "scope": {"regions": ["A"]}},  # no scope
        {"type": "closeLocations", "trigger": {"type": "always"}, "locationTypes": [5], "adherence": 0.5},  # no adherence
        {"type": "curfew", "trigger": {"type": "always"}, "from": "2000", "until": "05:00"},  # time format
        {"type": "teleworking", "trigger": {"type": "always"}, "shares": 0.3},  # unknown member
        {"type": "capacityLimit", "trigger": {"type": "dateRange", "startDay": 0}, "locationTypes": [5], "share": 0.5},  # trigger
        {"type": "Capacity", "trigger": {"type": "always"}},  # unknown type
    ]
    for bad in bad_rules:
        assert validate.validate_pansim_rules({"rules": [bad]}), bad
