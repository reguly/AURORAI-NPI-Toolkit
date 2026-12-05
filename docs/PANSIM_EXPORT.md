# PanSim export: semantics and decisions

PanSim closure-rule JSON (include/IO/inputFormats/closuresFormat.h): `{"rules":[{name, conditionType, threshold, threshold2, parameter, closeAfter, openAfter, locationTypesToClose}]}`.
The exporter writes `afterDays` rules only: `threshold = threshold2 = (start - day0)`, `openAfter = (end - start + 1)` days, `closeAfter = -1`.
Stock PanSim has 10 named rules (Masks, Curfew, HolidayMode, QuarantineImmune, LockdownNonvacc, QuarantinePolicy, SchoolAgeRestriction, ExposeToMutation, ReduceMovement, TestingProb); any other name closes the listed location types (the code throws at 10 or more types). The patch adds WorkplaceClosureSemantics, Teleworking, StayHomeAge, MasksSetting, AccessCertificate, Capacity, and throwing stubs HomeVisits, PublicTransport, StayHomeRiskGroup.

## Mapping (config/pansim_export_map.csv)

| npi_id | PanSim rule kind | Location types | Availability | Note |
|---|---|---|---|---|
| SOC-ENT | closure | 6 | stock | closure of cinema/theatre/concert type 6 (HU file encodes entertainment as type 6) |
| SOC-EVT | closure | 6,9 | stock | events: size-class types 6 and 9 |
| SOC-RST | closure | 5 | stock | restaurants/pubs: type 5; partial hours/outdoor/certificate not representable in stock |
| SOC-SHP | closure | 7,8 | stock | non-essential shops: types 7 and 8 (type 8 also holds gyms) |
| SOC-GYM | closure | 15 | patch+inputs | needs gym type 15 in locations; stock fallback is type 8 (use --gym-fallback-type 8) |
| SOC-REL | closure | 9 | stock | places of worship type 9 |
| SOC-VIS | closure | 22 | stock | visiting restrictions in care homes: type 22 (HU encoding) |
| SOC-ACC | closure | 16 | patch+inputs | accommodation type 16 must exist in inputs |
| SOC-SCH-HE | closure | 44 | stock | higher education: type 44 |
| SOC-SCH-DAY | school_age | 3,33 | stock | daycare/nursery closed -> SchoolAgeRestriction limit = min age of closed level |
| SOC-SCH-PRI | school_age | 3,33 | stock | primary closed -> age limit 6 (HU file also uses 3 when kindergartens close and 10 for upper-primary) |
| SOC-SCH-SEC | school_age | 3,33 | stock | secondary closed -> age limit 14 (HU file) |
| SOC-SCH | school_age | 3,33 | stock | level unspecified: age limit must be set by hand; default 3 = all schools |
| SOC-HOL | holiday | - | stock | HolidayMode: every day treated as Sunday for all agents |
| SOC-CUR | curfew | - | stock | Curfew HHMM-HHMM; windows starting 00:00-05:59 need the patch (curfew window fix) |
| SOC-STH | reduce_movement | - | stock | ReduceMovement fraction must be calibrated (not derivable from the legal text) |
| PPM-MSK | masks | - | stock | legacy Masks multiplier is inverted; MasksSetting (patch) needs recalibrated baseline |
| SOC-WRK-CLS | closure | 4,13 | patch | closing type 4/13 is a no-op for workers in stock PanSim; needs WorkplaceClosureSemantics + essential flags |
| SOC-WRK-TEL | teleworking | - | patch | Teleworking share (1 - on-site share) |
| SOC-ELD | stay_home_age | - | patch | StayHomeAge min-max |
| SOC-CRT | access_certificate | 5,6,15 | patch | AccessCertificate (immune only); types from regime settings |
| SOC-OCC | capacity | - | patch | Capacity share basis only; m2/max persons throw |
| ACF-QUA | quarantine_policy | 2 | stock | QuarantinePolicy level (0 none .. 4 + school) |
| ACF-TST | testing | - | stock | TestingProb vector must be calibrated |
| SEED-VAR | expose_mutation | - | stock | ExposeToMutation: variant seeding (other layer) |
| SOC-HVS | unsupported | - | throws | HomeVisits: mechanism undefined |
| SOC-PTR | unsupported | - | throws | PublicTransport: mechanism undefined |
| SOC-PTR-CAP | unsupported | - | throws | PublicTransport: mechanism undefined |
| SOC-CAP | unsupported | - | throws | gathering size caps need an occupancy counter |
| SOC-INT | unsupported | - | spec-only | regional/internal travel: needs region scope on rules |

