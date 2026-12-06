"""Regional hierarchy (build-geography with jaras and boundaries) and the PanSim regions file (pansim-regions)."""
from __future__ import annotations

import io
import json
from pathlib import Path
from typing import Any

import pandas as pd
import pytest

pytest.importorskip("shapely")
pytest.importorskip("pyproj")

from pyproj import Transformer  # noqa: E402

from aurorai_npi import cli, geography  # noqa: E402
from aurorai_npi.regions import assign_regions, write_regions_file  # noqa: E402

# Szeged city centre in the Hungarian EOV grid (EPSG:23700), as PanSim's Szeged files write it: [northing, easting]
SZEGED_EOV_YX = (102000.0, 735000.0)


def _square(cx: float, cy: float, half: float) -> dict[str, Any]:
    ring = [[cx - half, cy - half], [cx + half, cy - half], [cx + half, cy + half], [cx - half, cy + half], [cx - half, cy - half]]
    return {"type": "Polygon", "coordinates": [ring]}


def _szeged_3035() -> tuple[float, float]:
    x, y = Transformer.from_crs("EPSG:23700", "EPSG:3035", always_xy=True).transform(SZEGED_EOV_YX[1], SZEGED_EOV_YX[0])
    return float(x), float(y)


def _write_geo(d: Path) -> tuple[float, float]:
    """Two Hungarian LAU squares side by side (10 km wide) around Szeged, and two Turkish NUTS3 squares."""
    d.mkdir(parents=True, exist_ok=True)
    cx, cy = _szeged_3035()
    lau = {
        "type": "FeatureCollection",
        "features": [
            {"type": "Feature", "properties": {"CNTR_CODE": "HU", "LAU_ID": "33367", "LAU_NAME": "Szeged"}, "geometry": _square(cx, cy, 5000)},
            {"type": "Feature", "properties": {"CNTR_CODE": "HU", "LAU_ID": "08198", "LAU_NAME": "Algyő"}, "geometry": _square(cx + 10000, cy, 5000)},
            {"type": "Feature", "properties": {"CNTR_CODE": "BE", "LAU_ID": "11001", "LAU_NAME": "Aartselaar"}, "geometry": _square(cx, cy, 5000)},
        ],
    }
    nuts3 = {
        "type": "FeatureCollection",
        "features": [
            {"type": "Feature", "properties": {"CNTR_CODE": "TR", "NUTS_ID": "TR100", "NAME_LATN": "Istanbul"}, "geometry": _square(0, 0, 1000)},
            {"type": "Feature", "properties": {"CNTR_CODE": "TR", "NUTS_ID": "TR510", "NAME_LATN": "Ankara"}, "geometry": _square(3000, 0, 1000)},
        ],
    }
    (d / "lau_boundaries.geojson").write_text(json.dumps(lau), encoding="utf8")
    (d / "nuts3_boundaries.geojson").write_text(json.dumps(nuts3), encoding="utf8")
    pd.DataFrame(
        [
            {"country": "HU", "nuts0": "HU", "nuts1": "HU3", "nuts2": "HU33", "nuts3": "HU333", "lau_code": "33367", "lau_name": "Szeged",
             "intermediate_kind": "jaras", "intermediate_id": "075", "intermediate_name": "Szegedi"},
            {"country": "HU", "nuts0": "HU", "nuts1": "HU3", "nuts2": "HU33", "nuts3": "HU333", "lau_code": "08198", "lau_name": "Algyő",
             "intermediate_kind": "jaras", "intermediate_id": "075", "intermediate_name": "Szegedi"},
        ]
    ).to_csv(d / "lau_hierarchy.csv", index=False)
    return cx, cy


def _locs(rows: list[tuple[str, float | None, float | None]]) -> pd.DataFrame:
    return pd.DataFrame(rows, columns=["location_id", "a", "b"])


