"""Shared functions for the high-resolution tree-health workflow (notebooks 01-06).

Data: swisstopo SWISSIMAGE 10 cm (RGB, free), swissSURFACE3D Raster and swissALTI3D
(canopy height model), BAFU/WSL forest mixture (share of deciduous trees, 10 m).
All layers are read as windows from cloud-optimised GeoTIFFs on data.geo.admin.ch, so
only the study areas are stored on disk.

The loaders are ready for SWISSIMAGE RS (16 bit, NIR-R-G-B). If RS tiles are ordered from
swisstopo, put them in data/hr.nosync/rs/<aoi>/ and call `build_inputs(..., rs_dir=...)`:
NDVI then replaces the RGB greenness index everywhere.

Grid: LV95 (EPSG:2056), 0.5 m. Crowns of mature beech are 6-15 m wide, i.e. 12-30 pixels,
and 0.5 m is the native resolution of the canopy height model.
"""
from __future__ import annotations

import json
import os
from pathlib import Path

os.environ.setdefault("KMP_DUPLICATE_LIB_OK", "TRUE")  # conda + pip OpenMP on macOS

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
DATA_HR = ROOT / "data" / "hr.nosync"           # .nosync: kept out of iCloud Drive
FIGS = ROOT / "results" / "figures" / "hr"
TABLES = ROOT / "results" / "tables" / "hr"
MAPS = ROOT / "results" / "maps"
for _p in (DATA_HR, FIGS, TABLES, MAPS):
    _p.mkdir(parents=True, exist_ok=True)

CRS = "EPSG:2056"
RES = 0.5               # metres per pixel
TILE_M = 1000           # swisstopo tiles are 1 km x 1 km
STAC = "https://data.geo.admin.ch/api/stac/v0.9"
COL_IMG = "ch.swisstopo.swissimage-dop10"
COL_DSM = "ch.swisstopo.swisssurface3d-raster"
COL_DTM = "ch.swisstopo.swissalti3d"
FOREST_MIX_URL = ("https://data.geo.admin.ch/ch.bafu.landesforstinventar-waldmischungsgrad/"
                  "landesforstinventar-waldmischungsgrad/landesforstinventar-waldmischungsgrad_2056.tif")
WMTS_SWISSIMAGE = "https://wmts.geo.admin.ch/1.0.0/ch.swisstopo.swissimage/default/current/3857/{z}/{x}/{y}.jpeg"
WMTS_GREY = "https://wmts.geo.admin.ch/1.0.0/ch.swisstopo.pixelkarte-grau/default/current/3857/{z}/{x}/{y}.jpeg"
ATTRIBUTION = "© swisstopo, BAFU/WSL"

CHM_SCALE = 6.0         # CHM metres -> uint8 band (0-42 m)
MIN_TREE_H = 5.0        # minimum crown top height (m)
CANOPY_H = 3.0          # canopy mask threshold (m)

# --------------------------------------------------------------------------
# Areas of interest: lists of swisstopo 1 km tiles (lower-left km in LV95)
# --------------------------------------------------------------------------
AOIS = {
    "fricktal_train": dict(
        label="Fricktal AG: Wegenstetten / Gipf-Oberfrick", canton="AG", role="train",
        tiles=["2638-1260", "2639-1260"], years=[2018, 2021, 2024], leaf_on=[2018, 2024], leaf_off=2021,
    ),
    "fricktal_val": dict(
        label="Fricktal AG: Schupfart", canton="AG", role="validation",
        tiles=["2639-1261"], years=[2018, 2021, 2024], leaf_on=[2018, 2024], leaf_off=2021,
    ),
    "ajoie_test": dict(
        label="Ajoie JU: Miécourt / Fregiécourt", canton="JU", role="test",
        tiles=["2580-1250", "2581-1250"], years=[2020, 2023], leaf_on=[2020], leaf_off=2023,
    ),
}
HEALTH_CLASSES = {0: "background", 1: "healthy", 2: "stressed", 3: "dead"}
HEALTH_COLORS = {1: "#2e7d32", 2: "#f9a825", 3: "#c62828"}


def aoi_dir(aoi: str) -> Path:
    p = DATA_HR / aoi
    p.mkdir(parents=True, exist_ok=True)
    return p


def aoi_bounds(aoi: str):
    """(xmin, ymin, xmax, ymax) in LV95 covering all tiles of the AOI."""
    e = [int(t.split("-")[0]) * 1000 for t in AOIS[aoi]["tiles"]]
    n = [int(t.split("-")[1]) * 1000 for t in AOIS[aoi]["tiles"]]
    return min(e), min(n), max(e) + TILE_M, max(n) + TILE_M


def aoi_transform(aoi: str):
    from rasterio.transform import from_origin
    xmin, ymin, xmax, ymax = aoi_bounds(aoi)
    return from_origin(xmin, ymax, RES, RES), (int((ymax - ymin) / RES), int((xmax - xmin) / RES))


def aoi_gdf():
    """AOI rectangles as GeoDataFrame (LV95)."""
    import geopandas as gpd
    from shapely.geometry import box
    rows = [dict(aoi=k, label=v["label"], canton=v["canton"], role=v["role"],
                 tiles=", ".join(v["tiles"]), years=", ".join(map(str, v["years"])),
                 geometry=box(*aoi_bounds(k))) for k, v in AOIS.items()]
    g = gpd.GeoDataFrame(rows, crs=CRS)
    g["area_km2"] = g.area / 1e6
    return g


# --------------------------------------------------------------------------
# STAC search and windowed reading
# --------------------------------------------------------------------------
def _tile_lonlat(tile: str):
    from pyproj import Transformer
    e, n = [int(x) * 1000 + 500 for x in tile.split("-")]
    return Transformer.from_crs(2056, 4326, always_xy=True).transform(e, n)


