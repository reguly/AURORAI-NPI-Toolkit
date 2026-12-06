"""Geography: NUTS 2021 / LAU hierarchy, free-text place resolution, and a builder that fetches the reference tables.

Hierarchy: NUTS0 > NUTS1 > NUTS2 > NUTS3 > [national intermediate level: Catalan comarca, Hungarian jaras] > LAU.
Reference tables (built once with `aurorai-npi build-geography`, or taken from inputs/geography):
  lau_hierarchy.csv   country,nuts0,nuts1,nuts2,nuts3,comarca_id,comarca_name,lau_code,lau_name,population_2021,degurba,
                      intermediate_kind,intermediate_id,intermediate_name
  nuts_2021.csv       nuts_id,name,level,country
  lau_boundaries.geojson, nuts3_boundaries.geojson   (with --boundaries; GISCO 1:1 million, EPSG:3035)

Belgium's arrondissements and Italy's provinces are NUTS3, so they need no intermediate level. Turkiye has no LAU in
the Eurostat/GISCO tables: its finest level here is the province (il, NUTS3).
"""
from __future__ import annotations

import io
import re
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

import pandas as pd

from .common import cfg_csv, is_missing, norm_name

EUROSTAT_LAU_NUTS_URL = "https://ec.europa.eu/eurostat/documents/345175/501971/EU-27-LAU-2021-NUTS-2021.xlsx"
GISCO_NUTS_URL = "https://gisco-services.ec.europa.eu/distribution/v2/nuts/csv/NUTS_AT_2021.csv"
IDESCAT_NODES = "https://api.idescat.cat/emex/v1/nodes.json?tipus=mun&lang=en"
IDESCAT_MUN = "https://api.idescat.cat/emex/v1/dades.json?id={id}&lang=en"
KSH_GAZETTEER_URL = "https://www.ksh.hu/docs/helysegnevtar/hnt_letoltes_{year}.xlsx"
GISCO_LAU_BOUNDARIES_URL = "https://gisco-services.ec.europa.eu/distribution/v2/lau/geojson/LAU_RG_01M_2021_3035.geojson"
GISCO_NUTS3_BOUNDARIES_URL = "https://gisco-services.ec.europa.eu/distribution/v2/nuts/geojson/NUTS_RG_01M_2021_3035_LEVL_3.geojson"
BOUNDARY_CRS = "EPSG:3035"  # ETRS89 / LAEA Europe, metres
PILOT_COUNTRIES = ("HU", "BE", "ES", "IT", "TR")
INTERMEDIATE_COLUMNS = ["intermediate_kind", "intermediate_id", "intermediate_name"]


def intermediate_code(country: str, kind: str, unit_id: str) -> str:
    """Region code of a national intermediate unit, e.g. 'HU-jaras-075' (Szegedi), 'ES-comarca-06' (Anoia) (empty if none)."""
    return f"{country}-{kind}-{unit_id}" if kind and unit_id else ""


def read_ksh_jaras(content: bytes) -> pd.DataFrame:
    """Settlement -> jaras (district) from the KSH gazetteer workbook (first sheet, header on the third row).

    'Járás kódja' is written '075 1': the three-digit district code, then 1 if the settlement is the district seat."""
    d = pd.read_excel(io.BytesIO(content), sheet_name=0, header=2, dtype=str)
    d = d.rename(columns={"Helység KSH kódja": "lau_code", "Járás kódja": "jaras_id", "Járás neve": "jaras_name"})
    d = d[["lau_code", "jaras_id", "jaras_name"]].dropna(subset=["lau_code"])
    d["lau_code"] = d["lau_code"].str.strip().str.zfill(5)
    d["jaras_id"] = d["jaras_id"].fillna("").str.replace(" ", "", regex=False).str[:3]
    d["jaras_name"] = d["jaras_name"].fillna("").str.strip()
    return d.drop_duplicates("lau_code").reset_index(drop=True)


def _filter_geojson(content: bytes, countries: tuple[str, ...], keep: list[str]) -> dict[str, Any]:
    import json

    fc = json.loads(content)
    feats = []
    for f in fc.get("features", []):
        props = f.get("properties", {})
        if props.get("CNTR_CODE") in countries:
            feats.append({"type": "Feature", "properties": {k: props.get(k) for k in keep}, "geometry": f.get("geometry")})
    return {"type": "FeatureCollection", "crs_name": BOUNDARY_CRS, "features": feats}


