# Crown health and 10-year outlook for drought-stressed Jura forests from free swisstopo aerial data

**Course:** SDS320 Spatial Data Analytics (GeoAI), University of Zurich, autumn 2026
**Author:** David Leu
**Status (30 Nov 2026):** high-resolution workflow implemented and run end to end (notebooks 01–06), with crown outlines from box-prompted SAM. The earlier Sentinel-2 workflow is archived in `notebooks/archive_sentinel2/`.

## Short summary

Beech-rich forests in the Jura were damaged by the drought summers of 2018–2023. This project maps the health of single tree crowns from free swisstopo data: SWISSIMAGE aerial photos, canopy height from swissSURFACE3D − swissALTI3D, and the forest mixture map from the Swiss National Forest Inventory (NFI). It trains three deep-learning models in the Fricktal (AG): a crown detector, a U-Net health segmentation and a pixel-regression vitality forecast. It tests them on a separate tile and in the Ajoie (JU), then projects crown health over 5 and 10 years. The result is an interactive map with a health class, a confidence value, a risk and a management priority for every crown.

[![Animated preview of the interactive map: health classes, a clicked crown, risk of death by 2036 and management priority](results/figures/hr/06_map_preview.gif)](results/maps/forest_health_map.html)

*Preview of the interactive map for the Ajoie test area: crown health in 2020, the details of one example crown, the probability that a crown is dead by 2036, and the management priority. All classes are model results based on aerial colour, not field data. GitHub cannot run the map itself: download [forest_health_map.html](results/maps/forest_health_map.html) (about 18 MB) and open it in a browser. Background: SWISSIMAGE © swisstopo.*

## Project story in five sentences

1. **Question.** This project investigates which tree crowns in beech-rich Jura forests are healthy, stressed or dead after the 2018–2023 droughts, how confident a model trained in one region is in another, and which stands are likely to deteriorate within 10 years.
2. **Data.** It uses free swisstopo SWISSIMAGE flights (2018, 2020, 2021, 2023, 2024) at 0.5 m, a canopy height model from swissSURFACE3D and swissALTI3D, and the NFI forest mixture map, for 5 km² in the Fricktal (AG) and the Ajoie (JU).
3. **Method.** The workflow finds about 45 000 trees as boxes in the canopy height model and outlines each crown on the 10 cm photo with box-prompted Segment Anything (SAM), labels them with a transparent relative-greenness rule, trains a Faster R-CNN detector and a U-Net on colour-normalised RGB + height, calibrates the U-Net confidence, and projects health with a crown-level transition model.
4. **Result.** The U-Net transfers to the Ajoie with a crown-level macro-F1 of 0.67 (baseline 0.33) and finds 68 % of the stressed crowns once each flight's colours are normalised; without this step it labelled almost every Ajoie crown healthy (macro-F1 0.37). Under 2018–2024 rates the projected share of dead Ajoie crowns triples from 1.0 % (2020) to 3.1 % (2036), and reaches 4.1 % in a hotter-drier variant.
5. **Limitation.** The main limitation is that no field labels are public, so all scores measure agreement with a rule based on aerial colour. RGB without near-infrared sees discolouration and crown loss, not early physiological stress.

## Research question

> Can a deep-learning model trained on free swisstopo aerial data in the Fricktal map the health of single crowns in the Ajoie with a trustworthy confidence value, and where is the forest likely to deteriorate in the next 5 to 10 years?

Sub-questions:

1. How many crowns are stressed or dead after the drought years, by crown type (conifer / deciduous)?
2. Do a crown detector and a U-Net segmentation transfer to a different region and flight, and how reliable is their confidence?
3. Can the vitality of a crown in six years be predicted from today's image better than by persistence?
4. Which crowns and 0.25 ha units should be prioritised, and how sensitive is the projection to a drier or moister future?

## Data sources