def stac_assets(collection: str, tile: str, gsd: str = "0.5") -> dict[int, str]:
    """{year: COG href} for one 1 km tile. gsd: '0.1' / '2' (images), '0.5' / '2' (elevation)."""
    import requests
    lon, lat = _tile_lonlat(tile)
    url = f"{STAC}/collections/{collection}/items"
    feats = requests.get(url, params=dict(bbox=f"{lon-1e-4},{lat-1e-4},{lon+1e-4},{lat+1e-4}", limit=100),
                         timeout=60).json()["features"]
    out = {}
    for f in feats:
        if not f["id"].endswith(tile):
            continue
        year = int(f["id"].split("_")[1])
        for k, a in f["assets"].items():
            if k.endswith(".tif") and f"_{gsd}_" in k:
                out[year] = a["href"]
    return dict(sorted(out.items()))


def read_window(href: str, bounds, res: float = RES, bands=None, resampling="average"):
    """Read `bounds` (LV95) from a COG at `res` m. GDAL picks the nearest overview."""
    import rasterio
    from rasterio.enums import Resampling
    from rasterio.windows import from_bounds
    with rasterio.open(href) as src:
        win = from_bounds(*bounds, transform=src.transform)
        shape = (int(round((bounds[3] - bounds[1]) / res)), int(round((bounds[2] - bounds[0]) / res)))
        idx = bands or list(range(1, src.count + 1))
        arr = src.read(idx, window=win, out_shape=(len(idx), *shape), boundless=True,
                       fill_value=src.nodata if src.nodata is not None else 0,
                       resampling=getattr(Resampling, resampling))
        nodata = src.nodata
    arr = arr.astype("float32") if arr.dtype.kind == "f" else arr
    if nodata is not None and arr.dtype.kind == "f":
        arr[arr == nodata] = np.nan
    return arr


def write_tif(path, arr, aoi, dtype=None, nodata=None, descriptions=None):
    import rasterio
    arr = np.asarray(arr)
    if arr.ndim == 2:
        arr = arr[None]
    transform, _ = aoi_transform(aoi)
    prof = dict(driver="GTiff", height=arr.shape[1], width=arr.shape[2], count=arr.shape[0],
                dtype=dtype or arr.dtype, crs=CRS, transform=transform, compress="deflate",
                tiled=True, blockxsize=256, blockysize=256, nodata=nodata)
    if (dtype or arr.dtype) in ("float32", np.float32):
        prof["predictor"] = 3
    with rasterio.open(path, "w", **prof) as dst:
        dst.write(arr.astype(prof["dtype"]))
        if descriptions:
            for i, d in enumerate(descriptions, 1):
                dst.set_band_description(i, d)
    return Path(path)


def read_tif(path, band=None):
    import rasterio
    with rasterio.open(path) as src:
        a = src.read(band) if band else src.read()
        if src.nodata is not None and a.dtype.kind == "f":
            a = np.where(a == src.nodata, np.nan, a)
    return a


def mosaic(aoi: str, collection: str, year: int | None, gsd: str, bands=None):
    """Read all tiles of an AOI into one array on the AOI grid. year=None: latest available."""
    _, (h, w) = aoi_transform(aoi)
    xmin, ymin, xmax, ymax = aoi_bounds(aoi)
    out, used = None, {}
    for t in AOIS[aoi]["tiles"]:
        assets = stac_assets(collection, t, gsd)
        y = year if year is not None else max(assets)
        if y not in assets:
            raise KeyError(f"{collection} {t}: no {y} (have {list(assets)})")
        e0, n0 = [int(x) * 1000 for x in t.split("-")]
        a = read_window(assets[y], (e0, n0, e0 + TILE_M, n0 + TILE_M), bands=bands)
        if out is None:
            out = np.zeros((a.shape[0], h, w), dtype=a.dtype)
        r0 = int((ymax - (n0 + TILE_M)) / RES)
        c0 = int((e0 - xmin) / RES)
        out[:, r0:r0 + a.shape[1], c0:c0 + a.shape[2]] = a
        used[t] = (y, assets[y])
    return out, used


def download_aoi(aoi: str, overwrite: bool = False) -> dict:
    """Build rgb_<year>.tif, dsm/dtm/chm.tif and forest_mix.tif for one AOI. Returns an inventory."""
    import rasterio
    from rasterio.enums import Resampling
    from rasterio.windows import from_bounds
    d = aoi_dir(aoi)
    inv = {"aoi": aoi, "images": {}, "elevation": {}}
    for y in AOIS[aoi]["years"]:
        p = d / f"rgb_{y}.tif"
        if overwrite or not p.exists():
            a, used = mosaic(aoi, COL_IMG, y, "0.1")
            write_tif(p, a, aoi, "uint8", descriptions=["red", "green", "blue"])
            inv["images"][y] = {t: u for t, (_, u) in used.items()}
    for name, col in (("dsm", COL_DSM), ("dtm", COL_DTM)):
        p = d / f"{name}.tif"
        if overwrite or not p.exists():
            a, used = mosaic(aoi, col, None, "0.5")
            write_tif(p, a[0], aoi, "float32", nodata=-9999.0)
            inv["elevation"][name] = {t: dict(year=y, href=u) for t, (y, u) in used.items()}
    p = d / "chm.tif"
    if overwrite or not p.exists():
        chm = np.clip(read_tif(d / "dsm.tif", 1) - read_tif(d / "dtm.tif", 1), 0, 60)
        write_tif(p, np.nan_to_num(chm), aoi, "float32")
    p = d / "forest_mix.tif"
    if overwrite or not p.exists():
        b = aoi_bounds(aoi)
        _, (h, w) = aoi_transform(aoi)
        with rasterio.open(FOREST_MIX_URL) as src:
            a = src.read(1, window=from_bounds(*b, transform=src.transform), out_shape=(h, w),
                         resampling=Resampling.bilinear, boundless=True, fill_value=src.nodata).astype("float32")
            a[a < 0] = np.nan
        write_tif(p, a, aoi, "float32", nodata=-9999.0)
    if inv["images"] or inv["elevation"]:
        (d / "inventory.json").write_text(json.dumps(inv, indent=1))
    return inv