def _catalan_comarca(s: Any, cache: Path) -> pd.DataFrame:
    """Municipality -> comarca from the Idescat EMEX API (about 950 requests). A table from an earlier build at
    ``cache`` fills municipalities the API did not answer, or replaces the API when it cannot be reached."""
    import requests

    cached = pd.read_csv(cache, dtype=str, keep_default_na=False) if cache.exists() else None
    try:
        r_nodes = s.get(IDESCAT_NODES, timeout=60)
        r_nodes.raise_for_status()
        nodes = pd.DataFrame(r_nodes.json()["fitxes"]["v"])
    except requests.RequestException as e:
        if cached is None:
            raise
        print(f"note: Idescat unavailable ({type(e).__name__}); reusing the comarca table {cache}")
        return cached

    def one(mid: str) -> tuple[str, str, str]:
        for _ in range(3):
            try:
                resp = s.get(IDESCAT_MUN.format(id=mid), timeout=60)
                resp.raise_for_status()
                cols_res = resp.json()["fitxes"]["cols"]["col"]
                d = {x["scheme"]: x for x in cols_res}
                return mid[:5], d["com"]["id"], d["com"]["content"]
            except Exception:
                time.sleep(1)
        return mid[:5], "", ""

    with ThreadPoolExecutor(8) as ex:
        cm = pd.DataFrame(list(ex.map(one, nodes["id"])), columns=["lau_code", "comarca_id", "comarca_name"])
    missing = cm["comarca_id"] == ""
    if missing.any() and cached is not None:
        prev = cached.drop_duplicates("lau_code").set_index("lau_code")
        fill = cm.loc[missing, "lau_code"].map(prev["comarca_id"]).fillna("")
        cm.loc[missing, "comarca_id"] = fill
        cm.loc[missing, "comarca_name"] = cm.loc[missing, "lau_code"].map(prev["comarca_name"]).fillna("")
        missing = cm["comarca_id"] == ""
    if missing.any():
        print(f"warning: no comarca for {int(missing.sum())} Catalan municipalities (Idescat requests failed)")
    cm.to_csv(cache, index=False)
    return cm


def build_geography(
    out_dir: str | Path,
    countries: tuple[str, ...] = PILOT_COUNTRIES,
    with_catalonia: bool = True,
    session: Any = None,
    with_jaras: bool = False,
    ksh_year: int = 2021,
    boundaries: bool = False,
) -> Path:
    """Download Eurostat LAU->NUTS3 correspondence + GISCO NUTS names (+ Idescat comarca, + KSH jaras) and write the
    reference tables; with ``boundaries``, also the GISCO LAU and NUTS3 boundaries of the countries (for pansim-regions)."""
    import requests

    s = session or requests.Session()
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)

    r_nuts = s.get(GISCO_NUTS_URL, timeout=90)
    r_nuts.raise_for_status()
    nuts = pd.read_csv(io.BytesIO(r_nuts.content), encoding="utf-8-sig")
    nuts = nuts.rename(columns={"NUTS_ID": "nuts_id", "NUTS_NAME": "name", "CNTR_CODE": "country"})
    nuts["level"] = nuts["nuts_id"].str.len() - 2
    nuts[["nuts_id", "name", "level", "country"]].to_csv(out / "nuts_2021.csv", index=False)

    r_xl = s.get(EUROSTAT_LAU_NUTS_URL, timeout=180)
    r_xl.raise_for_status()
    xf = pd.ExcelFile(io.BytesIO(r_xl.content))
    available_sheets = set(xf.sheet_names)
    frames = []
    missing_lau: list[str] = []
    for c in countries:
        if c not in available_sheets:
            missing_lau.append(c)
            continue
        d = pd.read_excel(xf, sheet_name=c, dtype=str)
        d["country"] = c
        frames.append(d)
    if missing_lau:
        print(
            f"note: no LAU sheet for {', '.join(missing_lau)} in Eurostat EU-27 LAU workbook "
            "(NUTS 2021 codes from GISCO are still included in nuts_2021.csv)"
        )
    cols = [
        "country",
        "nuts0",
        "nuts1",
        "nuts2",
        "nuts3",
        "comarca_id",
        "comarca_name",
        "lau_code",
        "lau_name",
        "population_2021",
        "degurba",
    ]
    cols += INTERMEDIATE_COLUMNS
    if boundaries:
        import json

        r_lau_b = s.get(GISCO_LAU_BOUNDARIES_URL, timeout=600)
        r_lau_b.raise_for_status()
        (out / "lau_boundaries.geojson").write_text(
            json.dumps(_filter_geojson(r_lau_b.content, countries, ["GISCO_ID", "CNTR_CODE", "LAU_ID", "LAU_NAME"])), encoding="utf8"
        )
        r_n3 = s.get(GISCO_NUTS3_BOUNDARIES_URL, timeout=600)
        r_n3.raise_for_status()
        (out / "nuts3_boundaries.geojson").write_text(
            json.dumps(_filter_geojson(r_n3.content, countries, ["NUTS_ID", "CNTR_CODE", "NAME_LATN"])), encoding="utf8"
        )
    if not frames:
        pd.DataFrame(columns=cols).to_csv(out / "lau_hierarchy.csv", index=False)
        return out
    h = pd.concat(frames, ignore_index=True).rename(
        columns={
            "NUTS 3 CODE": "nuts3",
            "LAU CODE": "lau_code",
            "LAU NAME NATIONAL": "lau_name",
            "POPULATION": "population_2021",
            "DEGURBA": "degurba",
        }
    )
    h["nuts2"], h["nuts1"], h["nuts0"] = h.nuts3.str[:4], h.nuts3.str[:3], h.nuts3.str[:2]
    h["population_2021"] = pd.to_numeric(h["population_2021"], errors="coerce")
    h["comarca_id"] = ""
    h["comarca_name"] = ""
    if with_catalonia and "ES" in countries and "ES" in available_sheets:
        cm = _catalan_comarca(s, out / "catalonia_comarca_municipality.csv")
        h = h.drop(columns=["comarca_id", "comarca_name"]).merge(cm, on="lau_code", how="left")
        h.loc[h.country != "ES", ["comarca_id", "comarca_name"]] = ""
        h[["comarca_id", "comarca_name"]] = h[["comarca_id", "comarca_name"]].fillna("")
    for c in INTERMEDIATE_COLUMNS:
        h[c] = ""
    is_comarca = (h.country == "ES") & (h["comarca_id"].astype(str) != "")
    h.loc[is_comarca, "intermediate_kind"] = "comarca"
    h.loc[is_comarca, "intermediate_id"] = h.loc[is_comarca, "comarca_id"]
    h.loc[is_comarca, "intermediate_name"] = h.loc[is_comarca, "comarca_name"]
    if with_jaras and "HU" in countries and "HU" in available_sheets:
        r_ksh = s.get(KSH_GAZETTEER_URL.format(year=ksh_year), timeout=180)
        r_ksh.raise_for_status()
        jaras = read_ksh_jaras(r_ksh.content)
        jaras.to_csv(out / "hungary_jaras_municipality.csv", index=False)
        m = h.loc[h.country == "HU", ["lau_code"]].merge(jaras, on="lau_code", how="left")
        hu = h.country == "HU"
        found = m["jaras_id"].fillna("").to_numpy() != ""
        idx = h.index[hu][found]
        h.loc[idx, "intermediate_kind"] = "jaras"
        h.loc[idx, "intermediate_id"] = m.loc[found, "jaras_id"].to_numpy()
        h.loc[idx, "intermediate_name"] = m.loc[found, "jaras_name"].to_numpy()
    h[cols].to_csv(out / "lau_hierarchy.csv", index=False)
    return out


