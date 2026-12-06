# AURORAI NPI Toolkit

Import, text extraction, standardisation, schema validation, and PanSim closure-policy export of non-pharmaceutical interventions (NPIs) for AURORAI WP4 (PPKE, task T4.4).
Pilot countries: Hungary (primary), Belgium, Spain (Catalonia/Anoia), Türkiye; Italy for COVID only.

**Status: v0.1.0.** 54 automated tests pass across schema validation, provenance tracking, extraction, geography, PanSim export, and lossless round-trip checks.

## What it does

```
  raw sources                 aurorai-npi                              outputs
  ECDC-JRC RMD (xlsx)  ->  ingest + geography  ->  standard records  ->  npi_standard_records.csv (schema v1)
  OxCGRT (csv, notes)  ->  text extraction     ->  (YAML schemas)    ->  PanSim closure-policy JSON + export report
  PanSim rule files    ->  ingest-pansim       ->  validate          ->  MANIFEST.json (SHA-256 + licences)
```

1. **Import**: ECDC-JRC Response Measures Database (RMD) archive, OxCGRT national data and dated notes, PanSim closure-rule files.
2. **Extract**: structured parameters (curfew hours, closing times, certificates, density, capacity, size caps, age, scope) from free-text notes with an LLM (tool-schema output), atomic JSONL cache, deterministic repairs, and grounding audit. Offline mode serves everything from the cache.
3. **Standardise**: canonical NPI types (`config/npi_catalogue.csv`), WHO PHSM level-2 vocabulary, NUTS/LAU geography, typed intensity regimes, PanSim representability grade A–E/X.
4. **Formal YAML Schemas**: JSON Schema (Draft 2020-12) definitions authored in YAML under [`src/aurorai_npi/schemas/`](src/aurorai_npi/schemas/) covering standard NPI records, typed regimes, PanSim closure-policy JSONs, and provenance manifests.
5. **Export**: PanSim closure-policy JSON plus a per-record export decision report. `--target stock` writes legacy rules (every PanSim version); `--target typed` writes typed rules for PanSim with typed interventions (partial measures, teleworking, targeted stay-home, certificates, capacity limits, opening hours, and with `--regional` sub-national records with a region scope). Calibration parameters (mask multiplier, `ReduceMovement` fraction, testing vector) are never invented: supply them explicitly. See docs/PANSIM_EXPORT.md.
6. **Provenance & Validation**: every pipeline stage emits a schema-validated `MANIFEST.json` recording input/output SHA-256 digests, config hash, package version, git commit, and upstream dataset licences (`docs/DATA_LICENSES.md`).

## Quick start

```bash
pip install -e ".[dev]"                 # Python >= 3.10
pytest -v                               # 54 tests, offline, no LLM required
ruff check src tests scripts && mypy    # lint & type check
aurorai-npi --version
aurorai-npi schema --list               # inspect bundled formal YAML schemas
```

Raw input datasets (`inputs/`) and generated outputs (`outputs/`) are **not committed** to this repository. Fetch them locally with:

```bash
aurorai-npi fetch --out inputs/raw --what rmd,oxcgrt-compact,pansim
aurorai-npi build-geography --out inputs/geography --boundaries   # HU,BE,ES,IT,TR hierarchy + boundaries
```

See [`docs/PIPELINE.md`](docs/PIPELINE.md) for the full command reference (`fetch`, `build-geography`, `extract`, `standardise`, `export-pansim`, `pansim-regions`, `ingest-pansim`, `validate`, `schema`, `run-all`).

## Directory map

| Path | Content |
|---|---|
| `src/aurorai_npi/` | package: `common`, `ingest`, `geography`, `extract`, `standardise`, `export_pansim`, `validate`, `provenance`, `cli` |
| `src/aurorai_npi/schemas/` | formal JSON Schema (Draft 2020-12) definitions in YAML: `npi_standard_record`, `npi_regime`, `pansim_closure_rules`, `provenance_manifest` |
| `src/aurorai_npi/config/` | single-source-of-truth CSV/JSON/YAML tables: NPI catalogue, RMD/OxCGRT/PanSim mappings, geography names, ISO maps, `data_sources.yaml` licence registry |
| `tests/` | pytest suite (54 tests) + small CC BY 4.0 test fixtures (see [`tests/fixtures/PROVENANCE.md`](tests/fixtures/PROVENANCE.md)) |
| `examples/` | pipeline config and calibration-parameter template |
| `scripts/` | offline reference reproduction helper (`reproduce_reference.py`, requires local `inputs/` and `outputs/reference/`) |
| `docs/` | architecture, pipeline, schema v1, data sources, verified data licences (`DATA_LICENSES.md`), PanSim export semantics, LLM extraction, known issues |
| `NOTICE` | third-party upstream data attributions and WHO PHSM licence notice |

## Principles & Licences

* **Open data with provenance:** every upstream source is tracked in `config/data_sources.yaml` and emitted in `MANIFEST.json`. All raw inputs (ECDC-JRC RMD, OxCGRT, PanSim, Eurostat/GISCO, Idescat) are **CC BY 4.0**; WHO PHSM taxonomy category names carry **CC BY-NC-SA 3.0 IGO** (see [`docs/DATA_LICENSES.md`](docs/DATA_LICENSES.md) and [`NOTICE`](NOTICE)).
* **Typed intensity:** OxCGRT ordinal levels are provenance, never model parameters; missing always means "not stated".
* **No silent drops:** every record gets an explicit export decision (`emitted` or `skipped` with reason).
* **No invented calibration parameters:** calibration outputs must be supplied via `--params`.
* **Auditable extraction:** every LLM-derived value keeps its verbatim evidence quote, repair flag, and grounding audit flag.