def test_points_are_placed_in_lau_with_full_hierarchy(tmp_path: Path) -> None:
    cx, cy = _write_geo(tmp_path)
    locs = _locs(
        [
            ("in_szeged", cx + 100, cy - 200),
            ("in_algyo", cx + 9000, cy),
            ("snapped", cx - 5500, cy),  # 500 m west of Szeged's polygon
            ("far", cx - 20000, cy),  # 15 km away
            ("no_coords", None, None),
        ]
    )
    res = assign_regions(locs, "HU", "EPSG:3035", tmp_path, snap_km=1.0)
    t = res.table.set_index("location_id")
    assert t.loc["in_szeged", "codes"] == "33367;HU-jaras-075;HU333;HU33;HU3;HU"
    assert t.loc["in_algyo", "unit"] == "08198"
    assert (t.loc["snapped", "unit"], t.loc["snapped", "method"]) == ("33367", "nearest")
    assert t.loc["snapped", "distance_m"] == pytest.approx(500, abs=1)
    assert t.loc["far", "method"] == "unassigned" and t.loc["far", "codes"] == ""
    assert t.loc["no_coords", "method"] == "unassigned"
    s = res.summary
    assert (s["level"], s["assigned_within"], s["assigned_nearest"], s["unassigned"], s["units"]) == ("LAU", 2, 1, 2, 2)
    assert "hint" not in s
    # other countries' polygons are ignored (the BE square lies on top of Szeged)
    assert "11001" not in set(t["unit"])


def test_eov_coordinates_with_northing_first_need_axis_order_yx(tmp_path: Path) -> None:
    _write_geo(tmp_path)
    locs = _locs([("f4_szeged", *SZEGED_EOV_YX), ("f4_szeged_2", SZEGED_EOV_YX[0] + 500, SZEGED_EOV_YX[1] - 500)])
    good = assign_regions(locs, "HU", "EPSG:23700", tmp_path, axis_order="yx")
    assert list(good.table["unit"]) == ["33367", "33367"]
    wrong = assign_regions(locs, "HU", "EPSG:23700", tmp_path, axis_order="xy")
    assert wrong.summary["unassigned"] == 2
    assert "axis-order" in wrong.summary["hint"]
    with pytest.raises(ValueError, match="axis_order"):
        assign_regions(locs, "HU", "EPSG:23700", tmp_path, axis_order="zz")


def test_countries_without_lau_use_nuts3(tmp_path: Path) -> None:
    _write_geo(tmp_path)
    res = assign_regions(_locs([("a", 10, 10), ("b", 3100, -50)]), "TR", "EPSG:3035", tmp_path)
    assert res.summary["level"] == "NUTS3"
    assert list(res.table["codes"]) == ["TR100;TR10;TR1;TR", "TR510;TR51;TR5;TR"]
    with pytest.raises(ValueError, match="no NUTS3 boundaries"):
        assign_regions(_locs([("a", 0, 0)]), "IT", "EPSG:3035", tmp_path)


def test_regions_file_format_matches_pansim_reader(tmp_path: Path) -> None:
    cx, cy = _write_geo(tmp_path)
    res = assign_regions(_locs([("L1", cx, cy), ("L2", cx - 50000, cy)]), "HU", "EPSG:3035", tmp_path)
    out = write_regions_file(res, tmp_path / "out" / "regions.csv")
    lines = out.read_text(encoding="utf8").splitlines()
    assert lines[0].startswith("#")  # comment line (PanSim skips it)
    assert lines[1] == "locationID,regions"  # header (PanSim accepts one header line)
    assert lines[2:] == ["L1,33367;HU-jaras-075;HU333;HU33;HU3;HU"]  # unassigned locations are left out
    table = pd.read_csv(out.with_suffix(".assignment.csv"), dtype=str, keep_default_na=False)
    assert list(table["method"]) == ["within", "unassigned"]


