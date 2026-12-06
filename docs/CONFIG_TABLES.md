# Configuration tables (src/aurorai_npi/config)

All mappings are data, not code. Edit the CSVs, run the tests, regenerate the outputs.

| File | Purpose | Edit when |
|---|---|---|
| `npi_catalogue.csv` | 50 canonical NPI types: label, WHO PHSM L1/L2/settings, OxCGRT and RMD crosswalk text, PanSim mechanism text, `grade_code` (A-E,X), v0 and v1 grades, `v1_mechanism_status`, standard parameters, conversion notes, data gaps | a PanSim mechanism is implemented (change grade and mechanism status), or a type is added |
| `rmd_to_npi.csv` | RMD (level 2, level 3) -> npi_id; `match` exact|wildcard (`*`); `refine` (`hours->SOC-CUR`: a stay-at-home record with extracted curfew hours becomes SOC-CUR) | RMD terminology changes or a pair is mis-mapped |
| `oxcgrt_map.csv` | OxCGRT indicator and level -> npi_id | OxCGRT semantics change |
| `pansim_export_map.csv` | npi_id -> PanSim rule kind, location types, default parameter, availability | PanSim gains a mechanism |
| `pansim_location_types.json` | stock location type ids (15: tourist/commuter boxes) and the proposed 16 (accommodation) and 17 (gym) | location types change |
| `geo_name_map.csv` | RMD sub-national names (ES autonomous communities, BE provinces/regions, IT regions) -> NUTS code | new country or name variants |
| `country_iso2.json` | RMD country name -> ISO2 | never |
| `conversion_rules_documented.csv` | documentation of OxCGRT level conversion (not read by code) | for reference |

Grades: A represented by an explicit PanSim rule; B proxy or coarse; C missing but should be added; D missing, optional; E handled by another layer (importation seeding, health-system inputs); X out of scope, record only. Grades are shares of recorded measures, not epidemiological weight.
