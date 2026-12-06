# Input Data Licences and Provenance

This document records the verified licensing terms, required attributions, and provenance constraints for every external data source consumed or referenced by `aurorai-npi`. The machine-readable registry lives in [`src/aurorai_npi/config/data_sources.yaml`](../src/aurorai_npi/config/data_sources.yaml) and is automatically embedded into every pipeline `MANIFEST.json`.

> **Policy:** Raw input datasets (`inputs/`) and generated pipeline outputs (`outputs/`) are **not committed** to this repository. Users fetch raw inputs directly from upstream publishers via `aurorai-npi fetch` and `aurorai-npi build-geography`. Only small CC BY 4.0 sample extracts required for automated unit and regression tests live under `tests/fixtures/` (documented in [`tests/fixtures/PROVENANCE.md`](../tests/fixtures/PROVENANCE.md)).

## Summary Matrix

| Source ID | Dataset / Resource | Publisher | Licence (SPDX) | Commercial OK | ShareAlike | Redistributed in Repo? |
|---|---|---|---|---|---|---|
| `ecdc_jrc_rmd` | ECDC-JRC Response Measures Database (archive 2022-10-01) | European Commission (JRC) & ECDC | `CC-BY-4.0` | Yes | No | Small test sample only (`tests/fixtures/rmd_sample.csv`) |
| `oxcgrt` | OxCGRT `covid-policy-dataset` (v1, 2020–2022) | Blavatnik School of Government, University of Oxford | `CC-BY-4.0` | Yes | No | Small test sample only (`tests/fixtures/oxcgrt_compact_HUN.csv`) |
| `pansim` | PanSim closure rules & location types | `github.com/reguly/pansim` | `CC-BY-4.0` | Yes | No | Small test fixture only (`tests/fixtures/pansim_HU_rules.json`) |
| `eurostat_lau_nuts` | EU-27 LAU-2021 to NUTS-2021 correspondence | Eurostat, European Commission | `CC-BY-4.0` | Yes | No | Small test subset only (`tests/fixtures/geo/lau_hierarchy.csv`) |
| `gisco_nuts` | GISCO `NUTS_AT_2021.csv` attribute table | Eurostat – GISCO | `CC-BY-4.0` | Yes | No | Small test subset only (`tests/fixtures/geo/nuts_2021.csv`) |
| `idescat_emex` | Idescat EMEX API v1 (Catalonia municipalities & comarques) | Institut d'Estadística de Catalunya | `CC-BY-4.0` | Yes | No | No (fetched on demand via `build-geography`) |
| `ksh_gazetteer` | KSH Gazetteer of Hungary 2021 (settlement to district, járás) | Hungarian Central Statistical Office | KSH reuse terms (to confirm) | Yes, with source | No | No (fetched on demand via `build-geography`) |
| `gisco_lau_boundaries`, `gisco_nuts_boundaries` | GISCO LAU 2021 and NUTS3 2021 boundaries, 1:1 million | Eurostat – GISCO, © EuroGeographics | GISCO / EuroGeographics terms | **No** | No | No (fetched with `build-geography --boundaries`; do not redistribute) |
| `who_phsm_taxonomy` | WHO PHSM Taxonomy (Annex 3, rev. 2025) | World Health Organization | **`CC-BY-NC-SA-3.0-IGO`** | **No** | **Yes** | Category names only in `config/npi_catalogue.csv` (see warning below) |

## Detailed Terms & Required Attributions

### 1. ECDC-JRC Response Measures Database (RMD)
* **URL:** `https://www.ecdc.europa.eu/sites/default/files/documents/ECDC_JRC_Response_Measures_Database_01-10-2022.xlsx`
* **DOI:** `10.2905/JRC.Q04RJN8`
* **Licence:** [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/) (ECDC & European Commission reuse policy).
* **Required attribution:**
  > *Dataset provided by ECDC based on data provided by public health authorities, scientific institutes or health care providers in the relevant reporting countries and/or by WHO.*
* **Caveat:** Third-party URLs cited in `URL_source` (news outlets, official gazettes) remain subject to their original publishers' rights.

### 2. Oxford COVID-19 Government Response Tracker (OxCGRT)
* **URL:** `https://github.com/OxCGRT/covid-policy-dataset`
* **Licence:** [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/).
* **Required citation:**
  > Hale, T., Angrist, N., Goldszmidt, R., Kira, B., Petherick, A., Phillips, T., Webster, S., Cameron-Blake, E., Hallas, L., Majumdar, S., & Tatlow, H. (2021). *A global panel database of pandemic policies (Oxford COVID-19 Government Response Tracker).* Nature Human Behaviour, 5, 529–538. `https://doi.org/10.1038/s41562-021-01079-8`

### 3. PanSim (`reguly/pansim`)
* **URL:** `https://github.com/reguly/pansim`
* **Licence:** [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/).
* **Scope note:** This toolkit consumes and emits PanSim closure-rule JSON files (`closuresFormat.h`). C++ simulator patches and extensions are maintained separately in the PanSim repository.