Availability: `stock` works in unmodified PanSim; `patch` needs pansim_patch/pansim_npi_extension.patch; `patch+inputs` also needs location types 15 (gym) or 16 (accommodation) in the synthetic-population inputs; `throws` has no mechanism (the patch throws if such a rule is written); `spec-only` needs JSON-format changes (see docs/KNOWN_ISSUES.md).

## Decision order for every record (one report row per decision)

1. Record-only type (no entry in the export map, or grade E/X): skipped.
2. `enforcement == voluntary`: skipped (adherence is spec-only).
3. Sub-national scope (geo_nuts_level not 0): skipped, because PanSim rules are global (region scope is spec-only). Exception: `--sources pansim`.
4. Unsupported kind or availability `patch*` with `--target stock`: skipped with the reason (gym fallback: `--gym-fallback-type 8`).
5. OxCGRT flag 0 (targeted) records and OxCGRT school level 1-2 (levels unspecified): skipped.
6. Dates are clipped to `[day0, horizon_end]`; records ending before day 0 are skipped.
7. `Implementation == Partial` with `--partial-policy skip` (default): skipped unless the typed sub-restriction is representable (curfew hours; capacity share with `--target patched`).
8. Emission by kind (below).

## Kind semantics

* **closure**: intervals are united per location type (adjacent windows coalesce); types with identical windows share one rule `closure_<start>_<end>`. In stock PanSim closing type 4/13 does not keep workers home (known defect, see KNOWN_ISSUES), hence `patch`.
* **school_age**: records are swept into a non-overlapping ladder; in each period the lowest closed level wins (age limits: daycare 3, primary 6, secondary 14, unspecified 3; configurable via `ExportOptions.school_min_age`). The Hungarian file also uses 10; confirm age thresholds with the authors. Higher education closes type 44 (closure kind).
* **curfew**: one rule per dated regime of a record (`restricted_hours_from-until` as `HHMM-HHMM`); later start wins on overlap. Windows inside one calendar day (00:00-05:00) are skipped for the stock target because stock PanSim would confine agents all day; they are emitted for `--target patched`. Curfews targeted at an age or risk group are skipped.
* **masks, reduce_movement, testing, quarantine_policy, expose_mutation**: parameter must come from `--params` (calibration result) or from an explicit `pansim_params_json`. Legacy `Masks` multiplier above 1 models mask removal (inverted); `MasksSetting` (patched, `location_types` in params) needs a multiplier <= 1 and a baseline recalibrated without masks.
* **teleworking**: share = 1 - on-site share (extracted `capacity_percent`) or `params`. No essential-sector exemption.
* **stay_home_age**: `StayHomeAge min-max` from extracted ages; reserved shopping hours for older people are not a stay-home and are skipped.
* **access_certificate**: only vaccination/recovery certificates (immune-only access); negative-test access is not modelled.
* **capacity** (patched): closure-kind record with `mode=open_with_limits` and `capacity_percent` becomes `Capacity <share>` on the same location types. Only the share basis exists.

## Round trip

`ingest-pansim` expresses a PanSim rule file as typed records (generic closures are split by location type); `export --sources pansim --target patched` regenerates the rules. `validate --roundtrip` compares both after normalisation (closure names ignored, windows coalesced per type). The Hungarian file round-trips identically.

## Comparison with the Hungarian PanSim file

`validate --pansim-records` reports for each model rule the matching source record (same country and NPI type; school levels form one family; records overlapping the rule in time are preferred) and the start and end differences in days. Reference result for the 30 Hungarian rule records (`pansim_vs_source.csv` regenerated by the command): 8 start within one day, 5 start later than the source, 1 earlier, 4 have no source record overlapping in time, 12 have no source record of that type (variant seeding, holiday mode, testing, quarantine, places of worship). Follow-ups:

* cinemas/theatres (type 6): the model closes 42 days earlier than RMD entertainment-venue closure (2020-09-23 vs 2020-11-04);
* curfew: the model starts 7 days after RMD (2020-11-11 vs 2020-11-04, the RMD midnight-window curfew) and cannot express midnight windows without the patch;
* care homes (type 22): model closure ends 2021-04-28, RMD visit restrictions run to 2022-03-07;
* masks: the legacy rule starts 2022-03-07 with multiplier 1.25, the day the RMD mask mandate (2021-11-20 to 2022-03-07) ended, which supports the reading that the rule models mask removal;
* school ladder: the Hungarian file uses age limits 14, then 3, then 10 (spring 2021); the exporter, working from RMD levels, gives 14, 6 (one day), 3 and 14 again for 19 April to 9 May 2021. The age thresholds per level need confirming with the PanSim authors.
