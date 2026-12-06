# NPI standardisation, round 2: schema v1, use cases and findings

> Status note (6 December 2026): the PanSim patch referred to below was superseded by typed intervention rules in PanSim; see docs/KNOWN_ISSUES.md (PanSim section) and docs/PANSIM_EXPORT.md. The text below is kept as written.

Companion to `NPI_STANDARDISATION_AND_PANSIM_GAP.md` (round 1) and `PANSIM_NPI_EXTENSION_SPEC.md` (PanSim changes and patch).

## 1. Schema v1 (changes from v0)

One record per measure regime. New or changed fields are marked.

| Field group | Fields | Note |
|---|---|---|
| Identity | record_id, npi_id, label, who_l2, source_dataset, source_url | npi_id from the 47-row crosswalk (`npi_catalogue_crosswalk_v1.csv`) |
| Geography (changed) | nuts0, nuts1, nuts2, geo_code, geo_scheme (NUTS2021, LAU, custom), geo_nuts_level, lau_scope_text, geo_resolution_needed | hierarchy NUTS0 > NUTS1 > NUTS2 > NUTS3 > custom intermediate (comarca, district) > LAU |
| Time | start, end, date_from per regime | one record can hold several dated regimes |
| Intensity (new) | restricted_hours_from/until, reserved_hours_from/until, channel_limit, access_condition, occupancy_limit {basis, value}, density_m2_per_person, group_size_max, min_municipality_population | `occupancy_limit.basis` in share_of_capacity, m2_per_person, max_persons, attendance_share, onsite_workforce_share |
| Target (changed) | age_min/max, risk_group, education_levels, sectors, settings, exemptions | |
| Partial/voluntary (new) | enforcement (mandatory/voluntary), the typed sub-restriction fields above, adherence (empty until a compliance source is chosen) | partial is the presence of typed sub-restrictions, not a flag |
| Provenance (new) | extraction_method (regex/LLM), evidence, grounding_flags, repair_flag | all LLM-extracted values keep the supporting text |
| PanSim (changed) | pansim_grade, mechanism_status (implemented/throws/spec only) | |

Files: `npi_standard_records_pilots_v1.csv` (1,317 records: ES 483, BE 127, HU 72, TR 75, IT 560; the extracted regimes are packed in `extracted_regimes_json`; Italy has no text extraction and Türkiye records are built from OxCGRT, with dated notes extracted into `npi_extracted_parameters_turkiye_oxcgrt_notes.csv`). Flat regime table: `npi_extracted_parameters_pilots.csv` (2,359 regimes).

## 2. Capacity: use cases in the pilot countries

388 extracted regimes state a capacity or density value. Spain 347, Türkiye 23, Belgium 17, Hungary 1.

- **Spain (347):** gyms 74, restaurants 69, non-essential shops 49, places of worship 34, hotels 26, entertainment 25, events. Typical values 50%, 75%, 30-33%, and 100% on reopening. Catalonia 20 regimes, e.g. 24 Dec 2021 70% for shops, worship and gyms; indoor restaurants 50% with at most 10 per table; universities 30% on 2021-03-08.
- **Belgium (17):** secondary school 50% attendance from 2020-11-16; higher education 20-30%; telework with at most 20% of staff on site from 2021-06-09; shops at most 2 persons per customer group; events 200 persons or 80%.
- **Türkiye (23):** restaurants and cinemas 50% in March-June 2021; events at 1 person per 8 m2; limits depend on the province risk tier (low/medium/high versus very high closed).
- **Hungary (1):** only 10 m2 per customer in shops from 2021-04-07.

Because the bases differ, capacity is a typed `occupancy_limit` with a basis, not a single percentage. PanSim implements the share basis only (see the spec).

## 3. Voluntary and partial

Partial restrictions in the pilot data are typed sub-restrictions. Among regimes marked partial/limited, the share carrying each type: Hungary hours 24%, channel 15%, access condition 13%, density 2%, size cap 22%; Spain density/capacity 45%, geographic scope 31%. **22% (HU), 17% (ES) and 37% (BE) of partial regimes carry none of these families**: for them the text does not say what "partial" means, so the standard record keeps the flag `partial_unspecified` and PanSim should not guess.

Hungarian cases, quantified from legal text (`npi_partial_regimes_pilots.csv`):