| Dataset | Role | Resolution / years | Access | Licence |
|---|---|---|---|---|
| SWISSIMAGE 10 cm | RGB imagery, resampled to 0.5 m | flights 2018, 2021, 2024 (AG); 2020, 2023 (JU) | swisstopo STAC, no login | free geodata, © swisstopo |
| swissSURFACE3D Raster | surface model (DSM) | 0.5 m | swisstopo STAC | free geodata, © swisstopo |
| swissALTI3D | terrain model (DTM) | 0.5 m | swisstopo STAC | free geodata, © swisstopo |
| NFI forest mixture | share of deciduous trees, stratification | 10 m | data.geo.admin.ch | © BAFU/WSL |
| Sentinel-2 L2A peak-season composites | independent check of the vitality forecast | 10 m, 2018–2026 | Planetary Computer STAC (archived workflow) | Copernicus, free and open |

Study areas (swisstopo 1 km tiles, LV95): training `fricktal_train` (Wegenstetten / Gipf-Oberfrick, 2 km²), validation `fricktal_val` (Schupfart, 1 km², spatial hold-out), test `ajoie_test` (Miécourt / Fregiécourt, 2 km²). Two of the five flights are leaf-off (Fricktal 2021, Ajoie 2023) and are used only to tell conifers from deciduous crowns; a colour check confirms that the other three are summer flights without autumn colouring. Details: [data/README.md](data/README.md).

## Methods

1. **Trees and crowns (notebook 01).** Canopy height = DSM − DTM. Each tree top (local height maximum ≥ 5 m) gets a bounding box from a marker-controlled watershed on the smoothed height model; roofs are removed by surface roughness. The box is then a prompt for Segment Anything (ViT-B via `samgeo`) on the 10 cm leaf-on photo at 20 cm, which outlines the crown as it appears in the image. This step was added because the photo and the height model are offset by 2–3 m (tall crowns lean in a standard orthophoto), so the watershed outlines ran across shadow gaps: the share of crown pixels in shadow drops from 13–14 % to 8–12 %. 99 % of the boxes give a crown. Pretrained DeepForest and SAM without prompts were tested and failed in this closed canopy. Conifer vs deciduous comes from greenness in the leaf-off flight (Otsu threshold); it agrees with the NFI majority type for 65–79 % of crowns.
2. **Weak health labels (notebook 01).** For every leaf-on flight a greenness index (GCC and GRVI) is turned into a robust z-score within the canopy, separately for conifer and deciduous crowns. A crown is *stressed* if it is clearly less green than its peers or lost greenness between flights, and *dead* if a large part of it is grey or bare. The rule is transparent but weak: 5–11 % of crowns are stressed and 0.2–1.2 % dead.
3. **Colour normalisation (notebook 01).** Each flight's R, G and B are histogram-matched on canopy pixels to the mean distribution of the two training flights. Median canopy GRVI before matching ranged from 0.094 to 0.144 (Ajoie 2020 the greenest); after matching all flights sit at 0.104. Model input: R, G, B and canopy height × 6, uint8.
4. **Object detection (notebook 02).** Faster R-CNN (MobileNet-V3 FPN, 4 bands) via `geoai.train_multiclass_detector`: one box and health class per crown.
5. **Semantic segmentation (notebook 03).** U-Net with a ResNet-18 encoder via `geoai.train_segmentation_model`, class weights ∝ 1/√frequency. Pixel probabilities are averaged per crown. Temperature scaling (T = 0.62, the raw probabilities were slightly under-confident), fitted on the validation tile only, calibrates the crown confidence.
6. **Pixel regression (notebook 04).** U-Net via `geoai.train_pixel_regressor` that predicts the 2024 vitality z-score from the 2018 image; compared with persistence and a linear model, and checked against Sentinel-2 ΔNDVI.
7. **Forecast and management (notebook 05).** Observed crown transitions 2018 → 2024 give a Markov chain and a multinomial logistic model with covariates (state, vitality, stressed neighbours, height, crown type, warm slope). Projections to 2031 and 2036 under three scenarios (2018–2024 rates, +50 % and −50 % deterioration rates). 0.25 ha units get a priority A (now) to D (monitor).
8. **Interactive map (notebook 06).** Leaflet map with swisstopo backgrounds of each flight; views for health class, confidence, vitality, risk, stress and priority.