### 4. Eurostat LAU–NUTS 2021 & GISCO NUTS 2021 Attributes
* **URLs:**
  * `https://ec.europa.eu/eurostat/documents/345175/501971/EU-27-LAU-2021-NUTS-2021.xlsx`
  * `https://gisco-services.ec.europa.eu/distribution/v2/nuts/csv/NUTS_AT_2021.csv`
* **Licence:** [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/) under European Commission Decision 2011/833/EU.
* **Required attribution & disclaimer:**
  > *Source: Eurostat, European Commission (EU-27 LAU-2021 / GISCO NUTS 2021 attributes). Eurostat bears no responsibility for subsequent processing or use.*
* **Note on GISCO third-party terms:** EuroGeographics restrictions apply to boundary geometries (shapefiles/GeoJSON). By default this toolkit downloads **only** the non-geometric attribute code table `NUTS_AT_2021.csv`; the boundaries are fetched only with `build-geography --boundaries` (section 5b).

### 5. Idescat EMEX API (Catalonia)
* **URL:** `https://api.idescat.cat/emex/v1/`
* **Licence:** [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/) / Idescat Legal Notice (*Avís legal*).
* **Required attribution:**
  > *Source: created upon the basis of Idescat's own data (Institut d'Estadística de Catalunya).*
* **Conditions:** Include the date of extraction (recorded automatically in `MANIFEST.json`) and do not distort the meaning of the statistical data.

### 5a. KSH Gazetteer of Hungary (Helységnévtár)
* **URL:** `https://www.ksh.hu/docs/helysegnevtar/hnt_letoltes_2021.xlsx` (edition set by `--ksh-year`)
* **Usage:** settlement code to district (járás) code and name only, for the Hungarian intermediate level of `lau_hierarchy.csv` (`hungary_jaras_municipality.csv`).
* **Terms:** KSH data may be reused with the source acknowledged; confirm the current terms (`https://www.ksh.hu/adatfelhasznalasi_feltetelek`) before redistributing derived tables.
* **Required attribution:**
  > *Source: Hungarian Central Statistical Office (KSH), Gazetteer of Hungary 2021.*

### 5b. GISCO LAU and NUTS boundaries (EuroGeographics)
* **URLs:** `https://gisco-services.ec.europa.eu/distribution/v2/lau/geojson/LAU_RG_01M_2021_3035.geojson`, `https://gisco-services.ec.europa.eu/distribution/v2/nuts/geojson/NUTS_RG_01M_2021_3035_LEVL_3.geojson`
* **Usage:** downloaded only with `build-geography --boundaries` and read by `pansim-regions` to place PanSim locations in LAU (Türkiye: NUTS3) units. The files are filtered to the requested countries and stay under `inputs/` (not committed).
* **Terms:** the administrative boundaries derive from EuroGeographics data. GISCO grants their use on condition that they are **not used for commercial purposes** and that the source is acknowledged; the copyright notice must be visible on any publication using the data, including results that rest on a regions file.
* **Required attribution:**
  > *© EuroGeographics for the administrative boundaries.*

### 6. WHO PHSM Taxonomy (rev. 2025) — Non-Commercial / ShareAlike Warning
* **URL:** `https://www.who.int/activities/measuring-the-effectiveness-and-impact-of-public-health-and-social-measures`
* **Licence:** **[CC BY-NC-SA 3.0 IGO](https://creativecommons.org/licenses/by-nc-sa/3.0/igo/)** (Attribution – Non-Commercial – ShareAlike).
* **Usage in this toolkit:** Only short category labels (`who_l1`, `who_l2`, `who_settings`) are stored as crosswalk columns in `src/aurorai_npi/config/npi_catalogue.csv` and propagated to the `who_l2` field of standard records. The WHO taxonomy PDF itself is **not** redistributed.
* **Compliance note:** Because `CC-BY-NC-SA-3.0-IGO` restricts commercial use and imposes ShareAlike obligations on derivative adaptations of the taxonomy, any downstream commercial distribution or permissive-only republication must either obtain WHO permission or omit the `who_l1`, `who_l2`, and `who_settings` columns.

## Runtime Provenance (`MANIFEST.json`)

Every CLI stage (`extract`, `standardise`, `export-pansim`, `run-all`) writes a schema-validated `MANIFEST.json` (defined by [`src/aurorai_npi/schemas/provenance_manifest.schema.yaml`](../src/aurorai_npi/schemas/provenance_manifest.schema.yaml)) recording:

1. **Software identity:** package version (`aurorai-npi`), git commit hash (when inside a git checkout), and a combined SHA-256 digest of all package `config/` and `schemas/` files.
2. **Inputs:** exact file paths, byte sizes, SHA-256 digests, and source IDs.
3. **Upstream data sources:** resolved licence SPDX identifiers, commercial/ShareAlike flags, citations, and attribution texts from `config/data_sources.yaml`.
4. **Outputs:** generated file paths, byte sizes, SHA-256 digests, and record/rule counts.
5. **Record-level provenance:** every standard NPI record carries `record_id`, `source_dataset`, `source_url`, `rmd_l2`/`rmd_l3`, `ox_indicator`/`ox_level`/`ox_flag`, and per-regime `evidence`, `model`, `grounding_flags`, and `repair_flag`.
