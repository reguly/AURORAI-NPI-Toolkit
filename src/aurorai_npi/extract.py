"""Recover PanSim-relevant parameters (hours, certificates, density, size caps, age, scope ...) from free-text notes.

Why an LLM: regular expressions find clock times but cannot attach them to the right dated regime, separate several
regimes in one note, or tell a curfew window from a shop-opening window. The pipeline is therefore:

  1. build_extraction_inputs()   one input per RMD note / OxCGRT dated note
  2. Extractor.run()             structured output (tool schema) via a pluggable backend, with a JSONL cache
  3. clean_regime()              whitelist fields, enforce schema enums/types (models sometimes add stray keys)
  4. repair()                    deterministic fixes for known systematic errors
  5. grounding_audit()           flag numbers/times that are not present in the source text (review, not delete)

Backends: AnthropicBackend (needs the `anthropic` package and ANTHROPIC_API_KEY; model id is a required argument,
never hard-coded), CacheOnly (offline; raises on a miss), or any callable(prompt, tool) -> dict.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

import pandas as pd

from .common import is_valid_iso_date

SETTINGS = [
    "unspecified",
    "homes",
    "businesses_and_services",
    "educational",
    "nursing_and_care_homes",
    "health_care",
    "leisure_social_cultural_faith",
    "outdoor_public_spaces",
    "domestic_public_transport",
    "accommodation",
    "points_of_entry",
    "other",
]
MODES = ["closed", "open_with_limits", "open", "recommended", "not_stated"]
CHANNEL_LIMITS = ["none", "takeaway_only", "outdoor_only", "remote_or_online_only", "other"]
ACCESS_CONDITIONS = ["vaccination_certificate", "recovery_certificate", "negative_test", "other_certificate"]
EDUCATION_LEVELS = ["daycare", "primary", "secondary", "higher_education", "all"]

FIELDS = [
    "date_from",
    "mode",
    "restricted_hours_from",
    "restricted_hours_until",
    "reserved_hours_from",
    "reserved_hours_until",
    "channel_limit",
    "access_condition",
    "density_m2_per_person",
    "capacity_percent",
    "group_size_max",
    "age_min",
    "age_max",
    "risk_group",
    "education_levels",
    "sectors",
    "settings",
    "geographic_scope",
    "min_municipality_population",
    "exemptions",
    "evidence",
]
LIST_FIELDS = {"access_condition", "education_levels", "sectors", "settings", "exemptions"}
ENUM_LIST_FIELDS: dict[str, set[str]] = {
    "access_condition": set(ACCESS_CONDITIONS),
    "education_levels": set(EDUCATION_LEVELS),
    "settings": set(SETTINGS),
}
NUM_FIELDS: dict[str, type[float] | type[int]] = {
    "density_m2_per_person": float,
    "capacity_percent": float,
    "group_size_max": int,
    "age_min": int,
    "age_max": int,
    "min_municipality_population": int,
}

REGIME_COLUMNS = [
    "record_id",
    "regime_no",
    "source",
    "country",
    "l2",
    "l3",
    "model",
    "grounding_flags",
    *FIELDS,
    "repair_flag",
    "extra_json",
]

TOOL: dict[str, Any] = {
    "name": "record_npi_regimes",
    "description": "Record every distinct regime (time segment) of one public-health measure described in the note, using only facts stated in the note.",
    "input_schema": {
        "type": "object",
        "properties": {
            "regimes": {
                "type": "array",
                "items": {
                    "type": "object",
                    "properties": {
                        "date_from": {
                            "type": ["string", "null"],
                            "description": "ISO date when this regime starts if the note states a date for it (dd/mm/yyyy in the note), else null",
                        },
                        "mode": {"type": "string", "enum": MODES},
                        "restricted_hours_from": {
                            "type": ["string", "null"],
                            "description": "HH:MM start of the daily window in which the activity is NOT allowed for everyone (curfew or closing time), else null",
                        },
                        "restricted_hours_until": {
                            "type": ["string", "null"],
                            "description": "HH:MM end of that window, else null",
                        },
                        "channel_limit": {"type": "string", "enum": CHANNEL_LIMITS},
                        "access_condition": {
                            "type": "array",
                            "items": {"type": "string", "enum": ACCESS_CONDITIONS},
                            "description": "proof required for access",
                        },
                        "reserved_hours_from": {
                            "type": ["string", "null"],
                            "description": "HH:MM start of a daily window RESERVED for a target group (e.g. shopping slot for people over 65), else null",
                        },
                        "reserved_hours_until": {
                            "type": ["string", "null"],
                            "description": "HH:MM end of the reserved window, else null",
                        },
                        "density_m2_per_person": {"type": ["number", "null"]},
                        "capacity_percent": {
                            "type": ["number", "null"],
                            "description": "permitted share of normal capacity, 0-100",
                        },
                        "group_size_max": {
                            "type": ["integer", "null"],
                            "description": "maximum number of people (gatherings, events, tables); 0 if all such events are banned regardless of size",
                        },
                        "age_min": {"type": ["integer", "null"]},
                        "age_max": {"type": ["integer", "null"]},
                        "risk_group": {"type": ["string", "null"]},
                        "education_levels": {
                            "type": "array",
                            "items": {"type": "string", "enum": EDUCATION_LEVELS},
                        },
                        "sectors": {"type": "array", "items": {"type": "string"}},
                        "settings": {"type": "array", "items": {"type": "string", "enum": SETTINGS}},
                        "geographic_scope": {
                            "type": ["string", "null"],
                            "description": "named places or area named in the note, else null",
                        },
                        "min_municipality_population": {
                            "type": ["integer", "null"],
                            "description": "measure applies only to municipalities above this population",
                        },
                        "exemptions": {"type": "array", "items": {"type": "string"}},
                        "evidence": {
                            "type": "string",
                            "description": "short verbatim quote (<=20 words) supporting the regime",
                        },
                    },
                    "required": [
                        "mode",
                        "channel_limit",
                        "access_condition",
                        "education_levels",
                        "sectors",
                        "settings",
                        "exemptions",
                        "evidence",
                    ],
                },
            }
        },
        "required": ["regimes"],
    },
}

SYSTEM_RULES = (
    "Rules: use only facts in the note; a note may list several dated changes - return one regime per dated change "
    "(date_from from the note, ISO format); times are 24h HH:MM; leave fields null or empty when the note does not "
    "state them; do not infer hours from words such as 'curfew' alone."
)


def build_prompt(rec: dict[str, Any]) -> str:
    return (
        "You extract structured parameters for an agent-based epidemic simulator from notes on one COVID-19 measure.\n"
        f"Measure category: {rec.get('l2')} / {rec.get('l3')}; country: {rec.get('country')}; implementation: {rec.get('impl')}; "
        f"period {rec.get('start')} to {rec.get('end')}.\n{SYSTEM_RULES}\n\nNOTE:\n{rec['text']}"
    )


def text_hash(text: str) -> str:
    return hashlib.sha256(str(text).strip().encode("utf8")).hexdigest()


def build_extraction_inputs(
    rmd: pd.DataFrame, countries_iso2: list[str], ox_notes: pd.DataFrame | None = None
) -> list[dict[str, Any]]:
    """Inputs for the extractor: RMD rows with a non-empty Notes cell (selected countries) + OxCGRT dated notes."""
    recs: list[dict[str, Any]] = []
    sub = rmd[rmd["iso2"].isin(countries_iso2) & rmd["notes"].notna() & (rmd["notes"].astype(str).str.strip() != "")]
    for r in sub.itertuples():
        recs.append(
            dict(
                id=r.record_id,
                l2=r.rmd_l2,
                l3=r.rmd_l3,
                country=r.country,
                impl=r.implementation,
                start=r.start,
                end=r.end,
                text=str(r.notes).strip(),
                source="RMD",
            )
        )
    if ox_notes is not None and len(ox_notes):
        for r in ox_notes.itertuples():
            recs.append(
                dict(
                    id=r.id,
                    l2=r.indicator,
                    l3="(OxCGRT indicator note)",
                    country=r.country,
                    impl=None,
                    start=r.date,
                    end=None,
                    text=r.text,
                    source="OxCGRT",
                )
            )
    return recs


# ---- baseline (no LLM) --------------------------------------------------------------------------------------------------
TIME = r"([01]?\d|2[0-3])[:.]([0-5]\d)"


def regex_times(note: str) -> list[tuple[str, str]]:
    """Baseline: all 'HH:MM-HH:MM' / 'from HH:MM till HH:MM' windows in a note. No dates, no regime separation."""
    pats = [TIME + r"\s*(?:-|–|to|till|until)\s*" + TIME, r"from\s+" + TIME + r"\s+(?:till|until|to)\s+" + TIME]
    out: list[tuple[str, str]] = []
    for p in pats:
        for m in re.finditer(p, note or ""):
            g = m.groups()
            out.append((f"{int(g[0]):02d}:{g[1]}", f"{int(g[2]):02d}:{g[3]}"))
    return sorted(set(out))


# ---- cleaning, repair, audit -------------------------------------------------------------------------------------------------
def _hhmm(x: Any) -> str | None:
    if x in (None, "", "null"):
        return None
    m = re.fullmatch(r"\s*(\d{1,2})[:.hH]([0-5]\d)\s*", str(x))
    if m and int(m.group(1)) <= 24:
        return f"{int(m.group(1)) % 24:02d}:{m.group(2)}"
    return None


def norm_regimes(x: Any) -> list[dict[str, Any]] | None:
    """Accept dict / list / JSON string (models sometimes return the list as a string) and return a list of dicts or None."""
    if isinstance(x, str):
        try:
            x = json.loads(x)
        except Exception:
            return None
    if isinstance(x, dict) and "regimes" in x:
        x = x["regimes"]
    if isinstance(x, str):
        return norm_regimes(x)
    return x if isinstance(x, list) else None


def clean_regime(r: dict[str, Any]) -> dict[str, Any]:
    """Keep only schema fields (stray keys such as 'mode_note' go to `extra`), normalise types and enums."""
    out: dict[str, Any] = {}
    extra: dict[str, Any] = {}
    for k, v in r.items():
        if k in FIELDS:
            out[k] = v
        elif v not in (None, "", [], {}):
            extra[k] = v
    for k in FIELDS:
        out.setdefault(k, [] if k in LIST_FIELDS else None)
    for k in ("restricted_hours_from", "restricted_hours_until", "reserved_hours_from", "reserved_hours_until"):
        out[k] = _hhmm(out[k])
    for k, t in NUM_FIELDS.items():
        try:
            out[k] = None if out[k] in (None, "") else t(float(out[k]))
        except Exception:
            out[k] = None
    for k in LIST_FIELDS:
        v = out[k]
        raw_list = [v] if isinstance(v, str) and v else (list(v) if isinstance(v, list) else [])
        # Deduplicate while preserving order
        deduped = list(dict.fromkeys(str(item) for item in raw_list if item not in (None, "")))
        if k in ENUM_LIST_FIELDS:
            allowed = ENUM_LIST_FIELDS[k]
            valid = [item for item in deduped if item in allowed]
            invalid = [item for item in deduped if item not in allowed]
            if invalid:
                extra[f"unmapped_{k}"] = invalid
            out[k] = valid
        else:
            out[k] = deduped

    raw_date = str(out["date_from"])[:10] if out["date_from"] else ""
    out["date_from"] = raw_date if is_valid_iso_date(raw_date) else None

    chan = out.get("channel_limit") or "none"
    if chan not in CHANNEL_LIMITS:
        extra["raw_channel_limit"] = chan
        chan = "other"
    out["channel_limit"] = chan

    mode = out.get("mode") or "not_stated"
    if mode not in MODES:
        extra["raw_mode"] = mode
        mode = "not_stated"
    out["mode"] = mode

    out["extra"] = extra
    return out


_OPEN_UNTIL = re.compile(r"(?:open|opened|served?|operate|allowed|visited).{0,40}\buntil\b", re.I)


def repair(r: dict[str, Any]) -> dict[str, Any]:
    """Deterministic fixes for known systematic errors; the fix is recorded in r['repair_flag'].

    closing_time_phrased_as_open_until: "open until 21:30" is a closing time, i.e. the restricted window STARTS at 21:30.
    """
    r = dict(r)
    r["repair_flag"] = ""
    if (
        r.get("restricted_hours_from") is None
        and r.get("restricted_hours_until")
        and _OPEN_UNTIL.search(r.get("evidence") or "")
    ):
        r["restricted_hours_from"], r["restricted_hours_until"] = r["restricted_hours_until"], None
        r["repair_flag"] = "closing_time_phrased_as_open_until"
    return r


_NUM = re.compile(r"\d+(?:[.,]\d+)?")


def grounding_audit(r: dict[str, Any], text: str) -> list[str]:
    """Flag numeric facts that cannot be found in the source text. A flag means 'review', not 'wrong'."""
    t = text or ""
    nums = {float(x.replace(",", ".")) for x in _NUM.findall(re.sub(r"(?<=\d)[.;,\s](?=\d{3}\b)", "", t))}
    flags: list[str] = []

    def has(v: Any) -> bool:
        return v is not None and (float(v) in nums or float(v) in {n / 100 for n in nums})

    for k in ("restricted_hours_from", "restricted_hours_until", "reserved_hours_from", "reserved_hours_until"):
        v = r.get(k)
        if v:
            h = int(v[:2])
            hour_candidates = {h, h % 12, h - 12 if h > 12 else h}
            # Require the hour itself (in 24h or 12h form) or verbatim HH:MM string to appear in the text
            if not (hour_candidates & nums) and v not in t:
                flags.append(f"{k}:{v}")
    for k in (
        "density_m2_per_person",
        "capacity_percent",
        "group_size_max",
        "age_min",
        "age_max",
        "min_municipality_population",
    ):
        v = r.get(k)
        if v not in (None, 0) and not has(v):
            flags.append(f"{k}:{v}")
    return flags


# ---- backends ---------------------------------------------------------------------------------------------------------------
class CacheMiss(RuntimeError):
    pass


class CacheOnly:
    """Offline backend: any call is an error (the cache must already hold the answer)."""

    model = "cache-only"

    def __call__(self, prompt: str, tool: dict[str, Any]) -> dict[str, Any]:
        raise CacheMiss("not in cache and no LLM backend configured")


class AnthropicBackend:
    """Structured extraction through the Anthropic Messages API (tool use). `model` is required: pass the id of a model you
    have access to (a small, fast model is enough for utility extraction; use a larger one for long Spanish notes)."""

    def __init__(self, model: str, max_tokens: int = 1500, api_key: str | None = None) -> None:
        import anthropic

        self.client = anthropic.Anthropic(api_key=api_key or os.environ.get("ANTHROPIC_API_KEY"))
        self.model, self.max_tokens = model, max_tokens

    def __call__(self, prompt: str, tool: dict[str, Any]) -> dict[str, Any]:
        for attempt in range(5):
            try:
                msg = self.client.messages.create(
                    model=self.model,
                    max_tokens=self.max_tokens,
                    tools=[tool],
                    tool_choice={"type": "tool", "name": tool["name"]},
                    messages=[{"role": "user", "content": prompt}],
                )
                for block in msg.content:
                    if getattr(block, "type", "") == "tool_use":
                        return dict(block.input)
                raise RuntimeError(f"no tool_use block (stop_reason={msg.stop_reason})")
            except Exception:  # rate limits / overload: back off and retry
                if attempt == 4:
                    raise
                time.sleep(2**attempt)
        raise RuntimeError("unreachable")


class Extractor:
    """Runs the backend over inputs with a JSONL cache keyed by record id + sha256(text).

    Cache line: {"id", "text_sha256", "model", "regimes": [...raw regimes...], "error"}. A cached line is reused when the text
    hash matches (or when trust_ids=True, for sources whose text is not shipped, e.g. OxCGRT notes in the reference cache).
    """

    def __init__(self, backend: Any, cache_path: str | Path | None = None, trust_ids: bool = False) -> None:
        self.backend, self.trust_ids = backend, trust_ids
        self.cache_path = Path(cache_path) if cache_path else None
        self.cache: dict[str, dict[str, Any]] = {}
        if self.cache_path and self.cache_path.exists():
            for line in self.cache_path.read_text(encoding="utf8").splitlines():
                if line.strip():
                    d = json.loads(line)
                    self.cache[d["id"]] = d

    def _one(self, rec: dict[str, Any]) -> tuple[dict[str, Any], bool]:
        h = text_hash(rec["text"])
        c = self.cache.get(rec["id"])
        if c and (self.trust_ids or c.get("text_sha256") in (h, None)) and c.get("regimes") is not None:
            return c, True
        out = self.backend(build_prompt(rec), TOOL)
        regimes = norm_regimes(out.get("regimes") if isinstance(out, dict) else out)
        return (
            dict(
                id=rec["id"],
                text_sha256=h,
                model=getattr(self.backend, "model", "custom"),
                regimes=regimes,
                error=None if regimes is not None else "unparseable output",
            ),
            False,
        )

    def run(self, recs: list[dict[str, Any]], max_workers: int = 8, progress_every: int = 100) -> list[dict[str, Any]]:
        out: list[dict[str, Any]] = []
        new = 0

        def work(rec: dict[str, Any]) -> tuple[dict[str, Any], bool]:
            try:
                return self._one(rec)
            except CacheMiss as e:
                return (
                    dict(id=rec["id"], text_sha256=text_hash(rec["text"]), model="none", regimes=None, error=str(e)),
                    True,
                )
            except Exception as e:
                return (
                    dict(
                        id=rec["id"],
                        text_sha256=text_hash(rec["text"]),
                        model=getattr(self.backend, "model", "custom"),
                        regimes=None,
                        error=f"{type(e).__name__}: {str(e)[:200]}",
                    ),
                    True,
                )

        with ThreadPoolExecutor(max_workers=max_workers) as ex:
            for i, (res, cached) in enumerate(ex.map(work, recs), 1):
                out.append(res)
                if not cached and res.get("regimes") is not None:
                    self.cache[res["id"]] = res
                    new += 1
                if progress_every and i % progress_every == 0:
                    print(f"extract: {i}/{len(recs)} (new {new})", flush=True)
        if self.cache_path and new:
            self.cache_path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.cache_path.with_suffix(self.cache_path.suffix + ".tmp")
            with tmp.open("w", encoding="utf8") as f:
                for d in self.cache.values():
                    f.write(json.dumps(d, ensure_ascii=False) + "\n")
            tmp.replace(self.cache_path)
        return out


def regimes_frame(recs: list[dict[str, Any]], results: list[dict[str, Any]]) -> pd.DataFrame:
    """Flatten extraction results into one row per regime, with repair and grounding flags."""
    by_id = {r["id"]: r for r in recs}
    rows: list[dict[str, Any]] = []
    for res in results:
        rec = by_id[res["id"]]
        for i, raw in enumerate(res.get("regimes") or []):
            if not isinstance(raw, dict):
                continue
            r = repair(clean_regime(raw))
            flags = grounding_audit(r, rec["text"])
            rows.append(
                dict(
                    record_id=res["id"],
                    regime_no=i,
                    source=rec["source"],
                    country=rec["country"],
                    l2=rec["l2"],
                    l3=rec["l3"],
                    model=res.get("model"),
                    grounding_flags=";".join(flags),
                    **{k: (json.dumps(v, ensure_ascii=False) if k in LIST_FIELDS else v) for k, v in r.items() if k != "extra"},
                    extra_json=json.dumps(r["extra"], ensure_ascii=False) if r["extra"] else "",
                )
            )
    return pd.DataFrame(rows, columns=REGIME_COLUMNS)