Splits are spatial throughout: no tile of the validation or test area is used for training or model selection. How each course lesson was transferred: [docs/lesson_transfers.md](docs/lesson_transfers.md).

## Repository structure

```text
sds320-project/
├── README.md
├── environment.yml
├── data/
│   ├── README.md                     # what is stored where, how to rebuild
│   └── hr.nosync/                    # imagery, crowns, labels, tiles, models (not in git, about 1.5 GB)
├── notebooks/                        # run in this order
│   ├── 01_data_preparation.ipynb     # download, crowns, weak labels, colour-normalised inputs
│   ├── 02_object_detection.ipynb     # Faster R-CNN crown detector
│   ├── 03_semantic_segmentation.ipynb# U-Net health classes, confidence, calibration
│   ├── 04_pixel_regression.ipynb     # 6-year vitality forecast, Sentinel-2 check
│   ├── 05_forecast_management.ipynb  # transition model, scenarios, management units
│   ├── 06_interactive_map.ipynb      # HTML map
│   └── archive_sentinel2/            # earlier Sentinel-2 workflow (notebooks 01–08)
├── scripts/
│   ├── forest_health.py              # shared functions of the high-resolution workflow
│   ├── map_template.html             # Leaflet template filled by notebook 06
│   ├── sds_utils.py, build_composites.py   # Sentinel-2 workflow
├── results/
│   ├── figures/hr/, tables/hr/       # figures and metrics of notebooks 01–06
│   ├── maps/forest_health_map.html   # interactive map (about 18 MB, opens offline except backgrounds)
│   └── figures/, tables/             # Sentinel-2 workflow
└── docs/
```

## How to run

```bash
conda env create -f environment.yml
conda activate sds320
jupyter lab        # then run notebooks 01 to 06 in order
```

| Notebook | What it does | Time on an Apple M-series laptop (first run) |
|---|---|---|
| 01 | download (about 1.4 GB), crowns (SAM: 45 min), labels, inputs | depends on connection; 1 min once cached |
| 02 | detector training and evaluation | 30 min |
| 03 | U-Net training, inference, calibration | 5 min |
| 04 | vitality regression, Sentinel-2 check | 3 min |
| 05 | transition model, projections, management units | 1 min |
| 06 | interactive map | 1 min |

Notes:

- No account or key is needed. Every notebook skips steps whose outputs exist; delete a model folder in `data/hr.nosync/models/` to retrain.
- On macOS the notebooks set `KMP_DUPLICATE_LIB_OK=TRUE` and `OMP_NUM_THREADS=1`; otherwise the conda and pip OpenMP builds crash the kernel. Training uses the Apple GPU (MPS) if available.
- Training needs several GB of free disk for swap. On a full disk macOS can stall during training.
- The Sentinel-2 check in notebook 04 needs the peak-season composites of the archived workflow (`python scripts/build_composites.py`); without them that cell is skipped.

## Results

All scores measure agreement with the weak, rule-based labels, not accuracy against field data. Baselines are shown so that "free" skill is visible.

![Key figure](results/figures/hr/06_key_figure_ajoie.png)

*Figure 1. Ajoie test area (2 × 1 km, Miécourt / Fregiécourt). (a) Crown health in 2020 from the U-Net trained in the Fricktal; opacity shows the calibrated confidence. (b) Probability that a crown is dead by 2036 if the 2018–2024 transition rates continue. (c) Management priority per 0.25 ha unit. Background: SWISSIMAGE © swisstopo.*

**Crown health, test on the Ajoie 2020 (notebooks 02, 03).**