# --------------------------------------------------------------------------
# Indices and relative vitality
# --------------------------------------------------------------------------
def load_rgb(aoi: str, year: int):
    return read_tif(aoi_dir(aoi) / f"rgb_{year}.tif").astype("float32")


def load_rs(path):
    """SWISSIMAGE RS (16 bit, band order NIR, R, G, B per swisstopo). Returns R, G, B, NIR scaled 0-1."""
    a = read_tif(path).astype("float32")
    nir, r, g, b = a[:4]
    scale = np.nanpercentile(a[:4], 99.5)
    return np.stack([r, g, b, nir]) / scale


def rgb_indices(rgb, nir=None) -> dict:
    """Greenness indices from RGB (0-255 or 0-1). NDVI if NIR is given."""
    r, g, b = [x.astype("float32") for x in rgb[:3]]
    s = r + g + b + 1e-6
    out = dict(
        gcc=g / s,                                  # green chromatic coordinate
        exg=(2 * g - r - b) / s,                    # excess green (chromatic)
        grvi=(g - r) / (g + r + 1e-6),              # green-red vegetation index
        bright=s / 3.0,
    )
    if nir is not None:
        out["ndvi"] = (nir - r) / (nir + r + 1e-6)
    return out


def vitality_index(rgb, nir=None):
    """One greenness value per pixel: NDVI if NIR exists, otherwise mean of GCC and GRVI ranks."""
    ix = rgb_indices(rgb, nir)
    if "ndvi" in ix:
        return ix["ndvi"], ix
    return 0.5 * (ix["gcc"] - 1 / 3) * 6 + 0.5 * ix["grvi"], ix


def robust_z(x, mask, strata=None):
    """(x - median) / (1.4826 * MAD) inside mask, computed per stratum. Makes flights comparable."""
    z = np.full(x.shape, np.nan, "float32")
    strata = np.zeros(x.shape, "int8") if strata is None else strata
    for s in np.unique(strata[mask]):
        m = mask & (strata == s)
        if m.sum() < 500:
            continue
        med = np.nanmedian(x[m])
        mad = 1.4826 * np.nanmedian(np.abs(x[m] - med)) + 1e-6
        z[m] = (x[m] - med) / mad
    return z


def forest_type_strata(forest_mix):
    """0 = deciduous-dominated (>= 50 % deciduous), 1 = conifer-dominated."""
    return np.where(np.nan_to_num(forest_mix, nan=100) >= 50, 0, 1).astype("int8")


def vitality_z(aoi: str, year: int, strata=None, rs_path=None):
    """Relative vitality (robust z of the greenness index within canopy, by forest type) + indices.

    strata: int raster (0 deciduous, 1 conifer). Default: from the 10 m NFI forest mixture.
    """
    d = aoi_dir(aoi)
    chm = read_tif(d / "chm.tif", 1)
    if strata is None:
        strata = forest_type_strata(read_tif(d / "forest_mix.tif", 1))
    if rs_path is not None:
        a = load_rs(rs_path)
        vi, ix = vitality_index(a[:3], a[3])
    else:
        rgb = load_rgb(aoi, year)
        vi, ix = vitality_index(rgb)
    canopy = chm > CANOPY_H
    # dark shadow pixels have unreliable colour: exclude the darkest 10 % of canopy pixels
    dark = ix["bright"] < np.nanpercentile(ix["bright"][canopy], 10)
    valid = canopy & ~dark
    z = robust_z(vi, valid, strata)
    bz = robust_z(ix["bright"], valid, strata)
    return z, bz, valid, ix


QUANTILES = np.linspace(0, 100, 101)
COLOUR_REF = [("fricktal_train", 2018), ("fricktal_train", 2024)]   # training flights define the reference


def canopy_quantiles(aoi: str, year: int, rgb=None):
    """Per-band percentiles 0..100 of the RGB values of canopy pixels (CHM > 3 m), shape (3, 101)."""
    rgb = load_rgb(aoi, year) if rgb is None else rgb
    canopy = read_tif(aoi_dir(aoi) / "chm.tif", 1) > CANOPY_H
    return np.stack([np.nanpercentile(rgb[b][canopy], QUANTILES) for b in range(3)])


def colour_reference(overwrite=False):
    """Reference canopy colour distribution: mean of the per-band percentile curves of the training flights."""
    p = DATA_HR / "colour_reference.json"
    if p.exists() and not overwrite:
        return np.array(json.loads(p.read_text())["quantiles"])
    q = np.mean([canopy_quantiles(a, y) for a, y in COLOUR_REF], 0)
    p.write_text(json.dumps(dict(flights=COLOUR_REF, percentiles=QUANTILES.tolist(), quantiles=q.tolist())))
    return q


def normalise_rgb(aoi: str, year: int, rgb=None):
    """Histogram matching per band: map each flight's canopy colour distribution onto the reference.

    Removes flight-to-flight differences in exposure, colour balance and phenology (date of flight),
    which the per-flight weak labels already ignore but a network reading absolute colour would not.
    Also removes real regional differences in mean greenness; the labels are relative, so that is intended.
    """
    rgb = load_rgb(aoi, year) if rgb is None else rgb
    src, ref = canopy_quantiles(aoi, year, rgb), colour_reference()
    out = np.empty_like(rgb)
    for b in range(3):
        xs, i = np.unique(src[b], return_index=True)          # np.interp needs increasing x
        out[b] = np.interp(rgb[b], xs, ref[b][i])
    return out


