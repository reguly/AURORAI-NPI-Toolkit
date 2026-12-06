# Pipeline and command reference

All paths are examples; run from the toolkit root. Offline reproduction needs no network and no LLM.

## 0. Inputs

```
aurorai-npi fetch --out inputs/raw --what rmd,oxcgrt-compact,oxcgrt-notes,pansim
aurorai-npi build-geography --out inputs/geography                 # HU,BE,ES,IT,TR; add --boundaries for pansim-regions
```
`fetch` retries on HTTP 429/502/503 (ECDC rate-limits). `oxcgrt-compact` is 44 MB and `oxcgrt-notes` 157 MB; `inputs/raw` already holds pilot-country extracts.

`build-geography` writes the regional hierarchy of the pilot countries (`--countries`, default `HU,BE,ES,IT,TR`):
`nuts_2021.csv` (every NUTS 2021 unit with name and level, Türkiye included) and `lau_hierarchy.csv` (one row per LAU:
NUTS0-3, national intermediate unit, LAU code and name, population 2021, DEGURBA). The intermediate level is the
Catalan comarca (Idescat, `--no-catalonia` to skip) and the Hungarian district, járás (KSH gazetteer `--ksh-year`,
default 2021, `--no-jaras` to skip). Belgian arrondissements and Italian provinces are NUTS3 themselves. Türkiye has
no LAU in the Eurostat/GISCO tables, so its finest level is the province (NUTS3). `--boundaries` also writes
`lau_boundaries.geojson` and `nuts3_boundaries.geojson` (GISCO 2021, 1:1 million, EPSG:3035, filtered to the
countries; downloads of 126 MB and 28 MB). The boundaries are EuroGeographics data: non-commercial use, and
"© EuroGeographics for the administrative boundaries" must accompany results derived from them.
Network hosts used: www.ecdc.europa.eu, raw.githubusercontent.com, ec.europa.eu, gisco-services.ec.europa.eu, api.idescat.cat, www.ksh.hu.

## 1. Extract parameters from notes

```
# offline (cache only; notes absent from the cache are listed in extraction_failed.csv)
aurorai-npi extract --rmd inputs/raw/ECDC_JRC_Response_Measures_Database_01-10-2022.xlsx --countries HU,BE,ES \
    --ox-notes-csv inputs/raw/oxcgrt_dated_notes_TUR.csv --cache inputs/cache/extraction_cache_dec2026.jsonl --trust-ids \
    --out outputs/run/npi_regimes.csv
# with an LLM (pip install anthropic; export ANTHROPIC_API_KEY=...). The model id is required and never hard-coded.
aurorai-npi extract ... --llm-model <model-id> --max-tokens 4000
```
`--trust-ids` reuses cache entries by id even when the note text hash differs (the reference cache has hashes for RMD notes only). Without it, a changed note is re-extracted.
New results are appended to the cache file, so re-runs only pay for new notes. OxCGRT notes come from the fullwithnotes files (`--ox-notes <files> --ox-countries TR --save-ox-notes table.csv`) or from the saved table.

## 2. Standardise

```
aurorai-npi standardise --rmd <xlsx> --ox-compact inputs/raw/OxCGRT_compact_national_pilots_HU_BE_ES_IT_TR_v1.csv \
    --countries HU,BE,ES,IT --ox-countries TR --regimes outputs/run/npi_regimes.csv --geo-dir inputs/geography --out outputs/run
```
Writes `npi_standard_records.csv`, `npi_regimes.csv`, `ox_level_intervals.csv`, `grade_summary.csv`.

## 3. Export to PanSim

```
aurorai-npi export-pansim --records outputs/run/npi_standard_records.csv --country HU --day0 2020-09-23 \
    --target stock --params examples/calibration_params.example.json --out outputs/run/pansim/HU_stock_rules.json
```
Options: `--target stock|typed` (`patched` is superseded and rejected), `--regional` (typed: sub-national records with a region scope), `--sources auto|rmd|oxcgrt|pansim`, `--partial-policy skip|full`, `--gym-fallback-type 8`, `--horizon-end`. The report `<out>.report.csv` has one row per decision (emitted/skipped, reason, rule kind, note). See docs/PANSIM_EXPORT.md.
`--day0` is the calendar date of simulation day 0 of the PanSim run you are targeting (Hungarian file: 2020-09-23, to be confirmed with the PanSim authors).

### Regions file for rules with a scope

Typed rules exported with `--regional` act on regions; PanSim learns which locations lie in which region from a
regions file (`--regions FILE`). `pansim-regions` builds it from the coordinates of a PanSim population:
```
aurorai-npi pansim-regions --locations <pansim>/inputRealExample/locations.json --country HU \
    --crs EPSG:23700 --axis-order yx --geo-dir inputs/geography --out outputs/run/pansim/szeged_regions.csv
```
Each location is placed in a LAU by point in polygon (Türkiye: NUTS3), and gets the full hierarchy, e.g.
`f4_722000_105800,33367;HU-jaras-075;HU333;HU33;HU3;HU`. Codes are spelled as in the standard records: LAU codes as
national codes, NUTS 2021 codes, and intermediate units as `<country>-<kind>-<id>` (`HU-jaras-075` is the Szegedi
district, KSH code; `ES-comarca-06` is Anoia, Idescat code). `--crs` is the CRS of the coordinates (EPSG:23700 is the Hungarian EOV grid, EPSG:4326 longitude and
latitude), and `--axis-order yx` says the first coordinate is the northing (PanSim's Szeged files write
`[northing, easting]`). If most locations fall outside the country, the command says so: check these two options.
Points outside every polygon (the 1:1 million boundaries are generalised) are snapped to the nearest LAU within
`--snap-km` (default 1); farther points are left out of the file and listed with `method = unassigned` in
`<out>.assignment.csv`, which records the unit, method and snap distance of every location. A manifest is written to
`<out>.manifest.json`. The file can hold any number of codes; the 64-code limit applies to the codes used by one rule
file, and PanSim rejects a rule code that no location has.

## 4. Reverse direction, validation, and schemas

```
aurorai-npi ingest-pansim --rules inputs/raw/pansim/closureJun6_real_later3_delta_omicronBA2_earlier8.json --country HU --day0 2020-09-23 --out outputs/run/HU_pansim_rules_as_records.csv
aurorai-npi validate --records outputs/run/npi_standard_records.csv \
    --pansim-records outputs/run/HU_pansim_rules_as_records.csv \
    --pansim-json outputs/run/pansim/HU_stock_rules.json \
    --manifest outputs/run/MANIFEST.json \
    --roundtrip inputs/raw/pansim/closureJun6_real_later3_delta_omicronBA2_earlier8.json \
    --country HU --day0 2020-09-23 --out outputs/run/validation
aurorai-npi schema --list
aurorai-npi schema --name npi_standard_record --format yaml
```
Exit code is non-zero on schema errors (records, PanSim closure-policy JSON, or `MANIFEST.json`) or a failed round trip. `pansim_vs_source.csv` lists, per PanSim rule, the nearest source record and the start-date difference in days. Every stage (`fetch`, `build-geography`, `extract`, `standardise`, `export-pansim`, `run-all`) writes a provenance `MANIFEST.json` recording file SHA-256 digests, config hash, package version, and upstream licences.

## 5. Everything at once

`aurorai-npi run-all --config examples/pipeline_config.reference.json` (extract, standardise, exports). `python scripts/reproduce_reference.py` runs it and compares with `outputs/reference/REFERENCE_SUMMARY.json`.