| Model | Macro-F1 (healthy / stressed / dead) | Recall stressed | Recall dead |
|---|---|---|---|
| Baseline: all crowns healthy | 0.33 | 0 | 0 |
| Faster R-CNN detector (matched crowns) | 0.46 | – | – |
| U-Net, crown level, **without** colour normalisation (watershed crowns, first run) | 0.37 | 0.02 | 0.06 |
| U-Net, crown level, with colour normalisation, watershed crowns | 0.66 | 0.35 | 0.54 |
| U-Net, crown level, with colour normalisation, **SAM crowns** | **0.67** | **0.68** | 0.44 |

- On the Schupfart validation tile the U-Net reaches a crown-level macro-F1 of 0.72 (2018) and 0.71 (2024); in the Ajoie it is 0.67. After normalisation, the model transfers between regions almost as well as between neighbouring tiles.
- **Effect of the SAM crowns.** With crown outlines that match the photo, the labels and the U-Net read the colour of the same crown: stressed recall in the Ajoie doubles (0.35 → 0.68) and quadratic kappa rises from 0.55 to 0.64. The scores of the two runs are not strictly comparable, because the reference labels changed with the crowns.
- The detector finds 77 % of the crowns (recall at score 0.3, crown AP@0.5 0.48, AP@0.3 0.77). Its boxes fit the irregular SAM outlines less tightly than the old watershed boxes (AP@0.5 0.62). It is weak on the rare classes (AP50 stressed 0.09, dead 0.01), so the map uses the U-Net classes on the SAM crowns.
- **Confidence.** After temperature scaling the expected calibration error (ECE) is 0.003 on the validation tile and 0.008 in the Ajoie: on average, the stated confidence differs from the observed agreement with the label by less than 1 percentage point. This average is dominated by the healthy crowns (mean confidence 96 %, agreement 98 %). For the rare classes the model is over-confident: crowns mapped as stressed have a mean confidence of 71 %, but only 43 % match the label; for dead crowns it is 71 % and 61 %. The confidence is therefore reliable only for healthy crowns, and crowns flagged as stressed or dead need a field check. Without normalisation the Ajoie confidence was 0.99 on average while most stressed crowns were missed.

**Six-year vitality forecast, Schupfart 2018 → 2024 (notebook 04).**

| Model | R² (crown) | AUC for decline of healthy crowns |
|---|---|---|
| Persistence (vitality 2018) | 0.11 | 0.62 |
| Linear model on vitality 2018 | 0.31 | – |
| U-Net from the 2018 image | 0.11 | 0.56 |

The U-Net does not beat the linear baseline: future vitality is only weakly predictable from one image. Sentinel-2 confirms the direction of the observed aerial change (Spearman ρ 0.27–0.39 in 10 m cells), but only weakly confirms the Ajoie forecast (ρ 0.18).

**Transition model and projection (notebook 05).** The logistic model with covariates ranks which healthy crowns deteriorate (AUC 0.73; the state-only Markov chain has no ranking skill, and both have the same log loss, 0.27). Tall crowns (≥ 25 m) and deciduous crowns carry more risk. Projected state of the Ajoie crowns in 2036:

| Scenario | Healthy | Stressed | Dead |
|---|---|---|---|
| 2020 (current, U-Net) | 89.2 % | 9.8 % | 1.0 % |
| 2018–2024 rates continue | 88.9 % | 8.0 % | 3.1 % |
| Hotter-drier (+50 % deterioration) | 81.6 % | 14.3 % | 4.1 % |
| Moister (−50 %) | 94.9 % | 3.1 % | 2.0 % |

In the Ajoie, 15 units (3.75 ha, 338 crowns) get priority A (act now) and 47 more get priority B or C within 10 years. The rest is monitored.

**Interactive map:** [results/maps/forest_health_map.html](results/maps/forest_health_map.html). Click a crown for its class, probabilities, confidence, projected risk and recommendation.

**Earlier Sentinel-2 stage (archived).** At 10 m, 2 % of the Ajoie forest showed a persistent NDVI drop after 2018, and a Random Forest did not beat a threshold rule (macro-F1 0.46 vs 0.53). Single crowns were invisible at that resolution. This motivated the switch to 0.5 m aerial data.

## Limitations