def build_inputs(aoi: str, year: int, rs_dir=None, normalise=True) -> Path:
    """Model input raster (uint8): R, G, B, CHM*6 [, NIR]. Values 0-255 as geoai expects.

    normalise: match the flight's canopy RGB distribution to the training reference (see normalise_rgb).
    """
    d = aoi_dir(aoi)
    chm = read_tif(d / "chm.tif", 1)
    chm_b = np.clip(chm * CHM_SCALE, 0, 255)
    if rs_dir is not None:
        a = load_rs(Path(rs_dir) / f"rs_{year}.tif")
        bands = [a[0] * 255, a[1] * 255, a[2] * 255, chm_b, a[3] * 255]
        desc = ["red", "green", "blue", "chm_x6", "nir"]
    else:
        rgb = normalise_rgb(aoi, year) if normalise else load_rgb(aoi, year)
        bands = [rgb[0], rgb[1], rgb[2], chm_b]
        desc = ["red", "green", "blue", "chm_x6"]
    p = d / f"input_{year}.tif"
    write_tif(p, np.clip(np.stack(bands), 0, 255), aoi, "uint8", descriptions=desc)
    return p


# --------------------------------------------------------------------------
# Crown delineation (classical baseline, also the source of the detection boxes)
# --------------------------------------------------------------------------
def forest_mask(forest_mix, buffer_px=10):
    """NFI forest stands (the forest-mixture raster has no data outside stands), grown by 5 m.

    Removes buildings, garden trees and orchards, which otherwise enter as 'crowns'.
    """
    from scipy import ndimage as ndi
    m = np.isfinite(forest_mix)
    m = ndi.binary_opening(m, iterations=4)          # drop isolated 10 m cells
    return ndi.binary_dilation(m, iterations=buffer_px)


def segment_crowns(chm, min_height=MIN_TREE_H, sigma=1.0, min_distance=5, min_area_px=16, forest=None):
    """Marker-controlled watershed on the smoothed CHM. Returns an int32 label raster.

    min_distance=5 px (2.5 m) between tree tops, min_area_px=16 (4 m2). `forest`: boolean mask.
    """
    from scipy import ndimage as ndi
    from skimage.feature import peak_local_max
    from skimage.morphology import remove_small_objects
    from skimage.segmentation import watershed

    chm_s = ndi.gaussian_filter(np.nan_to_num(chm), sigma)
    mask = chm_s > CANOPY_H
    if forest is not None:
        mask &= forest
    peaks = peak_local_max(chm_s, min_distance=min_distance, threshold_abs=min_height,
                           labels=mask.astype(int), exclude_border=False)
    markers = np.zeros(chm.shape, "int32")
    markers[tuple(peaks.T)] = np.arange(1, len(peaks) + 1)
    lab = watershed(-chm_s, markers, mask=mask)
    # crowns cannot extend down to the ground: cut pixels lower than 50 % of the crown top
    tops = ndi.maximum(chm_s, lab, index=np.arange(lab.max() + 1))
    lab[chm_s < 0.5 * tops[lab]] = 0
    lab = remove_small_objects(lab, max_size=min_area_px - 1) if _skimage_new() else \
        remove_small_objects(lab, min_area_px)
    # relabel to 1..n so that crown_id == label value and tables stay compact
    from skimage.segmentation import relabel_sequential
    return relabel_sequential(lab)[0].astype("int32")


def surface_roughness(dsm):
    """|Laplacian| of the lightly smoothed DSM: about 0.02-0.1 on roofs, > 0.3 in tree crowns."""
    from scipy import ndimage as ndi
    return np.abs(ndi.laplace(ndi.gaussian_filter(np.nan_to_num(dsm), 0.7)))


def watershed_crowns(aoi: str, rough_thr: float = 0.2):
    """CHM-watershed crowns without roofs (int32 labels 1..n). Cached as crowns_watershed.tif."""
    from scipy import ndimage as ndi
    from skimage.segmentation import relabel_sequential
    d = aoi_dir(aoi)
    p = d / "crowns_watershed.tif"
    if p.exists():
        return read_tif(p, 1).astype("int32")
    chm = read_tif(d / "chm.tif", 1)
    fm = read_tif(d / "forest_mix.tif", 1)
    lab = segment_crowns(chm, forest=forest_mask(fm))
    idx = np.arange(1, lab.max() + 1)
    rough = ndi.median(surface_roughness(read_tif(d / "dsm.tif", 1)), lab, idx)
    lab = paint_labels(lab, idx, np.where(rough >= rough_thr, idx, 0), dtype="int32")
    lab = relabel_sequential(lab)[0].astype("int32")
    write_tif(p, lab, aoi, "int32", nodata=0)
    return lab


# --------------------------------------------------------------------------
# Crown polygons: tree boxes from the CHM, outlines from box-prompted SAM
# --------------------------------------------------------------------------
SAM_RES = 0.2           # image resolution fed to SAM (m); a beech crown is 30-60 px wide
SAM_CORE_M = 160        # each chunk owns the boxes whose centre lies in its 160 m core ...
SAM_PAD_M = 20          # ... and sees 20 m of context on every side (200 m = 1000 px)


def sam_year(aoi: str) -> int:
    """Leaf-on flight whose 10 cm image defines the crown outlines (the latest one)."""
    return max(AOIS[aoi]["leaf_on"])


def download_rgb10cm(aoi: str, year: int | None = None):
    """Full-resolution SWISSIMAGE 10 cm tiles of one flight (about 80 MB per km²), cached."""
    import requests
    year = year or sam_year(aoi)
    d = aoi_dir(aoi)
    inv = json.loads((d / "inventory.json").read_text())
    paths = []
    for tile, href in inv["images"][str(year)].items():
        out = d / f"rgb10cm_{year}_{tile}.tif"
        if not out.exists():
            r = requests.get(href, stream=True, timeout=120)
            r.raise_for_status()
            tmp = out.with_suffix(".part")
            with open(tmp, "wb") as f:
                for ch in r.iter_content(1 << 20):
                    f.write(ch)
            tmp.rename(out)
        paths.append(out)
    return paths


