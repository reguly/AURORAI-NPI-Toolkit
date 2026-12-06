# PanSim export: semantics and decisions

`export-pansim` writes a PanSim closure-rule file (`--closures`) and a report with one decision per record. Two targets, matching the two rule formats PanSim reads (PanSim `docs/INTERVENTIONS.md`):

| Target | Rule format | PanSim version | Adds |
|---|---|---|---|
| `stock` (default) | legacy rules: `{name, conditionType, threshold, threshold2, parameter, closeAfter, openAfter, locationTypesToClose}` | every version | - |
| `typed` | typed rules: `{"type": ..., "name": ..., "trigger": {"type": "dateRange", "startDay", "durationDays"}, named members}` | PanSim with typed interventions (branch `npi-extension` and later) | closures that keep workers of non-essential workplaces home; curfews inside one day (00:00-05:00); setting-scoped masks; teleworking; age-targeted stay-home; access certificates; capacity limits; opening hours (closing hours of venues); with `--regional`, sub-national records with a region scope; an adherence share for voluntary measures |

The former `patched` target (rule names `Teleworking`, `Capacity`, `StayHomeAge`, ... for the untested NPI extension patch) is **superseded and rejected**: the patch was replaced by typed rules in PanSim, and PanSim reads those names as generic closures, so a `Capacity` rule on type 5 would close restaurants instead of limiting them.

Legacy rules: PanSim has 10 named rules (Masks, Curfew, HolidayMode, QuarantineImmune, LockdownNonvacc, QuarantinePolicy, SchoolAgeRestriction, ExposeToMutation, ReduceMovement, TestingProb); any other name closes the listed location types (at most 9 per rule). The exporter writes `afterDays` rules: `threshold = threshold2 = (start - day0)` (`threshold2` is the variant index for ExposeToMutation), `openAfter = (end - start + 1)` days, `closeAfter = -1`. Typed rules use `dateRange` triggers with the same days.

Validation: `aurorai-npi validate --pansim-json <file>` checks either format against `schemas/pansim_closure_rules.schema.yaml`. The authoritative check is PanSim's rule reader (`npiReaderTests <file>` in a PanSim build with tests). The typed Hungarian export of the reference run and a regional Spanish export (260 rules, 26 region codes) both pass it and run in PanSim. Regions file check on the Szeged population (81,411 locations, `pansim-regions --crs EPSG:23700 --axis-order yx`): all locations placed (81,374 in Szeged 33367), and in a one-week PanSim run, rules act only on their regions: venues (types 5, 6, 10) closed with scope `33367` empty in Szeged only while that rule is active, and not by a rule scoped to `13383;34245` (Domaszék, Algyő); a curfew scoped to `13383` and one scoped to `HU-jaras-074` (Mórahalmi district) confine only the agents living there; universities closed with scope `HU333` keep only their staff (a worker stays home from a closed workplace only while a rule listing type 4 is active). A code absent from the file stops PanSim with an error.

## Mapping (config/pansim_export_map.csv)