- **No field labels.** The labels are a colour rule. The models partly relearn it. Their added value is transfer without re-tuning, spatial context and calibrated probabilities, not a better definition of health.
- **RGB only.** SWISSIMAGE RS with near-infrared is not free. Without NIR, early stress before discolouration is invisible. The code accepts an NIR band if it becomes available (see data/README).
- **Relative labels and normalisation.** Labels are relative within each flight, and colour normalisation removes real regional differences in mean greenness. The map therefore cannot say that one region is healthier overall; Sentinel-2 adds that absolute check.
- **Flight dates unknown.** swisstopo publishes only the flight year. A colour check per crown type (notebook 01, `results/tables/hr/01_season_check.csv`) shows that the three flights used for labels (Fricktal 2018 and 2024, Ajoie 2020) are summer flights: deciduous crowns are about as green as or greener than conifers and at most 2.3 % are yellow or brown. Flights can still lie weeks apart within the summer; within-flight z-scores and colour normalisation remove flight-wide shifts, but part of the 2018 → 2024 greenness drop could be timing.
- **Weak, rare classes.** Dead crowns are 0.2–1.2 % of all crowns, so their scores rest on a few dozen crowns per area.
- **One transition period.** 2018 → 2024 contains three exceptional drought summers. The scenarios are sensitivity tests, not climate projections. Regeneration, ingrowth and harvesting are not modelled; harvested crowns look like dead ones.
- **Crown delineation.** The SAM outlines follow the photo, but they were not checked against hand-drawn crowns, and the tree boxes still come from the height model: where it merges or splits beech crowns in closed stands, SAM inherits that. Crown attributes from the height model (height, slope) keep the 2–3 m offset between photo and height model.

## Next steps

1. Validate a sample of crowns in the field or against the PROJ-HETRES ground truth (Canton of Jura), and hand-draw about 150 crowns to measure the crown F1 score.
2. Request the SWISSIMAGE tree detector of Beloiu et al. (2023, restricted weights) to replace the height-model boxes.
3. Order SWISSIMAGE RS (NIR) for the three areas and rerun with NDVI-based labels.
4. Add the 2026 flights when published to test the 2020 → 2026 forecast directly.

## AI use

Generative AI (Claude, Anthropic) was used as a coding assistant: to write and debug the notebooks and `scripts/forest_health.py`, to draft documentation text, and to restructure the repository. The research question, the choice of study areas and methods, and the interpretation were decided and checked by the author. The numbers in this README come from the notebook outputs in `results/tables/hr/`; the confidence per predicted class is computed from the per-crown output of notebook 03 (`data/hr.nosync/segmentation_per_crown.parquet`, not in the repository).

## Licence and citation

Geodata © swisstopo (SWISSIMAGE, swissSURFACE3D, swissALTI3D), © BAFU/WSL (NFI forest mixture). Sentinel-2 products contain modified Copernicus Sentinel data.

Key references:

- Swiss Territorial Data Lab: PROJ-HETRES, beech health in the Ajoie. https://tech.stdl.ch/PROJ-HETRES/
- swisstopo: CLASSIFY – health status of beech trees. https://www.swisstopo.admin.ch/en/classify-health-status-of-beech-trees
- Frei, E.R. et al. (2022): European beech dieback after premature leaf senescence during the 2018 drought in northern Switzerland. *Plant Biology* 24(7), 1132–1145.
- Kirillov, A. et al. (2023): Segment Anything. *ICCV*, 3992–4003.
- Beloiu, M. et al. (2023): Individual tree-crown detection and species identification in heterogeneous forests using aerial RGB imagery and deep learning. *Remote Sensing* 15(5), 1463.
- Guo, C. et al. (2017): On calibration of modern neural networks. *ICML*, PMLR 70, 1321–1330.
- Roberts, D.R. et al. (2017): Cross-validation strategies for data with temporal, spatial, hierarchical, or phylogenetic structure. *Ecography* 40, 913–929.
- geoai Python package: https://opengeoai.org
