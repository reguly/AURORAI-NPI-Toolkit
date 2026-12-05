# Test Fixtures Provenance

All files in `tests/fixtures/` are small, minimal subsets used strictly for offline unit, schema, gold-set, and PanSim round-trip regression tests in CI. Every upstream dataset represented here is licensed under **CC BY 4.0**. Full raw inputs are **not** stored in git; fetch them locally via `aurorai-npi fetch` and `aurorai-npi build-geography`.

| File | Upstream Source | Licence | Scope / Modification |
|---|---|---|---|
| `rmd_sample.csv` | ECDC-JRC Response Measures Database (archive 2022-10-01), DOI `10.2905/JRC.Q04RJN8` | `CC-BY-4.0` | Small subset of Hungary and Catalonia/Anoia (Spain) rows exported to CSV. *"Dataset provided by ECDC based on data provided by public health authorities, scientific institutes or health care providers in the relevant reporting countries and/or by WHO."* |
| `oxcgrt_compact_HUN.csv` | OxCGRT `covid-policy-dataset` (`OxCGRT_compact_national_v1.csv`, Hale et al. 2021) | `CC-BY-4.0` | National rows for Hungary (`HUN`) only. |
| `pansim_HU_rules.json` | PanSim (`github.com/reguly/pansim`, `closureJun6_real_later3_delta_omicronBA2_earlier8.json`) | `CC-BY-4.0` | Hungarian closure policy JSON used for lossless round-trip verification. |
| `geo/nuts_2021.csv` | Eurostat GISCO `NUTS_AT_2021.csv` | `CC-BY-4.0` | Non-geometric NUTS 2021 attribute code subset for pilot countries. Source: Eurostat – GISCO. |
| `geo/lau_hierarchy.csv` | Eurostat `EU-27-LAU-2021-NUTS-2021.xlsx` | `CC-BY-4.0` | LAU-to-NUTS3 subset for pilot test lookups. Source: Eurostat, European Commission (no liability for downstream use). |
| `extraction_cache_sample.jsonl` | Derived from `rmd_sample.csv` notes | `CC-BY-4.0` | Cached structured regime extractions corresponding to `rmd_sample.csv` for deterministic offline testing. |
| `gold_hu.csv` | Hand-labelled from Hungarian `rmd_sample.csv` notes (AURORAI WP4) | `CC-BY-4.0` | 17 gold-standard field assertions for regression-testing the extractor and deterministic repairs. |