def tree_boxes(lab):
    """One box per crown (L06 corner format, 0.5 m pixel indices): row0, col0, row1, col1, centre."""
    import pandas as pd
    from scipy import ndimage as ndi
    sl = ndi.find_objects(lab)
    rows = [(i + 1, s[0].start, s[1].start, s[0].stop, s[1].stop) for i, s in enumerate(sl) if s is not None]
    b = pd.DataFrame(rows, columns=["prompt_id", "r0", "c0", "r1", "c1"])
    b["rc"], b["cc"] = (b.r0 + b.r1) / 2, (b.c0 + b.c1) / 2
    return b


def sam_crowns(aoi: str, prompts, year: int | None = None, model_type: str = "vit_b",
               min_score: float = 0.6, min_area_m2: float = 4.0, margin_m: float = 2.0, batch: int = 48,
               verbose: bool = True):
    """Crown polygons from box prompts with Segment Anything (samgeo), on the 10 cm image at SAM_RES.

    prompts: label raster whose objects give the boxes (CHM-watershed crowns).
    Each SAM mask is clipped to its box + margin_m, reduced to the connected part with the most area,
    resampled to the 0.5 m grid and painted from large to small (smaller crowns win overlaps).
    Returns (int32 labels 1..n, DataFrame with prompt_id, sam_score, sam_area_m2).
    """
    import pandas as pd, torch, rasterio
    from rasterio.merge import merge
    from scipy import ndimage as ndi
    from skimage.transform import resize
    from skimage.segmentation import relabel_sequential
    from samgeo import SamGeo

    year = year or sam_year(aoi)
    paths = download_rgb10cm(aoi, year)
    xmin, ymin, xmax, ymax = aoi_bounds(aoi)
    H, W = prompts.shape
    boxes = tree_boxes(prompts)
    sam = SamGeo(model_type=model_type, automatic=False)
    pred = sam.predictor
    f = RES / SAM_RES                                   # 0.5 m px -> SAM px (2.5)
    core_px, pad_px = int(SAM_CORE_M / RES), int(SAM_PAD_M / RES)
    srcs = [rasterio.open(p) for p in paths]
    crowns = []                                         # (prompt_id, score, rows, cols) at 0.5 m
    n_chunks = 0
    try:
        for r0 in range(0, H, core_px):
            for c0 in range(0, W, core_px):
                sel = boxes[(boxes.rc >= r0) & (boxes.rc < r0 + core_px) & (boxes.cc >= c0) & (boxes.cc < c0 + core_px)]
                if sel.empty:
                    continue
                R0, C0 = r0 - pad_px, c0 - pad_px          # chunk origin (0.5 m px), may be negative
                size = core_px + 2 * pad_px
                bx = (xmin + C0 * RES, ymax - (R0 + size) * RES, xmin + (C0 + size) * RES, ymax - R0 * RES)
                img, _ = merge(srcs, bounds=bx, res=SAM_RES, indexes=[1, 2, 3], nodata=0)
                img = np.ascontiguousarray(img.transpose(1, 2, 0)).astype("uint8")
                pred.set_image(img)
                n_chunks += 1
                for k in range(0, len(sel), batch):
                    s = sel.iloc[k:k + batch]
                    xy = np.c_[(s.c0 - C0) * f, (s.r0 - R0) * f, (s.c1 - C0) * f, (s.r1 - R0) * f].astype("float32")
                    tb = pred.transform.apply_boxes_torch(torch.tensor(xy, device=pred.device), img.shape[:2])
                    m, sc, _ = pred.predict_torch(point_coords=None, point_labels=None, boxes=tb, multimask_output=False)
                    m, sc = m[:, 0].cpu().numpy(), sc[:, 0].cpu().numpy()
                    mg = int(round(margin_m / RES))
                    for j, row in enumerate(s.itertuples()):
                        if sc[j] < min_score:
                            continue
                        # window in 0.5 m px around the box (+ margin), clipped to the AOI
                        a0, b0 = max(row.r0 - mg, 0), max(row.c0 - mg, 0)
                        a1, b1 = min(row.r1 + mg, H), min(row.c1 + mg, W)
                        ys, xs = int(round((a0 - R0) * f)), int(round((b0 - C0) * f))
                        ye, xe = int(round((a1 - R0) * f)), int(round((b1 - C0) * f))
                        sub = m[j, ys:ye, xs:xe]
                        if sub.sum() == 0:
                            continue
                        lab_, n_ = ndi.label(sub)
                        if n_ > 1:
                            sub = lab_ == (np.argmax(np.bincount(lab_.ravel())[1:]) + 1)
                        sub = resize(sub.astype("float32"), (a1 - a0, b1 - b0), order=1, anti_aliasing=True) > 0.5
                        if sub.sum() * RES ** 2 < min_area_m2:
                            continue
                        rr, cc = np.nonzero(sub)
                        crowns.append((row.prompt_id, float(sc[j]), rr + a0, cc + b0))
                if verbose and n_chunks % 20 == 0:
                    print(f"  {aoi}: {n_chunks} chunks, {len(crowns)} crowns")
    finally:
        for s_ in srcs:
            s_.close()
    out = np.zeros((H, W), "int32")
    order = sorted(range(len(crowns)), key=lambda i: -len(crowns[i][2]))
    for i in order:
        out[crowns[i][2], crowns[i][3]] = i + 1
    # drop crowns that lost most of their area to smaller neighbours (< 4 m² left)
    n_px = np.bincount(out.ravel(), minlength=len(crowns) + 1)
    out[n_px[out] < int(min_area_m2 / RES ** 2)] = 0
    out, fw, _ = relabel_sequential(out)
    info = pd.DataFrame(dict(old=np.arange(1, len(crowns) + 1),
                             prompt_id=[c[0] for c in crowns], sam_score=[c[1] for c in crowns]))
    info["crown_id"] = np.asarray(fw[info.old.values])
    info = info[info.crown_id > 0].drop(columns="old")
    if verbose:
        print(f"  {aoi}: {len(boxes)} boxes -> {len(info)} SAM crowns ({n_chunks} chunks)")
    return out.astype("int32"), info


