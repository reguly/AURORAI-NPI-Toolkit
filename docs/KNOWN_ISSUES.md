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

## PanSim (status 6 December 2026)
The PanSim side was implemented in PanSim itself, not with the earlier patch: branch `npi-extension` (typed rules, new interventions, fixes, tests) and `npi-phase3` (opening hours, regional scope, adherence) of github.com/khbence/pansim. PanSim `docs/INTERVENTIONS.md` is the reference, and `docs/CLOSURE_RULES_MIGRATION.md` lists what changed for existing rule files. Use `--target typed` to export for it.
1. **Workplace closure for workers**: legacy closures still do not keep workers home (calibrated runs unchanged); typed `closeLocations` does (`enforceForWorkers`, default), which needs essential flags on workplaces.
2. **Curfew**: legacy curfews still confine agents all day for windows inside one day; typed curfews honour them, and regional curfews apply side by side. For all rules, an ended curfew no longer holds agents every morning.
3. **The Masks rule is inverted** (legacy, kept as `masksLegacy`). The typed `masks` rule is setting-scoped with an unmasked baseline: mask setups need recalibration.
4. Share-based capacity limits, teleworking, targeted stay-home, certificates and opening hours exist as typed rules. Not representable: absolute capacity caps, channel limits (outdoor-only, takeaway), home visits, public transport, travel between regions. Gyms (type 17) and accommodation (16) need input data.
5. Still open with the PanSim authors: day 0 of the Hungarian file (rule thresholds match 2020-09-23, README `--startDate 267` would give 24 Sep); age thresholds per school level; what the 1.25 mask rule was meant to do. The workplace question is settled by the typed option.
6. **The NPI extension patch is superseded** and must not be applied. PanSim reads its rule names (`Capacity`, `Teleworking`, ...) as generic closures, so the exporter rejects `--target patched`.
7. Region scope needs a `--regions` file mapping PanSim location IDs to region codes (at most 64 codes per rule file). `pansim-regions` builds it from location coordinates (docs/PIPELINE.md). Location type 15 is PanSim's tourist and commuter box (agent type 9 schedules it, the Szeged locations have five), although `locationTypes.json` does not list it; gyms are proposed as type 17 for that reason (earlier versions of the export map used 15).
8. Closing location type 1 (public space): agents who wait there between activities were not kept away by closures, with legacy or typed rules (PanSim L19, fixed for all rules on branch `npi-extension`). With the stock agent types such waits are rare; in the Szeged population, the agents at type-1 locations are workers whose work slot points there, and closures keep a worker home from a closed workplace of any type only while a rule listing type 4 is active (PanSim `docs/INTERVENTIONS.md`, `closeLocations`). The same holds for universities (type 44): closing them keeps students away, not staff. No export-map entry closes type 1.

## Toolkit
1. The exporter writes date-range rules only (no `hospitalizedFraction` / `newDeadFraction` triggers).
2. School age thresholds (daycare 3, primary 6, secondary 14) are defaults, not facts.
3. Regional records are exported only with `--target typed --regional`; PanSim then needs a `--regions` file for the codes (`pansim-regions`, see PanSim item 7).
   * Region codes come from GISCO 1:1 million boundaries: a location within about 100 m of a municipal border can be placed in the neighbour (Szeged: 32 of 81,411 locations, all within 65 m of the city polygon, fall in Domaszék, Algyő, Röszke or Bordány). Placeholder locations with a dummy coordinate (Szeged's commuter boxes) get the region of that coordinate.
   * Türkiye has no LAU in the Eurostat/GISCO tables: its finest region is the province (NUTS3); districts (ilçe) would need a national source.
   * Belgium and Italy have no intermediate level in `lau_hierarchy.csv` (arrondissements and provinces are NUTS3). Hungary's districts and Catalonia's comarques are there; Budapest has no district code (its 23 districts lie below LAU level).
4. The WHO PHSM vocabulary is stored as level-2 names only; the mapping of all 50 types to WHO settings is partial.
