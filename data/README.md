# Data

Nothing in this folder has to be downloaded by hand. The notebooks fetch all inputs from open sources.

## High-resolution workflow (notebooks 01–06, current)

| Path | Content | In git |
|---|---|---|
| `hr.nosync/<aoi>/rgb_<year>.tif` | SWISSIMAGE 10 cm, resampled to 0.5 m (LV95), all flight years | no |
| `hr.nosync/<aoi>/dsm.tif, dtm.tif, chm.tif` | swissSURFACE3D, swissALTI3D and canopy height (0.5 m) | no |
| `hr.nosync/<aoi>/forest_mix.tif` | NFI forest mixture (share of deciduous trees), 10 m resampled to 0.5 m | no |
| `hr.nosync/<aoi>/rgb10cm_<year>_<tile>.tif` | SWISSIMAGE 10 cm tiles of the latest leaf-on flight (about 80 MB per km²), input for SAM | no |
| `hr.nosync/<aoi>/crowns_watershed.tif` | CHM-watershed crowns = one tree box per crown (prompts for SAM) | no |
| `hr.nosync/<aoi>/crowns.tif, crowns.parquet` | crown outlines from box-prompted SAM and crown attributes (notebook 01) | no |
| `hr.nosync/<aoi>/labels.parquet, vitz_<year>.tif` | relative vitality and weak health labels per leaf-on flight (notebook 01) | no |
| `hr.nosync/<aoi>/input_<year>.tif` | model input R, G, B, CHM × 6 (uint8); RGB histogram-matched on canopy pixels to the training flights | no |
| `hr.nosync/colour_reference.json` | reference canopy colour distribution (mean percentiles of the training flights 2018, 2024) | no |
| `hr.nosync/<aoi>/seg_*.tif, pred_vit_*.tif, detections_*.gpkg` | model outputs (notebooks 02–04) | no |
| `hr.nosync/<aoi>/crowns_final.gpkg, management_units.gpkg` | final crown table with forecasts and management units (notebook 05) | no |
| `hr.nosync/detection, segmentation, regression` | training tiles (notebooks 02–04) | no |
| `hr.nosync/models` | trained detector, U-Net and regressor (best checkpoints only) | no |

Study areas (swisstopo 1 km tiles, LV95): `fricktal_train` 2638-1260, 2639-1260 (AG); `fricktal_val` 2639-1261 (AG); `ajoie_test` 2580-1250, 2581-1250 (JU). Defined in `scripts/forest_health.py`. Size on disk after all notebooks: about 2 GB. The SAM ViT-B weights (375 MB) are downloaded to the torch cache on first use.

**SWISSIMAGE RS (RGB + NIR).** Not free; swisstopo delivers it on order (geodata@swisstopo.ch). If ordered, save one 4-band mosaic per area and year as `hr.nosync/rs/<aoi>/rs_<year>.tif` and use `fh.build_inputs(aoi, year, rs_dir=...)` and `fh.vitality_z(aoi, year, rs_path=...)`: the input gets a NIR band and NDVI replaces the RGB greenness index.

Sources: SWISSIMAGE 10 cm, swissSURFACE3D Raster, swissALTI3D © swisstopo (free geodata, STAC `https://data.geo.admin.ch/api/stac/v0.9`); NFI forest mixture © BAFU/WSL. Background maps in the HTML map: swisstopo WMTS.

## Sentinel-2 workflow (archived notebooks, `notebooks/archive_sentinel2/`)

| Path | Content | In git |
|---|---|---|
| `data_inventory.md`, `data_inventory.csv` | data acquisition plan: sources, access routes, licences, limitations | yes |
| `data_test_results.csv`, `scene_coverage_by_year.csv` | output of the small loading test in notebook 01 | yes |
| `processed/` | five small Ajoie GeoTIFFs (NDVI, NDMI 2017 and 2019, ΔNDVI) used by notebook 03 | yes |
| `derived.nosync/` | composites (`<aoi>_<year>_<window>.nc`), ancillary layers, canopy units, feature tables, TESSERA tiles, training tiles, models | no, rebuilt by notebooks 02, 05, 06, 07, 08 (about 6 GB) |
| `labels/` | optional field labels, `<aoi>_labels.gpkg` with column `damage_class` (0 healthy, 1 unhealthy, 2 dead) | no (none available) |

Rebuild everything: `python scripts/build_composites.py`, then run the archived notebooks 05 to 08. Notebook 04 of the new workflow reads the peak-season composites of `ajoie_ju` and `fricktal_ag` from `derived.nosync/` for its Sentinel-2 check.

Sources and attribution:

- Sentinel-2 L2A, ESA WorldCover 2021, Copernicus DEM GLO-30: Microsoft Planetary Computer STAC (`https://planetarycomputer.microsoft.com/api/stac/v1`). Contains modified Copernicus Sentinel data.
- TESSERA embeddings: downloaded with `geoai.tessera_download` (package `geotessera`).
- The HETRES beech health labels and the 2022 RGB+NIR flight belong to the Canton of Jura and are not included.

`derived.nosync` carries the `.nosync` suffix so that iCloud Drive does not sync it.