def delineate_crowns(aoi: str, method: str = "sam", overwrite: bool = False):
    """Crown labels + attribute table for one AOI, cached as crowns.tif / crowns.parquet.

    Steps: NFI forest mask -> watershed on CHM -> drop smooth objects (roofs) = one box per tree
    -> (method "sam") box-prompted SAM outlines on the 10 cm image -> attributes
    (height, area, terrain, NFI deciduous share) -> conifer/deciduous from the leaf-off flight.
    """
    import pandas as pd
    d = aoi_dir(aoi)
    if (d / "crowns.tif").exists() and (d / "crowns.parquet").exists() and not overwrite:
        return read_tif(d / "crowns.tif", 1).astype("int32"), pd.read_parquet(d / "crowns.parquet")
    chm = read_tif(d / "chm.tif", 1)
    fm = read_tif(d / "forest_mix.tif", 1)
    lab = watershed_crowns(aoi)
    info = None
    if method == "sam":
        lab, info = sam_crowns(aoi, lab)
    t = crown_table(lab, chm, fm, read_tif(d / "dtm.tif", 1))
    if info is not None:
        t = t.merge(info, on="crown_id", how="left")
    ct, thr = crown_type_leafoff(lab, aoi)
    t = t.merge(ct, on="crown_id")
    t.attrs["leafoff_grvi_threshold"] = thr
    t["aoi"] = aoi
    write_tif(d / "crowns.tif", lab, aoi, "int32", nodata=0)
    t.to_parquet(d / "crowns.parquet")
    return lab, t


def crown_strata(lab, table, forest_mix):
    """Pixel strata for vitality_z: crown type inside crowns, NFI mixture elsewhere."""
    s = paint_labels(lab, table.crown_id, table.conifer, fill=0, dtype="int8")
    return np.where(lab > 0, s, forest_type_strata(forest_mix)).astype("int8")


def _skimage_new():
    import skimage
    major, minor = (int(x) for x in skimage.__version__.split(".")[:2])
    return (major, minor) >= (0, 26)


def crowns_to_gdf(labels, aoi: str):
    """Vectorise crown labels to polygons (LV95)."""
    import geopandas as gpd
    from rasterio.features import shapes
    from shapely.geometry import shape
    transform, _ = aoi_transform(aoi)
    geoms, ids = [], []
    for geom, v in shapes(labels, mask=labels > 0, transform=transform, connectivity=4):
        geoms.append(shape(geom))
        ids.append(int(v))
    g = gpd.GeoDataFrame(dict(crown_id=ids), geometry=geoms, crs=CRS)
    return g.dissolve("crown_id").reset_index()


def crown_table(labels, chm, forest_mix, dtm=None):
    """Static crown attributes: area, height, deciduous share, terrain."""
    import pandas as pd
    from scipy import ndimage as ndi
    idx = np.arange(1, labels.max() + 1)
    area = ndi.sum(np.ones_like(chm), labels, idx) * RES ** 2
    keep = area > 0
    t = pd.DataFrame(dict(crown_id=idx, area_m2=area))
    t["height_m"] = ndi.maximum(np.nan_to_num(chm), labels, idx)
    t["deciduous_pct"] = ndi.mean(np.nan_to_num(forest_mix, nan=50), labels, idx)
    rows, cols = np.indices(labels.shape)
    t["row"] = ndi.mean(rows, labels, idx)
    t["col"] = ndi.mean(cols, labels, idx)
    if dtm is not None:
        dz_dy, dz_dx = np.gradient(ndi.gaussian_filter(np.nan_to_num(dtm), 4), RES)
        slope = np.degrees(np.arctan(np.hypot(dz_dx, dz_dy)))
        aspect = np.arctan2(-dz_dx, dz_dy)          # 0 = north-facing
        south = -np.cos(aspect)                      # +1 south-facing (warm, dry), -1 north
        t["elev_m"] = ndi.mean(np.nan_to_num(dtm), labels, idx)
        t["slope_deg"] = ndi.mean(slope, labels, idx)
        t["southness"] = ndi.mean(south * np.sin(np.radians(slope)), labels, idx) * 10
    return t[keep].reset_index(drop=True)


def crown_type_leafoff(labels, aoi: str):
    """Conifer / deciduous per crown from the leaf-off flight.

    In a leaf-off (early spring) flight deciduous crowns are bare and grey-brown, conifers stay
    green. The crown median GRVI is bimodal; Otsu's threshold separates the two modes.
    Returns (DataFrame crown_id, grvi_leafoff, conifer, threshold).
    """
    import pandas as pd
    from scipy import ndimage as ndi
    from skimage.filters import threshold_otsu
    ix = rgb_indices(load_rgb(aoi, AOIS[aoi]["leaf_off"]))
    idx = np.arange(1, labels.max() + 1)
    g = ndi.median(ix["grvi"], labels, idx)
    thr = float(threshold_otsu(g[np.isfinite(g)]))
    return pd.DataFrame(dict(crown_id=idx, grvi_leafoff=g, conifer=(g > thr).astype("int8"))), thr