| Setting | Regime |
|---|---|
| Restaurants, bars | closed 23:00-06:00 from 2020-09-21; terraces until 21:30 from 2021-04-24; indoor service only with immunity certificate from 2021-05-01 |
| Non-essential shops | closed 19:00-05:00 from 2020-11-11; 10 m2 per customer from 2021-04-07; closed 23:00-05:00 from 2021-05-01 |

**Compliance data.** None for Hungary in the library: the Imperial/YouGov COVID-19 Behaviour Tracker covers ES, IT and BR only, and mobility series are not in the library. Hungary's partial regimes can therefore be parametrised from legal parameters (hours, certificate, density), not from observed adherence. Spain's tracker gives an adherence prior:

(figure "Spain YouGov compliance indicators, monthly, 2020-2022": see spain_compliance_yougov.png in the project artifacts)

Spain: masks outside home 68% (2020-04), 97-98% (Jul 2020 to Apr 2021), about 90% (Oct 2021), 88% (Mar 2022); avoided guests at home 95% then 66% (Jul 2020), 82% (Apr 2021), 52% (Oct 2021), 46% (Mar 2022); avoided shops 82% then 54%, 52%, 27%, 26%. Values are unweighted means of age strata of self-reported "ever in the past week" items. The CoMix aggregation attempted for BE, ES, HU, IT was not reliable (contact-matrix cells; implausible Hungarian values) and no CoMix numbers are quoted.

## 4. Types of home-visit, public-transport and accommodation restriction

| Family | Types |
|---|---|
| Private gatherings and home visits (137 regimes; ES 110) | cap on persons; limited to cohabitants; social bubble; time limits; exceptions for funerals and weddings; care-home and hospital visit bans with exceptions; visitors per resident per week; visits conditional on test or certificate |
| Public transport (359; TR 257, ES 80, BE 11, HU 11) | mask requirement; capacity limit; seated-only/distancing; service reduction or suspension; intercity conditions; certificate or test to travel; health code (HES) requirement; age-group bans (TR 65+ and 20 and under); discouragement |
| Accommodation (83; ES 67) | closure; capacity limit; closing time; certificate or test for guests or groups; hotel restaurants for guests only; tourism travel ban or quarantine |

Counts come from keyword tagging of the extracted evidence and are indicative. List: `npi_restriction_subtypes_transport_accommodation_visits.csv`.

## 5. Geography

Hungary's 3,153 LAU units are mapped to NUTS3/2/1/0 (`geo_hierarchy_HU_lau.csv`). Spanish autonomous communities map to NUTS2 (Cataluña = ES51) and Belgian provinces to NUTS2 (BE10, BE21-BE25, BE31-BE35). Catalonia's Anoia comarca is a custom intermediate level. RMD Spain Local records for 13-14 March 2020 name four Anoia municipalities in free text (Igualada, Vilanova del Camí, Santa Margarida de Montbui, Òdena); resolving them to INE LAU codes needs the INE/GISCO lists. OxCGRT is national for all pilots (subnational only for AUS, BRA, CAN, CHN, GBR, IND, USA), so regional scope in Spain and Belgium comes only from the ECDC-JRC RMD (ES 355 regional-level records; BE 21 at NUTS2 after mapping).

## 6. Corrections to earlier outputs

- Slide 12 curfew example: the Hungarian chain is 2020-11-04 00:00-05:00; 2020-11-11 20:00-05:00; 2021-04-07 22:00-05:00; 2021-04-24 23:00-05:00; 2021-05-01 00:00-05:00 to 2021-05-21. The PanSim file starts the third and fourth steps one day late and early respectively (8 April, 23 April) and ends the last on 30 April.
- The extraction scored 14/17 on its first run against the Hungarian gold fields; after one deterministic repair for "open until" phrasing it scores 17/17 (small, Hungarian gold set).

## 7. Open items

1. 78 long notes (mostly Spanish "closure of public spaces") were not extracted; re-run with chunking and a higher output limit. Italy not run.
2. 168 regimes (7%) fail the grounding check and need review; most are expected false positives.
3. GISCO/Eurostat/GitHub were unreachable: LAU lists for ES, BE, TR; Turkish NUTS3 codes; Catalan comarca and municipality codes; PanSim format headers.
4. PanSim patch is not compiled or tested.
5. Questions for the PanSim authors: workplace-closure exemption intent, legacy Masks 1.25 intent, day-0 date (23 versus 24 September), location of the curfew setter.
6. Essential-sector lists from legal acts for each pilot country.
