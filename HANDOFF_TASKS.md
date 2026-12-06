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
Status 6 December 2026: items 8-11 were done in PanSim itself instead of with the patch (branches `npi-extension`, `npi-phase3` of khbence/pansim; PanSim `docs/NPI_EXTENSION_PLAN.md`). The exporter has `--target typed` and `--regional`; `--target patched` is rejected.

8. ~~Build the patch~~ Done differently: typed rules in PanSim; legacy rule files give byte-identical output (golden regression on CPU and GPU, 34 scenarios). **Accept:** met (CTest `npi_golden_cpu`, `npi_golden_gpu`).
9. Done: behaviour tests of every typed intervention on a fixture population (PanSim `test/npi/behaviour`, 18 tests), reader tests, inertness tests. **Accept:** met.
10. Done: `scope` on typed rules with a `--regions` file (instead of a field in the locations file); `export-pansim --target typed --regional` writes the scope. Done: `build-geography` writes the hierarchy of the pilot countries (NUTS, Hungarian járás, Catalan comarca, LAU; TR to NUTS3) and with `--boundaries` the GISCO polygons; `pansim-regions` writes the `--regions` file from location coordinates (Szeged checked in PanSim). Remaining: a synthetic population for Catalonia/Anoia to apply it to.
11. Done for opening hours and adherence; channel limits remain not representable (rejected with the reason in the exporter report).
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
