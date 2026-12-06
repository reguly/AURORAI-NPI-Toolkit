# Architecture

```
src/aurorai_npi/
  common.py        config access, formal YAML schema loader, ISO maps, date/name normalisation
  ingest.py        load_rmd, oxcgrt_intervals, oxcgrt_dated_notes, load_pansim_rules
  geography.py     build_geography (Eurostat + GISCO + Idescat + KSH, optional GISCO boundaries), GeoIndex (NUTS/LAU/comarca, free-text place resolution)
  regions.py       assign_regions: PanSim location coordinates -> LAU (point in polygon) -> region codes; write_regions_file (--regions)
  extract.py       tool schema, prompts, backends, Extractor + atomic JSONL cache, clean/repair/grounding, regimes_frame
  standardise.py   standardise_rmd, standardise_oxcgrt, finalise, grade_summary, partial_families
  export_pansim.py export (records -> PanSim closure-policy JSON + report), pansim_rules_to_records, ExportOptions
  validate.py      formal Draft 2020-12 YAML schema checks, compare_to_source, roundtrip, check_gold
  provenance.py    SHA-256 digests, config hash, data_sources.yaml licence resolver, MANIFEST.json writer
  cli.py           aurorai-npi commands (--version, fetch, build-geography, extract, standardise, export-pansim, pansim-regions, ingest-pansim, validate, schema, run-all)
  config/          tables that drive mappings + data_sources.yaml licence registry
  schemas/         formal JSON Schema (Draft 2020-12) YAML files
```

Data flow: `load_rmd` / `oxcgrt_intervals` / `oxcgrt_dated_notes` -> `build_extraction_inputs` -> `Extractor.run` -> `regimes_frame` -> `standardise_*` (joins regimes by record id; OxCGRT notes attach to intervals by indicator and date) -> `npi_standard_records.csv` -> `export`.

Design decisions

1. **Intensity is typed, not ordinal.** OxCGRT levels are provenance. Regimes carry hours, certificates, density, capacity, size caps, age, scope.
2. **One record, several regimes.** An RMD note often describes dated sub-changes (e.g. the Hungarian curfew chain); the exporter splits a record at regime dates.
3. **Geography is a hierarchy with the coarsest exact unit.** Resolution of free-text places is conservative: ambiguous names stay unresolved.
4. **Decisions are logged.** Every record leaves the exporter as emitted or skipped with a reason.
5. **Calibration is the user's.** The exporter never invents a mask multiplier, movement fraction or testing vector.
6. **Config over code.** Mappings are CSV tables with tests; changing a grade or mapping needs no code change.
7. **No hidden network.** Only `fetch` and `build-geography` touch the network (`pansim-regions` reads the boundaries `build-geography --boundaries` wrote); the LLM backend is explicit.

Extension points: new source (write an importer that returns the RMD-like frame or an interval frame, add a mapping table, call `standardise_*`), new PanSim rule kind (add a row to `pansim_export_map.csv`, a branch in `export`, a test), new country (ISO map, name map, LAU sheet in `build_geography`; a national intermediate level goes into the `intermediate_*` columns of `lau_hierarchy.csv`).