def crown_vitality(labels, z, bz, valid):
    """Per-crown vitality statistics for one flight year.

    vit_z      : median relative vitality of valid crown pixels
    nongreen   : share of valid crown pixels with z < -2 (grey, brown or leafless)
    grey_bright: share with z < -2 and brightness z > 0 (bleached dead wood rather than shadow)
    """
    import pandas as pd
    from scipy import ndimage as ndi
    idx = np.arange(1, labels.max() + 1)
    lv = np.where(valid, labels, 0)
    n = ndi.sum(np.ones(labels.shape), lv, idx)
    zz = np.where(valid, z, 0)
    med = ndi.labeled_comprehension(z, lv, idx, np.median, float, np.nan)
    ng = ndi.sum((zz < -2).astype(float), lv, idx) / np.maximum(n, 1)
    gb = ndi.sum(((zz < -2) & (np.where(valid, bz, 0) > 0)).astype(float), lv, idx) / np.maximum(n, 1)
    return pd.DataFrame(dict(crown_id=idx, n_valid=n, vit_z=med, nongreen=ng, grey_bright=gb))


def weak_health_label(cur, prev=None, dz_stress=-1.0, z_stress=-1.0, ng_stress=0.15, ng_dead=0.5,
                      gb_dead=0.25):
    """Rule-based weak label per crown (1 healthy, 2 stressed, 3 dead).

    dead     : >= 50 % of the crown non-green, or >= 25 % bleached grey (leafless crown)
    stressed : median vitality z <= -1, or >= 15 % non-green, or a drop of >= 1 z since the
               previous flight (only when a previous flight exists)
    healthy  : everything else
    Crowns with < 8 valid pixels (mostly shadow) get label 0 = unknown.
    """
    lab = np.ones(len(cur), "int8")
    stressed = (cur.vit_z <= z_stress) | (cur.nongreen >= ng_stress)
    if prev is not None:
        stressed |= (cur.vit_z.values - prev.vit_z.values) <= dz_stress
    lab[stressed.values] = 2
    lab[((cur.nongreen >= ng_dead) | (cur.grey_bright >= gb_dead)).values] = 3
    lab[(cur.n_valid < 8).values] = 0
    return lab


def paint_labels(labels, crown_ids, values, fill=0, dtype="uint8"):
    """Raster where every crown pixel gets the value of its crown."""
    lut = np.full(labels.max() + 1, fill, dtype=float)
    lut[np.asarray(crown_ids)] = values
    out = lut[labels]
    out[labels == 0] = fill
    return out.astype(dtype)


# --------------------------------------------------------------------------
# Tiles for geoai (COCO for detection, directory pairs for segmentation)
# --------------------------------------------------------------------------
def tile_windows(shape, size=256, stride=256):
    h, w = shape
    for r in range(0, h - size + 1, stride):
        for c in range(0, w - size + 1, stride):
            yield r, c


def export_detection_tiles(aoi, year, labels, crown_cls, out_dir, size=256, prefix=None,
                           min_box_px=6, coco=None):
    """Write 4-band uint8 tiles + COCO boxes (one category per health class).

    Crowns cut by the tile border keep their clipped box if >= 50 % of the crown is inside.
    """
    import rasterio
    from rasterio.windows import Window
    from scipy import ndimage as ndi
    out_dir = Path(out_dir)
    (out_dir / "images").mkdir(parents=True, exist_ok=True)
    coco = coco or dict(images=[], annotations=[],
                        categories=[dict(id=k, name=v) for k, v in HEALTH_CLASSES.items() if k > 0])
    full_area = np.bincount(labels.ravel())
    prefix = prefix or f"{aoi}_{year}"
    src_path = aoi_dir(aoi) / f"input_{year}.tif"
    with rasterio.open(src_path) as src:
        for r, c in tile_windows(labels.shape, size, size):
            win = Window(c, r, size, size)
            lab = labels[r:r + size, c:c + size]
            if (lab > 0).mean() < 0.2:
                continue
            img_id = len(coco["images"]) + 1
            fn = f"{prefix}_{r:05d}_{c:05d}.tif"
            prof = src.profile.copy()
            prof.update(width=size, height=size, transform=src.window_transform(win))
            with rasterio.open(out_dir / "images" / fn, "w", **prof) as dst:
                dst.write(src.read(window=win))
            coco["images"].append(dict(id=img_id, file_name=fn, width=size, height=size))
            ids = np.unique(lab[lab > 0])
            sl = ndi.find_objects(lab)
            inside = np.bincount(lab.ravel(), minlength=labels.max() + 1)
            for cid in ids:
                cls = int(crown_cls.get(int(cid), 0))
                if cls == 0 or inside[cid] < 0.5 * full_area[cid]:
                    continue
                ys, xs = sl[cid - 1]
                x0, y0, x1, y1 = xs.start, ys.start, xs.stop, ys.stop
                if min(x1 - x0, y1 - y0) < min_box_px:
                    continue
                coco["annotations"].append(dict(
                    id=len(coco["annotations"]) + 1, image_id=img_id, category_id=cls,
                    bbox=[int(x0), int(y0), int(x1 - x0), int(y1 - y0)], area=int(inside[cid]), iscrowd=0,
                    segmentation=[[x0, y0, x1, y0, x1, y1, x0, y1]], crown_id=int(cid)))
    return coco


