"""Re-run the reference pipeline offline (extraction from cache) and compare with outputs/reference/REFERENCE_SUMMARY.json.

Usage (from the toolkit root):  python scripts/reproduce_reference.py
Exit code 0 = counts identical to the reference run.
"""
import json
import sys
from pathlib import Path

import pandas as pd

root = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(root / "src"))
from aurorai_npi import cli  # noqa: E402

cli.main(["run-all", "--config", str(root / "examples" / "pipeline_config.reference.json")])
ref = json.loads((root / "outputs" / "reference" / "REFERENCE_SUMMARY.json").read_text())
out = root / "outputs" / "run"
rec = pd.read_csv(out / "npi_standard_records.csv", dtype=str, keep_default_na=False)
reg = pd.read_csv(out / "npi_regimes.csv")
got = {"records": len(rec), "records_by_country": rec.country.value_counts().to_dict(), "regimes": len(reg),
       "notes_without_cache_result": len(pd.read_csv(out / "extraction_failed.csv"))}
bad = [k for k, v in got.items() if ref[k] != v]
for name, e in ref["pansim_exports"].items():
    n = len(json.loads((out / "pansim" / name).read_text())["rules"])
    if n != e["rules"]:
        bad.append(f"{name}: {n} rules, reference {e['rules']}")
print("IDENTICAL to reference" if not bad else f"DIFFERENCES: {bad}")
sys.exit(1 if bad else 0)
