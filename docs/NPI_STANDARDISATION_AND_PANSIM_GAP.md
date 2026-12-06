# Standardising NPIs for AURORAI: data sources, a standard record, and what PanSim can and cannot take

> Status note (6 December 2026): this is the round-1 analysis. The PanSim gaps it lists were since addressed in PanSim itself (typed intervention rules; see docs/KNOWN_ISSUES.md, PanSim section, and docs/PANSIM_EXPORT.md). The text below is kept as written.

Prepared for PPKE / WP4 (technical meeting #2, item 3). Everything below was retrieved or computed in this session; items marked *to confirm* need a human decision or the PanSim authors.

## 1. Answers in brief

1. **What is available.** Four usable public sources, all ending in 2022: OxCGRT (daily ordinal levels, national only for all five of HU, BE, ES, IT, TR; CC BY 4.0), the ECDC-JRC Response Measures Database archive (4,768 dated records, 30 countries, **no Türkiye**; regional detail for ES and IT, a little for BE, almost none for HU), the WHO PHSM taxonomy (vocabulary, 2025), and PanSim's own Hungarian closure file. OxCGRT has **no subnational data for any pilot** (its subnational file covers AUS, BRA, CAN, CHN, GBR, IND, USA). Exact curfew hours, school levels, age limits and sector lists exist only in notes and legal acts.
2. **A standard representation.** Use WHO PHSM level-2 category + WHO setting as the top-level vocabulary, keep OxCGRT and RMD codes as crosswalk fields, and store intensity as a typed parameter (hours, age limit, share, size cap), not as an ordinal level. Section 4 extends the one-page proposal on slide 12 with six additions.
3. **How to convert.** `npi_conversion_rules.csv` (47 rules) gives, for each OxCGRT level and RMD category, the canonical NPI, the standard intensity, the PanSim rule and a conversion quality (direct, heuristic, not representable). `npi_standard_records_pilots_v0.csv` applies it to 1,242 RMD records (HU 72, BE 127, ES 483, IT 560; 15 unmapped) plus 75 OxCGRT level intervals for Türkiye.
4. **Translation to PanSim.** I read the public repository (rule engine `closurePolicies.h`, movement, testing, immunisation code). PanSim has ten named rule types plus a generic "close these location types" rule; rules are global (no geography), act on location types or an age limit, and take one parameter each. Hungary's 28-rule file exports cleanly into the schema (`npi_hungary_pansim_export_v0.csv`).
5. **What is missing.** Of the 40 canonical NPI types, 8 are represented explicitly (A), 13 by proxy (B), **6 are missing but should be added (C)**, 5 are missing but optional (D), 4 belong to other model layers (E: importation seeding, outcome and health-system inputs), and 4 are not transmission levers and should stay out of PanSim (X). Grade C items: regional/local measures, gyms as a separate setting, private gathering limits, gathering-size caps, teleworking, age- or risk-targeted stay-home. They account for 24% of the recorded HU measures, 25% BE and 32% ES (record counts, not epidemiological weight).

## 2. How PanSim represents interventions (from the code)

Source: github.com/reguly/pansim (CC BY 4.0), `INPUTS.md`, `closurePolicies.h`, `movementPolicies.h`, `testingPolicies.h`, `immunization.h`, `inputConfigFiles/`.

| Mechanism | What it does | Parameters |
|---|---|---|
| Generic closure rule (any other rule name) | Sets the open/closed state of every location of the listed types (up to 9; the code raises an error above that) except locations flagged essential | `locationTypesToClose` |
| SchoolAgeRestriction | Agents at or above the age limit do not go to school or classroom (types 3, 33) | age limit |
| Curfew | At curfew start agents go home, except dead or hospitalised; afternoon-shift workers special-cased | "HHMM-HHMM" |
| HolidayMode | Every agent follows the Sunday schedule | on/off |
| ReduceMovement | Fraction of non-home events replaced by staying home | fraction |
| Masks | Multiplies infectiousness of every non-home location | multiplier |
| QuarantinePolicy, QuarantineImmune | 0 none, 1 agent, 2 +household, 3 +classroom/work, 4 +school; whether immune agents are quarantined; length is a global option | level |
| LockdownNonvacc | Agents without an immunisation timestamp skip non-essential venues | on/off |
| TestingProb | Replaces the six testing probabilities (random, home, work, school, hospital, nursing home) | vector |
| ExposeToMutation | Infects a fraction of susceptibles with a variant on given days (importation and new variants) | fraction, variant index |
| Immunisation module | Start day, weekly doses, priority order, group coverage, protection and waning | many |

Rules start by `afterDays` (start day, duration), `hospitalizedFraction` or `newDeadFraction` (trigger on epidemic state; the Hungarian file uses only `afterDays`). The 17 location types (public space, home, school, classroom, workplace, evening venue 20-100, cinema/theatre 100-1000, short-visit and longer-visit sites, church, outdoor recreation, closed facility, hospital, health centre, night-shift workplace, nursing home, university) are the only setting vocabulary.

Structural limits found in the code:
- **No geography on rules.** A closure applies to all locations of a type; there is no region field and no inter-regional travel.
- **No capacity or size limits.** The `capacity` field is loaded for every location but no policy code uses it.
- **No home-to-home visits, no public transport, no accommodation type.**
- **Gyms share location type 8 with longer-visit shops**; essential vs non-essential shops can only be separated through the per-location essential flag.
- **Masks are global.** In the Hungarian file the single Masks rule starts on 2022-03-07 with multiplier 1.25, the date the mask mandate ends in RMD, so the mask effect appears to sit inside the base coefficient (*to confirm*).
- **Workplace closure semantics** (*to confirm*): in the multi-event movement branch, the closed-destination test is skipped when the destination type is work, so closing types 4 or 13 may not keep workers home. The Hungarian file never closes type 4.
- Start day: slide and README give 2020-09-23 as day 0; the README default `--startDate 267` (Jan 1 = 0) would be 24 September in a leap year. I used 23 September (*to confirm*).

## 3. Data landscape

Full table: `npi_data_source_catalogue.csv`.

| Source | Resolution | Pilot coverage | Licence | Main gap |
|---|---|---|---|---|
| OxCGRT, 2020-01-01 to 2022-12-31 | national, daily, ordinal; general/targeted flag | HU, BE, ES, IT, TR (1,096 days each) | CC BY 4.0 | levels not parameters; no regions |
| ECDC-JRC RMD archive, 2020-01-03 to 2022-09-29 | event records; national, regional, local; mandatory/voluntary; full/partial | HU 72, BE 127, ES 483 (41 Cataluña), IT 560, none for TR | not verified | HU sparse; no curfew hours; no adherence |
| WHO PHSM taxonomy 2025 | 5 first-level, 20 second-level categories, 16 setting values | vocabulary | CC BY-NC-SA 3.0 IGO | share-alike and non-commercial terms need a project decision |
| OxCGRT notes (C1-C8) | text with source URLs, dated | days with a note per indicator: HU 47-60; BE 61-90; ES 39-73; TR 50-89 | CC BY 4.0 | free text |
| UNESCO school closures (HDX) | national daily to 2022-04-30 | all five | HDX terms | indexed only, not downloaded |
| CoronaNet | event records, subnational | global | not verified | not downloaded; end date unclear |
| National legal acts | exact | all | public | not harvested |

Things the notes show that levels hide: Türkiye imposed **age-specific curfews** (65 and over, under 20) and **province-specific weekend lockdowns** in 2020 (OxCGRT notes), neither of which PanSim can express.

## 4. A standard NPI record (extension of slide 12)

Keep the six groups; add:

1. **Typed intensity**: `intensity_type` (hours, age_limit, share, size_cap, level, multiplier), `intensity_value`, `intensity_unit`; keep the OxCGRT level as a code, never as the parameter.
2. **WHO code and setting** as top-level fields (`who_l1`, `who_l2`, `who_setting`), with RMD L1-L3 and OxCGRT indicator/level/flag as crosswalk fields.
3. **Geography as a NUTS or municipality code on every record**, including `national`, `regional`, `local` level (needed for ES, BE, TR 81 provinces, Catalonia/Anoia).
4. **Target group** as structured fields: age band, risk group, vaccination or recovery status.
5. **Enforcement and implementation**: mandatory/voluntary and full/partial (both exist in RMD; partial cannot be represented in PanSim and should be flagged).
6. **Granularity flag**: `event` (RMD) versus `ordinal level interval` (OxCGRT), so level-only sources are not mixed with event records without a mark.

Two corrections to the slide examples: the curfew record `HU-2020-11-CURFEW` has end 2021-04-08 in the slide, but the PanSim chain runs 20:00 to 2021-04-07, 22:00 from 2021-04-08 and 23:00 from 2021-04-23 to 2021-04-30 (three records or one with a varying parameter). RMD and OxCGRT both start the Hungarian stay-at-home measure earlier than PanSim (RMD 2020-11-04, OxCGRT C6M level 2 on 2020-11-05, PanSim 2020-11-11).

## 5. Hungary: PanSim file against the public records

`npi_hungary_pansim_export_v0.csv` holds the 28 rules as 30 schema records (rules 1 and 6 split in two). Of the 12 records with an RMD counterpart, **6 start within one day of RMD** (universities, restaurants, shops, secondary school, primary school twice); the others differ: cinemas and theatres closed 42 days before RMD from the run start, curfew and movement reduction 7 days after, care homes closed to 2021-04-28 against RMD visiting restrictions to 2022-03-07. See the figure and the `reading` column.

(figure "PanSim rules against the ECDC-JRC record, Hungary": archived separately in project reports)

## 6. Gap grading

Scheme: **A** represented; **B** proxy or coarse; **C** missing, should be added; **D** missing, optional; **E** handled by another input or module; **X** out of scope (record only). `npi_catalogue_crosswalk.csv` has all 40 rows with WHO, OxCGRT and RMD codes, PanSim mechanism, gap on each side, proposed standard parameter and record counts per pilot.

| Grade | Types | Why |
|---|---|---|
| C, add to PanSim | regional/local measures (SOC-INT); gyms as own type (SOC-GYM); private gathering limits (SOC-PRV); gathering-size cap (SOC-CAP); teleworking (SOC-WRK-TEL); age- or risk-targeted stay-home and protected hours (SOC-ELD) | Frequent in the pilots and inside the model's remit (contact structure and agent behaviour); data exist for dates and, in most cases, thresholds |
| D, optional | public transport, hotels, school adaptations, workplace adaptation, ventilation/barriers | Small or poorly documented effect, or needs a new layer |
| E, other layer | border closure and traveller measures (importation rate via seeding), non-COVID care rescheduling, treatment capacity | They act on importation or outcomes, not on contacts |
| X, not in PanSim | hand hygiene, travel advice, public communication, emergency declarations | Not separable from baseline transmission or not a lever; keep for provenance and the DSS catalogue |

Records by grade and country (shares of recorded measures): HU A 18%, B 44%, C 24%, D 1%, E 7%, X 6% (n=72); BE 26/33/25/2/13/2 (n=126); ES 29/31/32/6/1/2 (n=472); IT 36/40/15/4/3/2 (n=557). Türkiye (n=75) is computed from OxCGRT level intervals and is not comparable.

(figure "Share of recorded measures by PanSim representation grade": archived separately in project reports)

Grade C, indicative effort (my judgement, not estimated with the developers): teleworking, gym type, age-targeted stay-home, size cap: small to medium (agent-level or location-level change using attributes already in the inputs); regional rules: medium (a region code on locations and a region field on rules); private gatherings and tracing parameters: larger (new event type or new mechanism).

Most frequent grade C records: regional/local movement (96 records, mostly ES 39 and IT 48), gyms (75), private gatherings (55), size caps (43), teleworking (14), age/risk-targeted (12).

## 7. Pilot countries

- **Hungary:** best aligned. Only 72 RMD records, so the PanSim file is also the richest NPI source; take curfew hours and school levels from the notes (47-60 dated notes per C indicator). Missing in the model: gyms, care-home visits beyond the closure, targeted stay-home for older people.
- **Belgium:** 127 RMD records with provincial entries (21 regional); 7 teleworking and 7 private-gathering records, both grade C. OxCGRT national only.
- **Spain and Catalonia:** 483 RMD records, 355 at regional level, 41 tagged Cataluña (cordon sanitaire records: 32 for Spain). Regional rules are the main gap; vaccination-proof access (25 records) maps only partly to LockdownNonvacc.
- **Türkiye:** no RMD; OxCGRT national only. Province-specific and age-specific measures (notes) are invisible in the levels. The Interior Ministry circulars and Resmi Gazete are the primary route; the Ministry has asked for 81-province forecasts, so a region field is essential.

## 8. Caveats

- Record counts measure how often a measure appears, not its effect; HU's 72 records and ES's 483 differ partly because of recording density.
- Conversion rules marked heuristic need calibration (mask multipliers, stay-at-home fractions, tracing levels).
- I read the public PanSim repository only; the UPM re-implementation may differ.
- RMD, CoronaNet and UNESCO licences were not verified; WHO's taxonomy is CC BY-NC-SA 3.0 IGO.
- OxCGRT levels use the "M" (maximum) variant of the compact file.

## 9. Next steps (mapped to the slide 13 plan)

1. Step 2 (schema v0, 18 Dec): adopt the six additions and the grading as the record definition; use `npi_hungary_pansim_export_v0.csv` as the worked example.
2. Step 4 (mapping HU, ES, BE; TR from OxCGRT): the pilot table already holds RMD records; add OxCGRT notes for curfew hours, school levels and age limits.
3. Decide with the PanSim authors: regional rule field, capacity rule, teleworking share, gym type, and the three *to confirm* items in section 2.
4. Decide on the WHO vocabulary under its share-alike licence.
5. Harvest legal acts for Hungary and Türkiye (language and regional detail).

## Files
npi_catalogue_crosswalk.csv; npi_conversion_rules.csv; npi_standard_records_pilots_v0.csv; npi_hungary_pansim_export_v0.csv; npi_data_source_catalogue.csv; npi_gap_records_by_country.csv; ox_level_intervals_pilots.csv; build_npi_catalogue.py.
