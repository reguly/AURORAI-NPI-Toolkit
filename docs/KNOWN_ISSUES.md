# Known issues, limits and open questions

## Data and extraction
1. **132 notes have no extraction result in the reference cache**: 78 long RMD notes (mostly Spanish "Closure of public spaces") that hit the output limit, and 54 Turkish OxCGRT notes that returned no regime. List: `outputs/reference/extraction_failed.csv`. Fix: `extract --llm-model <id> --max-tokens 4000` (HANDOFF_TASKS P1).
2. **Italy has no text extraction** (560 records, no regimes) and no Italian notes in the cache.
3. **The gold set is Hungarian only** (17 fields). No accuracy estimate exists for ES, BE, TR extraction.
4. **141 regimes carry grounding flags** (numbers or times not found in the source text): review before use. Most are false positives (thousands separators, number words).
5. **The reference cache is from the December 2026 run**, which used a small and a larger model. 10 regimes had the "open until" repair applied before caching, so `repair_flag` is empty in the reference output; new extractions get it set.
6. **Place-name resolution is partial**: 13 Spanish and 20 Italian local/regional records resolve fully to LAU codes. Ambiguous names, unusual "X y Y" constructs and descriptions such as "35 towns in Spain" stay in `lau_names_unresolved`; homonyms are never guessed. Türkiye has no sub-national records (OxCGRT is national only, RMD has no Türkiye) and no LAU table.
7. **OxCGRT levels are ordinal summaries**: school closing level 1-2 does not say which levels close, so the exporter skips such intervals unless levels are extracted from notes.
8. **No compliance data for Hungary, Belgium or Türkiye.** The Imperial/YouGov tracker covers ES, IT and BR only, so adherence (voluntary, partial) is a parameter to choose, not a measurement. Do not use the CoMix aggregation attempted earlier (unreliable).
9. RMD ends 2022-09-30 and OxCGRT 2022-12-31; `horizon_end` defaults to 2022-12-31.

## PanSim (stock source read on reguly/pansim main, December 2026)
1. **Workplace closure is a no-op for workers**: the closed-destination test is skipped for the workplace type in both event-selection branches.
2. **Curfew acts only at the single step equal to curfewBegin** and confines agents until midnight; windows starting 00:00-05:59 cannot be represented. `curfewEnd` only matters for shift workers.
3. **The Masks rule is inverted**: it multiplies infectiousness of all non-home locations by the parameter while active. The HU file uses 1.25 from 2022-03-07, the day the RMD mask mandate ended. All mask setups need recalibration under a setting-scoped rule.
4. Location `capacity` is loaded but unused; gyms share type 8 with shops; there is no transport, accommodation or home-visit mechanism; rules are global (no geography).
5. Questions for the PanSim authors: is the workplace exemption intentional; what was the 1.25 mask rule meant to do; day 0 of the Hungarian file (rule thresholds match 2020-09-23, README `--startDate 267` would give 24 Sep); age thresholds per school level.
6. **The patch has not been compiled.** It applies cleanly (`git apply --check`) to reguly/pansim main and was checked for bracket balance only (no C++ compiler in the authoring sandbox). Stock setters (`toggleCurfew`, `setSchoolAgeRestriction`) live in `include/simulation.h` as one-line forwards; the patch puts its setters in the movement policy class. `curfewBegin`/`curfewEnd` are converted from minutes to time steps in `planLocations`: check `curfewStaySteps` against that conversion.
7. Spec-only (needs changes to `closuresFormat.h` / `locationsFormat.h`): region scope, opening-hours windows, channel limits, adherence. The rule struct has exactly eight fields (name, conditionType, threshold, threshold2, parameter, closeAfter, openAfter, locationTypesToClose), which is why new rules are driven by `parameter` strings.

## Toolkit
1. The exporter writes `afterDays` rules only (no `hospitalizedFraction` / `newDeadFraction`).
2. School age thresholds (daycare 3, primary 6, secondary 14) are defaults, not facts.
3. Regional exports (Catalonia, Anoia) are skipped until PanSim has region scope.
4. The WHO PHSM vocabulary is stored as level-2 names only; the mapping of all 50 types to WHO settings is partial.
