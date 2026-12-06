"""PanSim regions file: the region codes of every location of a PanSim population, for typed rules with a "scope".

A PanSim rule with ``"scope": {"regions": [...]}`` acts on the locations (or, for agent rules, on the agents whose home
is) in those regions. PanSim learns the regions from ``--regions FILE``, a CSV with one line per location::

    locationID,regions
    f4_722000_105800,33367;HU-jaras-075;HU333;HU33;HU3;HU

Each location is placed in a LAU (municipality) by its coordinates (point in polygon, GISCO LAU 2021 boundaries), and
the LAU's hierarchy comes from lau_hierarchy.csv: LAU code, national intermediate unit (Hungarian jaras, Catalan
comarca), NUTS3, NUTS2, NUTS1, country. Codes are spelled as in the standard records, so exported rule scopes match
(LAU: national code; NUTS: NUTS 2021 code; intermediate: ``<country>-<kind>-<id>``). For Turkiye, which has no LAU in
the GISCO tables, locations are placed in NUTS3 provinces.

Boundaries are the GISCO 1:1 million generalisation: a location near a municipal border may fall just outside its
municipality's polygon, or into the neighbour's. Points outside every polygon are snapped to the nearest one within
``snap_km`` and reported; farther points stay unassigned and are listed.
"""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from .geography import BOUNDARY_CRS, intermediate_code


@dataclass
class RegionsResult:
    table: pd.DataFrame  # location_id, x, y, unit, method, distance_m, codes
    summary: dict[str, Any] = field(default_factory=dict)


def _load_locations(path: str | Path) -> pd.DataFrame:
    data = json.loads(Path(path).read_text(encoding="utf8"))
    places = data["places"] if isinstance(data, dict) else data
    rows = []
    for p in places:
        c = p.get("coordinates") or [None, None]
        rows.append((str(p["ID"]), c[0] if len(c) > 0 else None, c[1] if len(c) > 1 else None))
    return pd.DataFrame(rows, columns=["location_id", "a", "b"])


def _load_polygons(path: Path, country: str, id_field: str) -> tuple[list[str], list[Any]]:
    import shapely

    fc = json.loads(path.read_text(encoding="utf8"))
    ids, geoms = [], []
    for f in fc["features"]:
        p = f["properties"]
        if p.get("CNTR_CODE") != country or f.get("geometry") is None:
            continue
        ids.append(str(p[id_field]))
        geoms.append(shapely.geometry.shape(f["geometry"]))
    return ids, geoms