def test_cli_pansim_regions_writes_file_and_manifest(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    _write_geo(tmp_path / "geo")
    places = {"places": [{"ID": "f4_1", "type": 4, "coordinates": list(SZEGED_EOV_YX)}, {"ID": "f2_2", "type": 2, "coordinates": [0, 0]}]}
    (tmp_path / "locations.json").write_text(json.dumps(places), encoding="utf8")
    out = tmp_path / "regions.csv"
    cli.main(
        ["pansim-regions", "--locations", str(tmp_path / "locations.json"), "--country", "HU", "--crs", "EPSG:23700",
         "--axis-order", "yx", "--geo-dir", str(tmp_path / "geo"), "--out", str(out)]
    )
    text = capsys.readouterr().out
    assert "2 locations: 1 inside a LAU polygon" in text and "1 unassigned" in text
    assert out.read_text(encoding="utf8").splitlines()[-1] == "f4_1,33367;HU-jaras-075;HU333;HU33;HU3;HU"
    manifest = json.loads(out.with_suffix(".manifest.json").read_text(encoding="utf8"))
    sids = {s["id"] for s in manifest["data_sources"]}
    assert {"gisco_lau_boundaries", "ksh_gazetteer"} <= sids
    lau_src = next(s for s in manifest["data_sources"] if s["id"] == "gisco_lau_boundaries")
    assert lau_src["commercial_use_allowed"] is False and "EuroGeographics" in lau_src["attribution"]


def test_build_geography_adds_jaras_and_boundaries(tmp_path: Path) -> None:
    nuts_csv = "NUTS_ID,NUTS_NAME,CNTR_CODE\nHU333,Csongrád-Csanád,HU\nTR100,İstanbul,TR\n".encode()
    xl = io.BytesIO()
    with pd.ExcelWriter(xl, engine="openpyxl") as w:
        pd.DataFrame(
            [
                {"NUTS 3 CODE": "HU333", "LAU CODE": "33367", "LAU NAME NATIONAL": "Szeged", "POPULATION": "160000", "DEGURBA": "1"},
                {"NUTS 3 CODE": "HU333", "LAU CODE": "08198", "LAU NAME NATIONAL": "Algyő", "POPULATION": "5000", "DEGURBA": "3"},
            ]
        ).to_excel(w, sheet_name="HU", index=False)
    ksh = io.BytesIO()
    with pd.ExcelWriter(ksh, engine="openpyxl") as w:
        pd.DataFrame(
            [
                {"Helység megnevezése": "Szeged", "Helység KSH kódja": "33367", "Járás kódja": "075 0", "Járás neve": "Szegedi"},
                {"Helység megnevezése": "Algyő", "Helység KSH kódja": "8198", "Járás kódja": "075 0", "Járás neve": "Szegedi"},
            ]
        ).to_excel(w, sheet_name="Helységek", index=False, startrow=2)
    boundary = {"type": "FeatureCollection", "features": [
        {"type": "Feature", "properties": {"CNTR_CODE": "HU", "LAU_ID": "33367", "LAU_NAME": "Szeged", "GISCO_ID": "HU_33367", "POP_2021": 1},
         "geometry": _square(0, 0, 10)},
        {"type": "Feature", "properties": {"CNTR_CODE": "AT", "LAU_ID": "1", "LAU_NAME": "x", "GISCO_ID": "AT_1"}, "geometry": _square(0, 0, 10)},
    ]}
    nuts3_b = {"type": "FeatureCollection", "features": [
        {"type": "Feature", "properties": {"CNTR_CODE": "TR", "NUTS_ID": "TR100", "NAME_LATN": "Istanbul"}, "geometry": _square(0, 0, 10)},
    ]}
    urls: list[str] = []

    class FakeResp:
        def __init__(self, content: bytes) -> None:
            self.content = content

        def raise_for_status(self) -> None:
            return None

    class FakeSession:
        def get(self, url: str, timeout: int = 60) -> FakeResp:
            urls.append(url)
            if "NUTS_AT_2021" in url:
                return FakeResp(nuts_csv)
            if "EU-27-LAU" in url:
                return FakeResp(xl.getvalue())
            if "hnt_letoltes_2021" in url:
                return FakeResp(ksh.getvalue())
            if "LAU_RG_01M_2021" in url:
                return FakeResp(json.dumps(boundary).encode())
            if "NUTS_RG_01M_2021" in url:
                return FakeResp(json.dumps(nuts3_b).encode())
            raise AssertionError(f"unexpected url: {url}")

    out = geography.build_geography(
        tmp_path / "g", countries=("HU", "TR"), with_catalonia=False, session=FakeSession(), with_jaras=True, boundaries=True
    )
    h = pd.read_csv(out / "lau_hierarchy.csv", dtype=str, keep_default_na=False).set_index("lau_code")
    assert h.loc["33367", "intermediate_kind"] == "jaras"
    assert h.loc["08198", "intermediate_id"] == "075" and h.loc["08198", "intermediate_name"] == "Szegedi"
    assert (out / "hungary_jaras_municipality.csv").exists()
    lau_b = json.loads((out / "lau_boundaries.geojson").read_text(encoding="utf8"))
    assert [f["properties"] for f in lau_b["features"]] == [
        {"GISCO_ID": "HU_33367", "CNTR_CODE": "HU", "LAU_ID": "33367", "LAU_NAME": "Szeged"}
    ]
    assert lau_b["crs_name"] == "EPSG:3035"
    assert len(json.loads((out / "nuts3_boundaries.geojson").read_text(encoding="utf8"))["features"]) == 1
    assert any("hnt_letoltes_2021" in u for u in urls)
