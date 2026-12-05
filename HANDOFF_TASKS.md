# Handoff: tasks for the software engineering agent

Context: AURORAI WP4 (PPKE) needs a reproducible tool that turns public NPI sources into a standard record and a PanSim rule file. This toolkit is a working prototype (v0.1). Read README.md, docs/ARCHITECTURE.md and docs/KNOWN_ISSUES.md first.

## P0: take over and make it reproducible
1. `pip install -e .[dev]`, `pytest` (29 pass), `python scripts/reproduce_reference.py` (prints IDENTICAL). Add CI running both. **Accept:** green CI on a clean checkout, Python 3.10-3.13.
2. Add type hints and a ruff/mypy config without changing behaviour. **Accept:** tests unchanged and green.
3. Add a `--version` flag and a run manifest (inputs with sha256, config hash, package version, UTC time) written next to every output. **Accept:** `outputs/run/MANIFEST.json` exists after `run-all`.

## P1: extraction coverage and quality
4. Process the 132 notes in `outputs/reference/extraction_failed.csv` and the Italian RMD notes: add `extract --only-missing`, split long notes on sentences, merge regimes by `date_from`, raise `--max-tokens`. Needs an LLM key (`ANTHROPIC_API_KEY`) and a model id supplied by the user. **Accept:** cache covers every in-scope note or lists a reason; the 17 Hungarian gold rows still pass.
5. Gold sets for BE, ES, TR: hand-label 30-50 fields each from the notes, stored as `tests/fixtures/gold_<cc>.csv`; report precision per field family. **Accept:** `validate.check_gold` run in CI for all four; thresholds documented.
6. Triage the 141 grounding-flagged regimes into false positive / real error; improve `grounding_audit` for number words and thousands separators. **Accept:** flagged share below 3 % with documented residual causes.
7. Improve place resolution: use the parent region (NUTS2/province) to disambiguate homonyms, handle Basque/Galician/Valencian spellings, add Türkiye provinces. **Accept:** report resolved/unresolved counts per country; no wrong-LAU matches on a 50-record hand check.

## P1: PanSim side (needs a C++ toolchain)
8. Build `pansim_patch/pansim_npi_extension.patch` on CPU and CUDA; run the Hungarian baseline with no new rules: output must be identical to unpatched. **Accept:** CI job with the comparison.
9. Test each new rule (docs/PANSIM_NPI_EXTENSION_SPEC.md section 12): curfew 00:00-05:00, workplace closure with essential flags, MasksSetting on/off exactness, Capacity thinning mean occupancy, throwing stubs raise at construction. **Accept:** regression tests in the PanSim repo (or a fork), results written to docs/.
10. Add region scope: optional `scope` on rules and `region` ids on locations (`closuresFormat.h`, `locationsFormat.h`), per docs/PANSIM_NPI_EXTENSION_SPEC.md section 2; then lift the "sub-national skipped" rule in `export`. **Accept:** Catalonia/Anoia rule file applied only to Anoia locations.
11. Opening-hours windows, channel limits and adherence (spec-only today). Implement where the mechanism is clear; throw where not. **Accept:** spec updated; tests.
12. Confirm the open questions with the PanSim authors (docs/KNOWN_ISSUES.md, PanSim section 5) and record answers in the docs.

## P2: toolkit features
13. Export `hospitalizedFraction` / `newDeadFraction` triggers from a scenario description; per-region exports; dated sub-regimes of non-curfew kinds (capacity changes over time). **Accept:** tests with synthetic records.
14. Essential-sector flags: harvest sector lists from legal acts (HU Magyar Közlöny, TR Resmi Gazete and Interior Ministry circulars, ES BOE/DOGC, BE Moniteur belge), map to NACE and to the synthetic population's sector codes, emit `essential` flags for workplace locations. **Accept:** table `essential_sectors_<cc>.csv` with source links.
15. New sources: CoronaNet, UNESCO school closures (HDX), WHO PHSM mapping of all catalogue types (licence CC BY-NC-SA 3.0 IGO: confirm before publishing). **Accept:** importers + mapping tests.
16. Calibration interface: read calibrated parameters from the PanSim calibration output instead of `--params` JSON.

## Conventions to keep
* Open data only; no confidential material in this repository.
* OxCGRT levels are provenance, never parameters. Missing text means "not stated".
* Every record leaves the exporter as emitted or skipped with a reason; never drop silently.
* Do not invent calibration parameters. Implement a PanSim mechanism where it is clear, throw where it is not.
* Every LLM number keeps its evidence quote and grounding flag; claims in docs must match files (check counts against `outputs/reference/REFERENCE_SUMMARY.json`).
* Model ids are never hard-coded.