| npi_id | Rule kind | Location types | Availability | Typed rule | Note |
|---|---|---|---|---|---|
| SOC-ENT | closure | 6 | stock | closeLocations | cinema/theatre/concert type 6 (HU encoding) |
| SOC-EVT | closure | 6,9 | stock | closeLocations | events: size-class types 6 and 9 |
| SOC-RST | closure | 5 | stock | closeLocations; partial: capacityLimit, openingHours, accessCertificate | restaurants/pubs: type 5 |
| SOC-SHP | closure | 7,8 | stock | closeLocations | non-essential shops: types 7 and 8 (type 8 also holds gyms) |
| SOC-GYM | closure | 17 | typed+inputs | closeLocations | needs gym type 17 in the inputs (15 is PanSim's tourist/commuter box); fallback `--gym-fallback-type 8` |
| SOC-REL | closure | 9 | stock | closeLocations | places of worship type 9 |
| SOC-VIS | closure | 22 | stock | closeLocations | care-home visiting restrictions: type 22 (HU encoding) |
| SOC-ACC | closure | 16 | typed+inputs | closeLocations | accommodation type 16 must exist in the inputs |
| SOC-SCH-HE | closure | 44 | stock | closeLocations | higher education: type 44 |
| SOC-SCH-DAY / -PRI / -SEC / SOC-SCH | school_age | 3,33 | stock | schoolAgeLimit | age limit = lowest age of the closed level (3, 6, 14; unspecified: by hand, default 3) |
| SOC-HOL | holiday | - | stock | holidayMode | every day treated as Sunday |
| SOC-CUR | curfew | - | stock | curfew | windows inside one day only with `typed` |
| SOC-STH | reduce_movement | - | stock | reduceMovement | fraction must be calibrated |
| PPM-MSK | masks | - | stock | masks (with `location_types`) or masksLegacy | legacy multiplier is inverted; setting-scoped masks need a recalibrated baseline |
| SOC-WRK-CLS | closure | 4,13 | typed | closeLocations with enforceForWorkers | needs essential flags on workplaces |
| SOC-WRK-TEL | teleworking | - | typed | teleworking | share = 1 - on-site share; essential workplaces exempt |
| SOC-ELD | stay_home_age | - | typed | stayHome | target ages; allowed location types from `--params` |
| SOC-CRT | access_certificate | 5,6,17 | typed | accessCertificate | vaccinated, or vaccinated or recovered |
| SOC-OCC | capacity | - | typed | capacityLimit | share basis only |
| ACF-QUA | quarantine_policy | 2 | stock | quarantinePolicy | level 0-4 |
| ACF-TST | testing | - | stock | testingProbabilities | six probabilities, calibrated |
| SEED-VAR | expose_mutation | - | stock | seedVariant | needs the variant index in `--params` |
| SOC-HVS, SOC-PTR, SOC-PTR-CAP, SOC-CAP | unsupported | - | none | - | no mechanism in PanSim (home visits, public transport, gathering size caps) |
| SOC-INT | unsupported | - | none | - | regional travel restrictions: PanSim has regional rules but no travel between regions |

Availability: `stock` works with both targets; `typed` needs `--target typed`; `typed+inputs` also needs location types 17 (gym) or 16 (accommodation) in the synthetic-population inputs (type 15 is taken: the stock inputs use it for the tourist and commuter boxes); `none` has no PanSim mechanism.

## Decision order for every record (one report row per decision)

1. Record-only type (no entry in the export map, or grade E/X): skipped.
2. Unsupported kind (availability `none`): skipped with the reason.
3. `enforcement == voluntary`: skipped, except with `--target typed` for curfew, stay-home and certificate records when `--params` gives an `adherence` share for the NPI.
4. Sub-national scope (`geo_nuts_level` not 0): skipped, except with `--target typed --regional` for kinds whose typed rule takes a scope (closures and their partial forms, curfew, stay-home, teleworking, masks with location types, certificates, capacity). The record's `geo_code` (one or more codes, `;`-separated) becomes `scope.regions`. PanSim then needs `--regions`, a CSV mapping its location IDs to those codes: `aurorai-npi pansim-regions` writes it from the location coordinates, spelling codes as the records do (LAU national codes, NUTS 2021 codes, `HU-jaras-<id>`, `ES-comarca-<id>`; docs/PIPELINE.md). A rule file may use at most 64 distinct codes: the CLI lists the codes and warns above that. Kinds with a global state in PanSim (school age, holiday, testing, quarantine, reduced movement) stay skipped. Exception for both: `--sources pansim`.
5. Availability `typed*` with `--target stock`: skipped with the reason (gym fallback: `--gym-fallback-type 8`).
6. OxCGRT flag 0 (targeted) records and OxCGRT school level 1-2 (levels unspecified): skipped.
7. Dates are clipped to `[day0, horizon_end]`; records ending before day 0 are skipped.
8. `Implementation == Partial` with `--partial-policy skip` (default): with `--target stock`, skipped unless the restriction is curfew hours. With `--target typed`, a partial closure becomes the typed rules of its representable sub-restrictions: a capacity share becomes `capacityLimit`; closing hours become `openingHours` (one rule per dated regime); a vaccination or recovery certificate becomes `accessCertificate`. If none is representable (e.g. outdoor-only service), it is skipped.
9. Emission by kind (below).

## Kind semantics

* **closure**: intervals are united per location type (adjacent windows coalesce); types with identical windows share one rule `closure_<start>_<end>`. With `typed`, this is done per region scope (rule names get the codes as a suffix), there is no 9-type limit, and a closure listing the work type keeps workers of non-essential workplaces home (`enforceForWorkers`). Closing type 4 with `stock` has no effect on workers in PanSim, hence availability `typed` for SOC-WRK-CLS.
* **school_age**: records are swept into a non-overlapping ladder; in each period the lowest closed level wins (age limits: daycare 3, primary 6, secondary 14, unspecified 3; configurable via `ExportOptions.school_min_age`). The Hungarian file also uses 10; confirm age thresholds with the PanSim authors. Higher education closes type 44 (closure kind).
* **curfew**: one rule per dated regime of a record; a later start ends the previous curfew (per region scope with `typed`). Windows inside one calendar day (00:00-05:00) are skipped for `stock`, because legacy PanSim curfews would confine agents all day; `typed` writes them. Curfews targeted at an age or risk group are skipped (PanSim has no age-targeted curfew window). With `typed`, regional curfews apply side by side: PanSim gives each agent the last listed active curfew of its home region.
* **masks, reduce_movement, testing, quarantine_policy, expose_mutation**: the parameter must come from `--params` (calibration result) or an explicit `pansim_params_json`. The legacy masks multiplier above 1 models mask removal (inverted). With `typed`: masks with `location_types` in `--params` become the setting-scoped `masks` rule (multiplier <= 1, baseline recalibrated without masks), otherwise `masksLegacy`. Testing probabilities need six values. `quarantinePolicy` and `testingProbabilities` revert to the command-line values when they end. ExposeToMutation / `seedVariant` needs `variant` in `--params`; the stock rule carries it in `threshold2`.
* **teleworking** (typed): share = 1 - on-site share (extracted `capacity_percent`) or `--params share`; workers of essential workplaces are exempt.
* **stay_home_age** (typed): `stayHome` with the extracted ages (`ageMin`, `ageMax`); `allowLocationTypes` from `--params allow_location_types` (default none: only home); risk groups need precondition ids in `--params preconditions`. Reserved shopping hours for older people are not a stay-home and are skipped.
* **access_certificate** (typed): vaccination certificates become `requires: vaccinated`; with a recovery certificate as well, `vaccinatedOrRecovered`. Negative-test access is not modelled.
* **capacity** (typed): `capacityLimit` with the extracted share, on the record's or `--params` location types. Only the share basis exists.

## Round trip

`ingest-pansim` expresses a legacy PanSim rule file as typed records (generic closures are split by location type; ExposeToMutation keeps its variant); `export --sources pansim --target stock` regenerates the rules. `validate --roundtrip` compares both after normalisation (closure names ignored, windows coalesced per type). The Hungarian file round-trips identically. Typed rule files cannot be ingested (they already carry named parameters); `ingest-pansim` rejects them with that message.

## Comparison with the Hungarian PanSim file

`validate --pansim-records` reports for each model rule the matching source record (same country and NPI type; school levels form one family; records overlapping the rule in time are preferred) and the start and end differences in days. Reference result for the 30 Hungarian rule records (`pansim_vs_source.csv` regenerated by the command): 8 start within one day, 5 start later than the source, 1 earlier, 4 have no source record overlapping in time, 12 have no source record of that type (variant seeding, holiday mode, testing, quarantine, places of worship). Follow-ups:

* cinemas/theatres (type 6): the model closes 42 days earlier than RMD entertainment-venue closure (2020-09-23 vs 2020-11-04);
* curfew: the model starts 7 days after RMD (2020-11-11 vs 2020-11-04, the RMD midnight-window curfew); the midnight window can be written with `--target typed`;
* care homes (type 22): model closure ends 2021-04-28, RMD visit restrictions run to 2022-03-07;
* masks: the legacy rule starts 2022-03-07 with multiplier 1.25, the day the RMD mask mandate (2021-11-20 to 2022-03-07) ended, which supports the reading that the rule models mask removal;
* school ladder: the Hungarian file uses age limits 14, then 3, then 10 (spring 2021); the exporter, working from RMD levels, gives 14, 6 (one day), 3 and 14 again for 19 April to 9 May 2021. The age thresholds per level need confirming with the PanSim authors.