def assign_regions(
    locations: pd.DataFrame,
    country: str,
    crs: str,
    geo_dir: str | Path,
    axis_order: str = "xy",
    snap_km: float = 1.0,
) -> RegionsResult:
    """Place each location (columns location_id, a, b: the two coordinates as in the PanSim file) in a LAU (or, for
    countries without LAU, a NUTS3 unit) and return its region codes."""
    import shapely
    from pyproj import Transformer

    if axis_order not in ("xy", "yx"):
        raise ValueError("axis_order must be 'xy' (first coordinate is easting/longitude) or 'yx' (first is northing/latitude)")
    geo = Path(geo_dir)
    hierarchy = pd.read_csv(geo / "lau_hierarchy.csv", dtype=str, keep_default_na=False)
    hierarchy = hierarchy[hierarchy["country"] == country]
    use_lau = len(hierarchy) > 0 and (geo / "lau_boundaries.geojson").exists()
    if use_lau:
        unit_ids, polygons = _load_polygons(geo / "lau_boundaries.geojson", country, "LAU_ID")
        level = "LAU"
    else:
        if not (geo / "nuts3_boundaries.geojson").exists():
            raise FileNotFoundError(f"no boundaries for {country} in {geo}: run build-geography --boundaries")
        unit_ids, polygons = _load_polygons(geo / "nuts3_boundaries.geojson", country, "NUTS_ID")
        level = "NUTS3"
    if not polygons:
        raise ValueError(f"no {level} boundaries for country {country} in {geo}")

    loc = locations.copy()
    a = pd.to_numeric(loc["a"], errors="coerce").to_numpy(dtype=float)
    b = pd.to_numeric(loc["b"], errors="coerce").to_numpy(dtype=float)
    x, y = (a, b) if axis_order == "xy" else (b, a)
    valid = np.isfinite(x) & np.isfinite(y)
    tx, ty = Transformer.from_crs(crs, BOUNDARY_CRS, always_xy=True).transform(np.where(valid, x, 0.0), np.where(valid, y, 0.0))
    points = shapely.points(np.asarray(tx), np.asarray(ty))
    tree = shapely.STRtree(polygons)

    unit = np.full(len(loc), -1, dtype=np.int64)
    method = np.array(["unassigned"] * len(loc), dtype=object)
    distance = np.full(len(loc), np.nan)
    idx_valid = np.nonzero(valid)[0]
    if len(idx_valid):
        pt_i, poly_i = tree.query(points[idx_valid], predicate="within")
        first: dict[int, int] = {}
        for pi, gi in zip(pt_i, poly_i, strict=True):
            first.setdefault(int(pi), int(gi))  # a point on a shared border: the first polygon
        for pi, gi in first.items():
            unit[idx_valid[pi]] = gi
            method[idx_valid[pi]] = "within"
            distance[idx_valid[pi]] = 0.0
        outside = idx_valid[unit[idx_valid] < 0]
        if len(outside):
            near_pt, near_poly = tree.query_nearest(points[outside], return_distance=False, all_matches=False)
            d = shapely.distance(points[outside][near_pt], np.asarray(polygons, dtype=object)[near_poly])
            for k, (pi, gi) in enumerate(zip(near_pt, near_poly, strict=True)):
                i = outside[pi]
                distance[i] = float(d[k])
                if d[k] <= snap_km * 1000.0:
                    unit[i] = int(gi)
                    method[i] = "nearest"

    # hierarchy of each unit
    if level == "LAU":
        h = hierarchy.drop_duplicates("lau_code").set_index("lau_code")

        def codes_for(uid: str) -> list[str]:
            if uid not in h.index:
                return [uid]
            r = h.loc[uid]
            inter = intermediate_code(country, str(r.get("intermediate_kind", "")), str(r.get("intermediate_id", "")))
            return [c for c in [uid, inter, r["nuts3"], r["nuts2"], r["nuts1"], r["nuts0"]] if c]
    else:

        def codes_for(uid: str) -> list[str]:
            return [uid, uid[:4], uid[:3], uid[:2]]

    unit_codes = [";".join(codes_for(u)) for u in unit_ids]
    loc["x"], loc["y"] = x, y
    loc["unit"] = [unit_ids[u] if u >= 0 else "" for u in unit]
    loc["method"] = method
    loc["distance_m"] = np.round(distance, 1)
    loc["codes"] = [unit_codes[u] if u >= 0 else "" for u in unit]
    assigned = loc["unit"] != ""
    summary: dict[str, Any] = {
        "country": country,
        "level": level,
        "crs": crs,
        "axis_order": axis_order,
        "locations": int(len(loc)),
        "assigned_within": int((loc["method"] == "within").sum()),
        "assigned_nearest": int((loc["method"] == "nearest").sum()),
        "unassigned": int((~assigned).sum()),
        "units": int(loc.loc[assigned, "unit"].nunique()),
        "snap_km": snap_km,
    }
    if len(loc) and summary["unassigned"] > 0.5 * len(loc):
        summary["hint"] = (
            "most locations fall outside the country's boundaries: check --crs and --axis-order "
            "(e.g. the Hungarian EOV grid, EPSG:23700, is often written northing first: --axis-order yx)"
        )
    return RegionsResult(loc[["location_id", "x", "y", "unit", "method", "distance_m", "codes"]], summary)


def write_regions_file(result: RegionsResult, out: str | Path) -> Path:
    """Write the PanSim --regions file (assigned locations only) and, next to it, the full assignment table."""
    out = Path(out)
    out.parent.mkdir(parents=True, exist_ok=True)
    t = result.table
    with open(out, "w", encoding="utf8") as f:
        f.write("# PanSim regions file (--regions): locationID,code[;code...]. Written by aurorai-npi pansim-regions.\n")
        f.write("locationID,regions\n")
        for lid, codes in zip(t["location_id"], t["codes"], strict=True):
            if codes:
                f.write(f"{lid},{codes}\n")
    t.to_csv(out.with_suffix(".assignment.csv"), index=False)
    return out


def build_pansim_regions(
    locations_path: str | Path, country: str, crs: str, geo_dir: str | Path, out: str | Path, axis_order: str = "xy", snap_km: float = 1.0
) -> RegionsResult:
    res = assign_regions(_load_locations(locations_path), country, crs, geo_dir, axis_order, snap_km)
    write_regions_file(res, out)
    return res
