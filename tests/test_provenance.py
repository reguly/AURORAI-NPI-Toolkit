"""Tests for data provenance, content digests, source license registry, and MANIFEST.json."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path

from aurorai_npi import cli, provenance, validate

FX = Path(__file__).parent / "fixtures"


def test_source_registry_contains_all_inputs_and_flags_who_license() -> None:
    reg = provenance.load_source_registry()
    expected = {
        "ecdc_jrc_rmd",
        "oxcgrt",
        "pansim",
        "who_phsm_taxonomy",
        "eurostat_lau_nuts",
        "gisco_nuts",
        "idescat_emex",
    }
    assert expected <= set(reg)

    # All raw inputs are CC-BY-4.0 (commercial OK, not share-alike)
    for sid in expected - {"who_phsm_taxonomy"}:
        assert reg[sid]["license_spdx"] == "CC-BY-4.0"
        assert reg[sid]["commercial_use_allowed"] is True
        assert reg[sid]["share_alike"] is False

    # WHO PHSM taxonomy is explicitly flagged as non-commercial & share-alike
    who = reg["who_phsm_taxonomy"]
    assert who["license_spdx"] == "CC-BY-NC-SA-3.0-IGO"
    assert who["commercial_use_allowed"] is False
    assert who["share_alike"] is True


def test_file_sha256_and_config_digest(tmp_path: Path) -> None:
    p = tmp_path / "sample.txt"
    payload = b"aurorai-npi provenance check\n"
    p.write_bytes(payload)
    assert provenance.file_sha256(p) == hashlib.sha256(payload).hexdigest()

    d1 = provenance.config_digest()
    d2 = provenance.config_digest()
    assert d1 == d2 and len(d1) == 64


def test_manifest_builds_writes_and_validates_against_schema(tmp_path: Path) -> None:
    inp = provenance.describe_file("rmd", FX / "rmd_sample.csv", source_id="ecdc_jrc_rmd")
    out_file = tmp_path / "out.csv"
    out_file.write_text("a,b\n1,2\n", encoding="utf8")
    out = provenance.describe_file("records", out_file, records=1, is_output=True)

    manifest = provenance.build_manifest(
        "standardise",
        inputs=[inp],
        outputs=[out],
        source_ids={"who_phsm_taxonomy"},
        parameters={"countries": ["HU"]},
    )
    assert validate.validate_manifest(manifest) == []
    source_ids = {s["id"] for s in manifest["data_sources"]}
    assert source_ids == {"ecdc_jrc_rmd", "who_phsm_taxonomy"}

    dest = provenance.write_manifest(manifest, tmp_path / "MANIFEST.json")
    loaded = json.loads(dest.read_text(encoding="utf8"))
    assert validate.validate_manifest(loaded) == []


def test_cli_stages_write_valid_provenance_manifests(tmp_path: Path) -> None:
    reg_csv = tmp_path / "extract" / "npi_regimes.csv"
    cli.main(
        [
            "extract",
            "--rmd",
            str(FX / "rmd_sample.csv"),
            "--countries",
            "HU,ES",
            "--cache",
            str(FX / "extraction_cache_sample.jsonl"),
            "--trust-ids",
            "--out",
            str(reg_csv),
        ]
    )
    m_ext = json.loads((reg_csv.parent / "MANIFEST.json").read_text(encoding="utf8"))
    assert validate.validate_manifest(m_ext) == []
    assert m_ext["command"] == "extract"

    std_dir = tmp_path / "std"
    cli.main(
        [
            "standardise",
            "--rmd",
            str(FX / "rmd_sample.csv"),
            "--ox-compact",
            str(FX / "oxcgrt_compact_HUN.csv"),
            "--countries",
            "HU,ES",
            "--ox-countries",
            "HU",
            "--regimes",
            str(reg_csv),
            "--geo-dir",
            str(FX / "geo"),
            "--out",
            str(std_dir),
        ]
    )
    m_std = json.loads((std_dir / "MANIFEST.json").read_text(encoding="utf8"))
    assert validate.validate_manifest(m_std) == []
    assert {"ecdc_jrc_rmd", "oxcgrt", "gisco_nuts", "eurostat_lau_nuts", "who_phsm_taxonomy"} <= {
        s["id"] for s in m_std["data_sources"]
    }

    rules_json = tmp_path / "pansim" / "HU_stock_rules.json"
    cli.main(
        [
            "export-pansim",
            "--records",
            str(std_dir / "npi_standard_records.csv"),
            "--country",
            "HU",
            "--day0",
            "2020-09-23",
            "--out",
            str(rules_json),
        ]
    )
    m_exp = json.loads(rules_json.with_suffix(".manifest.json").read_text(encoding="utf8"))
    assert validate.validate_manifest(m_exp) == []
    assert validate.validate_pansim_rules(json.loads(rules_json.read_text(encoding="utf8"))) == []