_NOISE = re.compile(
    r"(\d{1,2}/\d{1,2}/\d{4}\s*:?|#\S*|\([^)]*\)|\s-\s.*$|\bin the province of\b.*$|\bprovincia de\b.*$)", re.I
)


class GeoIndex:
    """Lookup of NUTS and LAU units, and resolution of RMD sub-national fields."""

    def __init__(self, geo_dir: str | Path) -> None:
        d = Path(geo_dir)
        self.nuts = pd.read_csv(d / "nuts_2021.csv", dtype=str, keep_default_na=False)
        self.nuts["level"] = self.nuts["level"].astype(int)
        self.lau = pd.read_csv(d / "lau_hierarchy.csv", dtype=str, keep_default_na=False)
        self._lau_idx: dict[str, dict[str, list[str]]] = {}
        self._nuts3_idx: dict[str, dict[str, str]] = {}
        for c, g in self.lau.groupby("country"):
            idx: dict[str, list[str]] = {}
            for code, name in zip(g.lau_code, g.lau_name, strict=True):
                for v in self._variants(name):
                    idx.setdefault(v, []).append(code)
            self._lau_idx[str(c)] = idx
        for c, g in self.nuts[self.nuts.level == 3].groupby("country"):
            self._nuts3_idx[str(c)] = {norm_name(n): i for i, n in zip(g.nuts_id, g.name, strict=True)}
        gm = cfg_csv("geo_name_map.csv")
        self._name_map: dict[tuple[str, str], tuple[str, int]] = {
            (r.country, norm_name(r.source_name)): (r.nuts_code, int(r.nuts_level)) for r in gm.itertuples()
        }
        self._lau_nuts3: dict[tuple[str, str], str] = {
            (r.country, r.lau_code): r.nuts3 for r in self.lau.itertuples()
        }

    @staticmethod
    def _variants(name: str) -> set[str]:
        v = {norm_name(name)}
        m = re.match(r"^(.*),\s*(l'|el|la|els|les|los|las|o|a)\s*$", name.strip(), re.I)
        if m:
            v.add(norm_name(m.group(2) + m.group(1)))
        for part in re.split(r"[/]", name):
            v.add(norm_name(part))
        return {x for x in v if x}

    def resolve_names(self, country: str, text: str) -> tuple[list[str], list[str]]:
        """Resolve free-text place names (RMD Geo_area) to LAU codes. Returns (codes, unresolved_tokens).

        Splits on ';' and '|'; removes dates and parentheses; when a token is not itself a LAU name it is split on
        'y', 'and', 'e', 'i', 'et' and commas. Ambiguous names (same name, several LAU) stay unresolved: the caller
        must disambiguate with a parent region.
        """
        idx = self._lau_idx.get(country, {})
        codes: list[str] = []
        rest: list[str] = []
        for tok in re.split(r"[;|]", text or ""):
            tok = _NOISE.sub(" ", tok).strip(" .:,")
            if not tok:
                continue
            parts = [p.strip() for p in re.split(r"\s+(?:y|and|e|i|et)\s+|,\s*", tok) if p.strip()]
            pieces = [tok] if idx.get(norm_name(tok)) or len(parts) <= 1 else parts
            for piece in pieces:
                hit = idx.get(norm_name(piece))
                if hit and len(hit) == 1:
                    if hit[0] not in codes:
                        codes.append(hit[0])
                else:
                    rest.append(piece)
        return codes, sorted(set(rest))

    def nuts_of_lau(self, country: str, code: str) -> tuple[str | None, str | None, str | None, str | None]:
        n3 = self._lau_nuts3.get((country, code))
        return (n3, n3[:4], n3[:3], n3[:2]) if n3 else (None, None, None, None)

    def resolve_rmd(self, iso2: str, geo_level: Any, level1: Any, level2: Any, geo_area: Any) -> dict[str, str]:
        """Return geography fields for one RMD record (see schema). Coarsest unit that exactly covers the scope."""
        res = dict(
            nuts0=iso2 if iso2 != "GR" else "EL",
            nuts1="",
            nuts2="",
            nuts3="",
            geo_code=iso2,
            geo_scheme="NUTS2021",
            geo_nuts_level="0",
            geo_resolution_needed="",
            lau_codes_resolved="",
            lau_names_unresolved="",
        )
        if res["nuts0"] == "EL":
            res["geo_code"] = "EL"
        gl = "" if is_missing(geo_level) else str(geo_level).lower()
        l1 = "" if is_missing(level1) else str(level1)
        l2 = "" if is_missing(level2) else str(level2)
        if gl in ("regional", "local") and l1:
            hit = self._name_map.get((iso2, norm_name(l1)))
            if hit:
                code, lvl = hit
                res.update(
                    geo_code=code,
                    geo_nuts_level=str(lvl),
                    nuts1=code[:3],
                    nuts2=code[:4] if lvl >= 2 else "",
                )
                if lvl == 1:
                    res["nuts1"] = code
            else:
                res["geo_resolution_needed"] = f"unmapped sub-national name: {l1}"
        elif gl in ("regional", "local") and not l1:
            res["geo_resolution_needed"] = "regional/local record without region name"
        if l2:
            n3 = self._nuts3_idx.get(iso2, {}).get(norm_name(l2))
            if n3:
                res.update(
                    geo_code=n3,
                    geo_nuts_level="3",
                    nuts3=n3,
                    nuts2=n3[:4],
                    nuts1=n3[:3],
                    geo_resolution_needed="",
                )
        ga = "" if is_missing(geo_area) else str(geo_area)
        if gl == "local" or (gl == "regional" and ga):
            if ga and iso2 in self._lau_idx:
                codes, unres = self.resolve_names(iso2, ga)
                res["lau_codes_resolved"] = ";".join(codes)
                res["lau_names_unresolved"] = " | ".join(unres)
                if codes and not unres:
                    n3s = {self.nuts_of_lau(iso2, c)[0] for c in codes}
                    res.update(
                        geo_code=";".join(codes),
                        geo_scheme="LAU (national code, GISCO 2021)",
                        geo_nuts_level="LAU",
                        geo_resolution_needed="",
                    )
                    if len(n3s) == 1:
                        n3_only = n3s.pop()
                        if n3_only:
                            res.update(nuts3=n3_only, nuts2=n3_only[:4], nuts1=n3_only[:3])
                elif gl == "local":
                    res["geo_resolution_needed"] = "place names not (fully) resolved to LAU codes"
            elif ga and gl == "local":
                res["geo_resolution_needed"] = "free-text place names; LAU list not loaded for country"
        return res
