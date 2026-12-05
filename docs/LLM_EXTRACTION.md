# LLM text extraction

## Why

Regular expressions find clock times but cannot attach them to a dated regime, separate several regimes in one note or distinguish a curfew window from a shop closing time. On the Hungarian notes a regex finds the curfew hours but not the dates. A structured LLM call returns one typed record per dated regime.

## Contract (aurorai_npi.extract)

* Input: one note (RMD `Notes` cell, or one OxCGRT dated note) plus its category, country, implementation and period.
* Output: tool call `record_npi_regimes` with `regimes[]`; fields in docs/SCHEMA_V1.md. Required: mode, channel_limit, access_condition, education_levels, sectors, settings, exemptions, evidence. Prompt rules: use only facts in the note; one regime per dated change; 24 h times; leave fields empty when not stated; never infer hours from the word "curfew".
* `clean_regime` keeps schema fields only (models add stray keys such as `mode_note`; they go to `extra_json`) and normalises types. `repair` fixes known systematic errors. `grounding_audit` flags numbers and times that are not in the source text (a review flag; ~6 % of regimes, mostly false positives from thousands separators and number words).
* Backends: `AnthropicBackend(model=...)` (tool use; model id required), `CacheOnly`, or any callable `(prompt, tool) -> dict`.
* Cache: JSONL, one line per note `{id, text_sha256, model, regimes, error}`. A line is reused if the text hash matches (`--trust-ids` ignores the hash). Only successful extractions are cached; failures are listed in `extraction_failed.csv`.

## Reference run (December 2026)

* 1,328 notes in scope (HU, BE, ES RMD notes: 678; Türkiye OxCGRT dated notes C1-C7, H6, H8: 650); 1,196 notes returned regimes -> 2,359 regimes (RMD 1,553: ES 1,101, BE 336, HU 116; OxCGRT 806).
* Models: a small, fast model for most notes and a larger one for the Hungarian gold check and some long notes. The cache records only the family.
* **78 long RMD notes (mostly Spanish "Closure of public spaces") were not extracted** (output limit reached) and 54 Turkish notes returned no regime: together the 132 notes in `extraction_failed.csv`. Italy was not run.
* Hungarian gold set (tests/fixtures/gold_hu.csv, 17 hand-labelled fields): the first run scored 14/17; the systematic error was a closing time phrased as "open until HH:MM" stored as the end of the restricted window. The deterministic repair fixes it and all 17 now pass. The gold set is small, Hungarian and was used while designing the schema: it is **not** an accuracy estimate for ES, BE or TR.

## How to extend

1. Run `extract ... --llm-model <id> --max-tokens 4000` on the missing notes (the cache makes re-runs cheap). For very long notes split on sentences and merge regimes by `date_from`.
2. Add gold rows for BE, ES and TR (hand-label 30-50 fields each), then use `validate.check_gold` as a regression test whenever the prompt, schema or model changes.
3. Review `grounding_flags` rows before using a value in a model run.
4. New fields: add to `FIELDS`, `TOOL` schema and docs/SCHEMA_V1.md together; keep `required` minimal.

Cost note: the offline cache removes the need for an LLM for the reference data; a full re-extraction is about 1,400 short calls.