def export_segmentation_tiles(aoi, year, label_raster, out_dir, size=256, stride=256, min_canopy=0.2):
    """Write paired image / label GeoTIFF tiles (same file name) for geoai.train_segmentation_model."""
    import rasterio
    from rasterio.windows import Window
    out_dir = Path(out_dir)
    (out_dir / "images").mkdir(parents=True, exist_ok=True)
    (out_dir / "labels").mkdir(parents=True, exist_ok=True)
    n = 0
    with rasterio.open(aoi_dir(aoi) / f"input_{year}.tif") as src:
        for r, c in tile_windows(label_raster.shape, size, stride):
            lab = label_raster[r:r + size, c:c + size]
            if (lab > 0).mean() < min_canopy:
                continue
            win = Window(c, r, size, size)
            fn = f"{aoi}_{year}_{r:05d}_{c:05d}.tif"
            prof = src.profile.copy()
            prof.update(width=size, height=size, transform=src.window_transform(win))
            with rasterio.open(out_dir / "images" / fn, "w", **prof) as dst:
                dst.write(src.read(window=win))
            prof.update(count=1, dtype="uint8")
            with rasterio.open(out_dir / "labels" / fn, "w", **prof) as dst:
                dst.write(lab[None].astype("uint8"))
            n += 1
    return n


# --------------------------------------------------------------------------
# Detection inference with a raised detection limit (dense closed canopy)
# --------------------------------------------------------------------------
def load_detector(model_path, num_classes=4, num_channels=4, model_name="fasterrcnn_resnet50_fpn_v2",
                  max_det=400, device=None):
    import torch
    import geoai
    model = geoai.get_detection_model(model_name, num_classes=num_classes, num_channels=num_channels,
                                      pretrained=False)
    sd = torch.load(model_path, map_location="cpu", weights_only=False)
    sd = sd.get("model_state_dict", sd) if isinstance(sd, dict) else sd
    model.load_state_dict(sd)
    model.roi_heads.detections_per_img = max_det
    model.rpn._post_nms_top_n["testing"] = 2000
    model.rpn._pre_nms_top_n["testing"] = 4000
    device = device or ("mps" if torch.backends.mps.is_available() else "cpu")
    return model.to(device).eval(), device


def detect_raster(model, device, input_path, size=256, overlap=64, score_thr=0.05, nms_iou=0.4):
    """Sliding-window detection over a GeoTIFF. Returns boxes (pixel coords), scores, labels,
    and per-box class scores are approximated by the label score."""
    import rasterio
    import torch
    from rasterio.windows import Window
    from torchvision.ops import batched_nms
    boxes, scores, labels = [], [], []
    with rasterio.open(input_path) as src:
        h, w = src.height, src.width
        step = size - overlap
        for r in list(range(0, h - size + 1, step)) + ([h - size] if (h - size) % step else []):
            for c in list(range(0, w - size + 1, step)) + ([w - size] if (w - size) % step else []):
                img = src.read(window=Window(c, r, size, size)).astype("float32") / 255.0
                with torch.no_grad():
                    o = model([torch.from_numpy(img).to(device)])[0]
                b = o["boxes"].cpu().numpy()
                keep = o["scores"].cpu().numpy() >= score_thr
                # drop boxes touching an inner window edge (they are seen whole in a neighbour)
                m = 4
                edge = ((b[:, 0] < m) & (c > 0)) | ((b[:, 1] < m) & (r > 0)) | \
                       ((b[:, 2] > size - m) & (c + size < w)) | ((b[:, 3] > size - m) & (r + size < h))
                keep &= ~edge
                b = b[keep] + np.array([c, r, c, r])
                boxes.append(b)
                scores.append(o["scores"].cpu().numpy()[keep])
                labels.append(o["labels"].cpu().numpy()[keep])
    b = (torch.tensor(np.concatenate(boxes), dtype=torch.float32),
         torch.tensor(np.concatenate(scores), dtype=torch.float32))
    lab = torch.tensor(np.concatenate(labels), dtype=torch.int64)
    # class-agnostic NMS: a crown has one health state
    keep = batched_nms(b[0], b[1], torch.zeros_like(lab), nms_iou).numpy()
    return b[0].numpy()[keep], b[1].numpy()[keep], lab.numpy()[keep]


def box_iou(a, b):
    """IoU matrix between two sets of boxes [x0, y0, x1, y1]."""
    x0 = np.maximum(a[:, None, 0], b[None, :, 0]); y0 = np.maximum(a[:, None, 1], b[None, :, 1])
    x1 = np.minimum(a[:, None, 2], b[None, :, 2]); y1 = np.minimum(a[:, None, 3], b[None, :, 3])
    inter = np.clip(x1 - x0, 0, None) * np.clip(y1 - y0, 0, None)
    aa = (a[:, 2] - a[:, 0]) * (a[:, 3] - a[:, 1]); ab = (b[:, 2] - b[:, 0]) * (b[:, 3] - b[:, 1])
    return inter / (aa[:, None] + ab[None, :] - inter + 1e-9)


def average_precision(pred_boxes, pred_scores, gt_boxes, iou_thr=0.5):
    """VOC-style AP (all-point interpolation) for one class. Also returns P/R at each rank."""
    order = np.argsort(-pred_scores)
    pb = pred_boxes[order]
    matched = np.zeros(len(gt_boxes), bool)
    tp = np.zeros(len(pb))
    if len(gt_boxes) and len(pb):
        iou = box_iou(pb, gt_boxes)
        for i in range(len(pb)):
            j = np.argmax(np.where(matched, -1, iou[i]))
            if iou[i, j] >= iou_thr and not matched[j]:
                matched[j] = True
                tp[i] = 1
    ctp = np.cumsum(tp)
    rec = ctp / max(len(gt_boxes), 1)
    prec = ctp / np.arange(1, len(pb) + 1)
    mrec = np.concatenate([[0], rec, [1]]); mpre = np.concatenate([[1], prec, [0]])
    for i in range(len(mpre) - 2, -1, -1):
        mpre[i] = max(mpre[i], mpre[i + 1])
    ap = np.sum((mrec[1:] - mrec[:-1]) * mpre[1:])
    return float(ap), prec, rec, pred_scores[order]


def save_json(obj, path):
    Path(path).write_text(json.dumps(obj, indent=1, default=float))
