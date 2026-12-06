# Standard NPI record, schema v1

> **Formal machine-readable schemas (JSON Schema Draft 2020-12 in YAML):**
> * [`src/aurorai_npi/schemas/npi_standard_record.schema.yaml`](../src/aurorai_npi/schemas/npi_standard_record.schema.yaml) — canonical record schema & CSV column order (`x-tabular`)
> * [`src/aurorai_npi/schemas/npi_regime.schema.yaml`](../src/aurorai_npi/schemas/npi_regime.schema.yaml) — typed intensity regime schema (referenced via `$ref`)
> * [`src/aurorai_npi/schemas/pansim_closure_rules.schema.yaml`](../src/aurorai_npi/schemas/pansim_closure_rules.schema.yaml) — PanSim simulator closure-policy JSON schema
> * [`src/aurorai_npi/schemas/provenance_manifest.schema.yaml`](../src/aurorai_npi/schemas/provenance_manifest.schema.yaml) — run provenance `MANIFEST.json` schema
>
> Inspect or export any schema as YAML or JSON with `aurorai-npi schema --name <name> --format yaml|json`.

One record = one measure (RMD row) or one constant-level interval (OxCGRT) or one PanSim rule. Intensity lives in `regimes_json` as typed parameters. The column list is `aurorai_npi.standardise.RECORD_COLUMNS`; `aurorai_npi.validate.validate_records` enforces the formal YAML schema via `jsonschema` (Draft 2020-12) alongside semantic checks.

## Record fields

| Field | Type | Meaning |
|---|---|---|
| record_id | string | Unique id. RMD: <ISO2>-RMD-<MeasureId>; OxCGRT intervals: <ISO2>-OX-<indicator>-<nnn>; PanSim rules: <ISO2>-PS<nn>-<npi_id> |
| npi_id | string | Canonical NPI type from config/npi_catalogue.csv (47+3 rows); the join key for everything downstream |
| label | string | Human label of npi_id |
| who_l2 | string | WHO PHSM taxonomy second-level category (rev. 2025). Licence CC BY-NC-SA 3.0 IGO: only category names are stored, not the PDF |
| country | ISO2 | Country (NUTS0 for Greece is EL) |
| granularity | enum | event (RMD, dated measure) | ordinal level interval (OxCGRT) | model_input (PanSim rule file) |
| source_dataset | string | Source name/version |
| source_url | string | URL of the legal act / news item (RMD URL_source) or repository |
| rmd_l2 / rmd_l3 | string | ECDC-JRC RMD response-measure levels 2 and 3 (provenance + crosswalk key) |
| ox_indicator / ox_level / ox_flag | string/int | OxCGRT indicator, ordinal level, flag (provenance ONLY: never use as a model parameter) |
| start / end | ISO date | Inclusive dates. end may be empty (open-ended) |
| status | string | observed | as encoded in PanSim file |
| enforcement | enum | mandatory | voluntary | unspecified | model_input |
| implementation | enum | Full | Partial (RMD); empty for OxCGRT |
| target_group | string | RMD target group(s) or general population / targeted (OxCGRT flag 0) |
| partial_kind | string | ; separated families of typed sub-restrictions found in the regimes: hours, channel, access, density, capacity, size_cap, scope, target |
| partial_unspecified | bool | True when implementation is Partial but no typed sub-restriction was found. Do NOT guess what partial means |
| geo_level | enum | National | Regional | Local (RMD Geo_level) |
| nuts0..nuts3 | string | NUTS 2021 codes of the coarsest unit that exactly covers the scope (filled up to that level) |
| geo_code | string | The code of that unit: NUTS code, or ; separated LAU codes (national municipality codes, GISCO 2021) |
| geo_scheme | string | NUTS2021 | LAU (national code, GISCO 2021) |
| geo_nuts_level | 0|1|2|3|LAU | Level of geo_code |
| geo_area | string | Original RMD free text |
| geo_resolution_needed | string | Why the scope could not be pinned to codes (unmapped name, unresolved places, missing region name) |
| lau_codes_resolved / lau_names_unresolved | string | Partial LAU resolution of free-text places; leftovers need manual or LLM resolution |
| pansim_grade | A-E,X | A represented; B proxy/coarse; C missing but should be added; D missing, optional; E handled by another layer; X out of scope (record only). From config/npi_catalogue.csv |
| mechanism_status | string | What PanSim can do today (from `npi_catalogue.csv`): stock / typed rule / not representable / other layer |
| regimes_json | JSON list | Typed parameters, one object per dated regime (see below) |
| pansim_params_json | JSON | Explicit PanSim parameters for model_input records (curfew window, age limit, location types, raw parameter) |

## Regime fields (`regimes_json`, flat copy in `npi_regimes.csv`)

All regime values come from text. Missing means "not stated in the text", never "unrestricted".

| Field | Type | Meaning |
|---|---|---|
| date_from | ISO date | Start of this regime if the text gives a date |
| mode | enum | closed | open_with_limits | open | recommended | not_stated |
| restricted_hours_from / until | HH:MM | Daily window in which the activity is NOT allowed (curfew, closing time). A window with from < until lies inside one calendar day (e.g. 00:00-05:00) |
| reserved_hours_from / until | HH:MM | Window reserved for a target group (e.g. shopping hour for 65+) |
| channel_limit | enum | none | takeaway_only | outdoor_only | remote_or_online_only | other |
| access_condition | list | vaccination_certificate | recovery_certificate | negative_test | other_certificate |
| density_m2_per_person | number | m2 per person |
| capacity_percent | number | Permitted share of normal capacity, 0-100 (basis share_of_capacity). Basis is implied by the field: density = m2_per_person, group_size_max = max_persons |
| group_size_max | int | Max persons (0 = all such events banned) |
| age_min / age_max | int | Target group age range |
| risk_group | string | Named risk group |
| education_levels | list | daycare | primary | secondary | higher_education | all |
| sectors | list | Named economic sectors |
| settings | list | WHO PHSM setting values |
| geographic_scope | string | Places named in the note |
| min_municipality_population | int | Applies only to municipalities above this population |
| exemptions | list | Exempted groups/cases |
| evidence | string | Verbatim supporting quote |
| grounding_flags | string | Numbers/times not found in the source text: review |
| repair_flag | string | Deterministic repair applied (closing_time_phrased_as_open_until) |
| extra_json | JSON | Stray keys returned by the model, kept but unused |
| model | string | Extractor that produced the regime |

## Design rules

1. OxCGRT ordinal levels are provenance, not model parameters.
2. Capacity is a typed limit; its basis is the field used (share of capacity, m2 per person, max persons) plus attendance share (schools) and on-site workforce share (teleworking), which are stored in `capacity_percent` with the NPI type telling which.
3. Partial is a set of typed sub-restrictions plus an adherence factor (adherence is spec-only: no field yet).
4. Geography is a hierarchy: NUTS0 > NUTS1 > NUTS2 > NUTS3 > custom intermediate (Catalan comarca) > LAU. A record carries the coarsest unit that exactly covers its scope.
