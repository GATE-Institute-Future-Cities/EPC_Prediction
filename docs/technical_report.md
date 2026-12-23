# Technical report: Bulgarian EPC register pipeline

This report documents the code of this repository: what each pipeline step does, the files
passed between the steps, every module and function of the `epc` package, the algorithms, the
reproducibility mechanisms, the known limitations and how to extend the code. It is the
reference for someone who wants to read, check, rerun or modify the code.

Companion documents:
- [../README.md](../README.md): overview, installation, how to run
- [data.md](data.md): the raw export, its columns, the quality flags, the output files
- [decision_log.md](decision_log.md): methodological decisions, with the evidence

Numbers refer to the SEDA export of 17 July 2026 (23,916 rows).

---

## Contents

1. [Architecture](#1-architecture)
2. [Data flow and file contracts](#2-data-flow-and-file-contracts)
3. [Module reference](#3-module-reference)
   - 3.1 [`epc.config`](#31-epcconfig)
   - 3.2 [`epc.cleaning`](#32-epccleaning)
   - 3.3 [`epc.climate`](#33-epcclimate)
   - 3.4 [`epc.pools`](#34-epcpools)
   - 3.5 [`epc.prediction`](#35-epcprediction)
   - 3.6 [`epc.scoring`](#36-epcscoring)
   - 3.7 [`epc.importance`](#37-epcimportance)
   - 3.8 [`epc.epc_class`](#38-epcepc_class)
   - 3.9 [`epc.figures`](#39-epcfigures)
4. [Command-line interface](#4-command-line-interface)
5. [Notebooks](#5-notebooks)
6. [Reproducibility](#6-reproducibility)
7. [Known limitations and accepted simplifications](#7-known-limitations-and-accepted-simplifications)
8. [Extending the code](#8-extending-the-code)

---

## 1. Architecture

The code has three layers:

```
run_all.py                      orchestration: runs the steps in order (subprocesses)
pipeline/0X_*.py                thin command-line scripts, one per step (argument parsing only)
src/epc/*.py                    the logic, an installable package (pip install -e .)
```

The pipeline scripts contain no logic: each parses its arguments and calls one function of
the package. The same code can therefore be run from the command line, imported from a notebook
(`from epc.figures import mdape_share_figure`), or tested function by function.

### Package modules and their dependencies

```
config  <──────────────────────────────────────── (paths and settings, used by every module)
cleaning                       raw export → cleaned register (class thresholds, carrier factors)
climate                        settlement, climate zone and heating degree-days of every record
pools        ← climate         cleaned register → climate-assigned register → training data
prediction   (sklearn, xgb)    features, imputation, models, cross-validation
scoring      ← prediction      runs (target × pool × features × model × seed) → predictions → metrics
importance   ← prediction      permutation importance
epc_class    ← cleaning, scoring  EPC class from the saved predictions of scoring
figures      ← climate, pools  figures of the paper
```

`cleaning` and `prediction` import no other module of the package: they can be reused alone.

### Pipeline steps

| Step | Script | Package entry point | Reads | Writes (under `Output/`) |
|---|---|---|---|---|
| 01 | `pipeline/01_clean_register.py` | `cleaning.run_pipeline` | raw export (`Data/`) | `01_cleaned_epc.xlsx` |
| 02 | `pipeline/02_build_training_data.py` | `pools.build_pools` | cleaned register, `Data/*.gpkg` | `national/02_register_climate.xlsx`, `national/02_climate_assignment.xlsx`, `national/pool_national_cleaned.xlsx` |
| 03 | `pipeline/03_train_and_score.py` | `scoring.run_scoring` | `pool_national_cleaned.xlsx` | `national/Results_prediction/_runs/*.csv`, `_params/*.json`, `scores_by_seed.csv`, `scores_summary.csv` |
| 04 | `pipeline/04_feature_importance.py` | `importance.run_paper` | `pool_national_cleaned.xlsx` | `national/Results_prediction/permutation_importance*.csv` |
| 05 | `pipeline/05_epc_classes.py` | `epc_class.run_primary_target`, `run_worst_baselines` | saved runs of step 03, `pool_national_cleaned.xlsx` | `national/Results_prediction/class_*.csv` |
| 06 | `pipeline/06_figures.py` | `figures.make_figures` | climate register, result files | `national/figures/*.pdf` |
| 07 | `notebooks/01_register_overview.ipynb`, `notebooks/02_results_paper.ipynb` | — | cleaned register, result files | (tables in the notebooks) |

### What each step does

**01 — Clean the register.** Renames the 32 Bulgarian columns, removes older duplicates of
re-issued certificates, harmonises the building types (12 types), derives the regulation period
and checks the stated class against the regulation's thresholds, infers the main energy carrier,
and flags implausible values. `quality_ok` marks the records that pass every check.

**02 — Climate and training data.** Places every record at its settlement (NSI settlement points), gives
it the climate zone of the regulation's map and the heating degree-days at 19 °C (Table 1 value of
the town, else of the municipality's seat town, else the zone value of Table 2), then
selects the quality-controlled records with a climate as training data.

**03 — Train and score.** For every run (target × pool × feature set × model × seed), 5-fold
out-of-fold cross-validation: every building is predicted once by a model that did not see it.
The predictions are saved, and every metric is recomputed from them.

**04 — Feature importance.** Permutation importance for both feature sets and both targets, for single
features and for groups of features. Random Forest only: the step trains its own forest with fixed
settings on 80% of the records and measures the importance on the other 20%. It does not use the runs
of step 03.

**05 — EPC classes.** Random Forest only. Converts the primary energy predicted in step 03 into classes A–G and compares them with
the certified class, overall and per class, with a no-model baseline; and measures how many of the
worst performers are found, compared with rankings that need no model.

**06 — Figures.** The figures of the paper, as PDF.

**07 — Notebooks.** Rebuild the tables and numbers of the paper from the register and the result
files; they train nothing.

---

## 2. Data flow and file contracts

### 2.1 Raw export → cleaned register (step 01)

**Input**: one sheet of the SEDA export (auto-detected: sheet `EN` if present, else the first
sheet), 32 Bulgarian-named columns. Columns not in `COL_MAP` are dropped.

**Output**: `Output/01_cleaned_epc.xlsx`

| Sheet | Rows | Content |
|---|---|---|
| `all_records` | 21,840 | every record after the duplicate removal, all original and added columns |
| `ml_ready` | `quality_ok` rows | a selection of columns, **without `epc_number`** |
| `summary` | — | counts and distributions |
| `per_category` | one per type | counts and quality per building type |

Row accounting: 23,916 raw → 21,840 after `clean_basic` (rows sharing a certificate number:
the most recent is kept; rows without a certificate number collapse to one, see §7). Of these,
19,031 pass every check (`quality_ok == True`).

### 2.2 Cleaned register → climate register and training data (step 02)

**`Output/national/02_register_climate.xlsx`** (sheet `all_records`): the 21,840 records with
`record_id` (row number, the unique key used everywhere downstream; the certificate number is not
unique for the records without one) and the climate columns of `epc.climate`:
`settlement_ekatte`, `settlement_match`, `settlement_type` (town / village / other),
`settlement_lon`, `settlement_lat`, `climate_zone` (1–9), `hdd19`, `hdd_source`
(`table1` / `seat_table1` / `zone`).

**`Output/national/02_climate_assignment.xlsx`**: tables of the climate-assignment check on the
quality-controlled records (match method, degree-day source, settlement type, per zone).

**`Output/national/pool_national_cleaned.xlsx`** (sheet `training_pool`): the 18,989
quality-controlled records (`is_cleaned`) with a climate, every column of the climate register.

The target is the raw energy intensity (kWh/m²/yr); the climate enters the models as features.

### 2.3 Training data → predictions → metrics (step 03)

A **run** is one combination of target, feature set, model and seed: 2 × 2 × 3 × 5 = 60 runs. Each run
predicts all 18,989 buildings once and is saved as two files with the same name:

- `_runs/<name>.csv`: the predictions, one row per building;
- `_params/<name>.json`: the hyperparameters chosen for this run.

The name lists the settings of the run, separated by two underscores. For example,
`delivered__national_cleaned__EPC_based__RF__seed42` is the Random Forest predicting delivered energy
from the EPC-based features with seed 42 (`national_cleaned` is the name of the training data).

Columns of the predictions file:

| Column | Meaning |
|---|---|
| `record_id` | the building (same number as in the climate register) |
| `building_type`, `municipality`, `city`, `climate_zone`, `settlement_type`, `is_new` | its description, used to compute the metrics by segment |
| `actual` | energy intensity in the certificate, kWh/m²/yr |
| `pred` | predicted energy intensity, kWh/m²/yr |

The models are trained on log(1 + energy), because the energy values are strongly skewed; the
predictions are converted back to kWh/m²/yr before they are saved.

**Evaluation**: all 18,989 records (`eval_set = national`), overall and by building type, climate zone,
municipality, settlement type and certificate type (`is_new`).

**Metric tables**:
- `scores_by_seed.csv`: one row per run × evaluation set × segment;
- `scores_summary.csv`: mean and SD over the seeds. Key columns `target`, `eval_set`, `pool`,
  `feature_set`, `model`, `grouping` (`ALL`, `building_type`, `climate_zone`, `municipality`,
  `settlement_type`, `is_new`), `segment`; metric columns `r2`, `rmse`, `mae`, `mape`,
  `median_ape` (MdAPE), each `_mean` / `_std`; `n`, `mean_actual`, `sd_actual`, `n_seeds`.

Groups of several types (residential / non-residential) are not in the tables; the results
notebook computes them from the run files.

### 2.4 Importance, classes, figures (steps 04-06)

- `permutation_importance.csv` (one row per `feature`), `permutation_importance_grouped.csv` (per
  `group`, with its `features`) and `permutation_importance_year_by_certificate.csv` (per `subset`,
  with its size `n` and R² `r2_subset`): each with `target`, `scenario`, `feature_set`,
  `importance_mean`, `importance_std`.
- `class_primary_target_*.csv` (RF, class from the predicted primary energy):

| Suffix | Content |
|---|---|
| `summary` | mean and SD over the seeds of R², exact class, within ±1, four bands, macro F1, weighted kappa; per evaluation set × subset (all / existing / design-phase) × configuration |
| `by_seed` | the same per seed |
| `naive_baseline` | the no-model baseline, same metrics and subsets |
| `by_class` | per true class: recall, within ±1, precision, mean shift (mean over seeds) |
| `worst_share` | share of the worst performers found (EPBD Art. 9 shares), per group and subset |

- `class_worst_baselines.csv`: share of the worst performers found by the no-model rankings
  (construction year; type × era median), per subset and group, mean and SD over the seeds.

- `figures/*.pdf`: the figures listed in the header of `src/epc/figures.py` (§3.9).

---

## 3. Module reference

Conventions: *private* functions (leading underscore) are internal helpers. "Pool" = the training
data; the column `scenario` of the importance files holds its name.

### 3.1 `epc.config`

Shared settings. Every path is derived from the repository root, so the code works from any
working directory once the package is installed in editable mode.

| Name | Value | Use |
|---|---|---|
| `REPO_ROOT` | `Path(__file__).resolve().parents[2]` | repository root |
| `DATA_DIR`, `OUTPUT_DIR` | `Data/`, `Output/` | |
| `CLEANED_REGISTER` | `Output/01_cleaned_epc.xlsx` | output of step 01 |
| `RUN_DIR` | `Output/national/` | every output of steps 02-06 |
| `REGISTER_CLIMATE`, `CLIMATE_ASSIGNMENT` | `national/02_register_climate.xlsx`, `national/02_climate_assignment.xlsx` | step 02 |
| `RESULTS_DIR`, `RUNS_DIR`, `PARAMS_DIR` | `national/Results_prediction/`, `…/_runs/`, `…/_params/` | steps 03-05 |
| `FIG_DIR` | `national/figures/` | step 06 |
| `SELECTED_POOL` | `"national_cleaned"` | the training data (§2.2) |
| `SEEDS` | `(42, 43, 44, 45, 46)` | |
| `N_FOLDS` | `5` | |
| `MODELS` | `("XGB", "RF", "MLP")` | |
| `PAPER_FEATURE_SETS` | `("Deployable", "EPC_based")` | |
| `TARGETS` | `delivered` → `ep_delivered_current`, `primary` → `ep_primary_current` | |
| colour constants | `INK`, `SURFACE`, `BLUE`, `RED`, … | figure palette |

**`pool_path(pool)`** → `RUN_DIR / f"pool_{pool}.xlsx"`.

---

### 3.2 `epc.cleaning`

Turns the raw export into the cleaned register. Entry point `run_pipeline`. All checks write
boolean `flag_*` columns; `quality_ok` is true when no `flag_*` column is true.

#### Constants (regulatory data)

| Name | Content | Source |
|---|---|---|
| `REG_DATE_2016`, `REG_DATE_2022` | 2016-03-07, 2022-11-18 | entry into force of Е-РД-04-2/2016 and РД-02-20-3/2022 |
| `COL_MAP` | raw Bulgarian column name → code name | the export (see data.md) |
| `building_type_MAP` | raw type string (BG and EN variants) → one of 12 types | |
| `CLASS_THRESHOLDS_2022` | per type: class → (lower, upper) primary energy, kWh/m²/yr, A–G | РД-02-20-3/2022, Annex 2 |
| `CLASS_THRESHOLDS_2016` | the same, scale AA–G | Е-РД-04-2/2016, Annex 6 |
| `ENERGY_CARRIER_FACTORS_2022` | per carrier: `nren`, `ren`, `tot` primary factors, `co2` (g/kWh) | РД-02-20-3/2022, Annex 1, Part 3, Table 1 |
| `ENERGY_CARRIER_FACTORS_2016` | the same for 2016 (6 carriers) | Е-РД-04-2/2016 |
| `_EFF_THRESH`, `_CO2_THRESH` | per regulation period: sorted (upper bound, label) tables | built at import from the factor tables |
| `_LABEL_TO_CARRIERS` | label → set of carriers it can stand for | |

The 12 building types: Administrative, Commercial, Cultural, Educational - kindergartens /
schools / universities, Healthcare, Hospitality, Residential - Apartment-block / Multi-family /
Single-family, Sports. Raw types not in the map stay NaN and are flagged.

#### Carrier inference (private helpers)

The export has no heating-fuel column. The main carrier is inferred from two independent
signals, each matched against the regulation's factors:

- **efficiency ratio** = delivered / primary ≈ 1 / f_P,nren of the dominant carrier
  (electricity 2022: 1/2.3 ≈ 0.43; district heating 0.77; fossil fuels 0.91; ratio > 1 →
  biomass, whose f_P,nren < 1);
- **CO₂ intensity** = CO₂ / delivered energy ≈ the carrier's CO₂ factor.

| Function | What it does |
|---|---|
| `_carrier_label(names)` | readable label for carriers sharing one factor value, e.g. `{fossil_gas, fossil_liquid, fossil_solid}` → `"fossil_fuel"`, `{fossil_liquid, district_heating}` → `"fossil_liquid_or_district_heating"` |
| `_build_eff_thresholds(factors)` | groups carriers with `nren ≥ 1` by `1/nren`, sorts the group centres, and returns `[(midpoint between consecutive centres, label)]`, last bound `inf`. Biofuels are excluded (handled by the "ratio > 1" rule) |
| `_build_co2_thresholds(factors)` | the same on `co2/1000` (kg/kWh) for carriers with `co2 > 0` |
| `_apply_thresh(val, thresholds)` | first label whose upper bound ≥ `val`; `"unknown"` for NaN or ≤ 0 |
| `_resolve_carrier(eff_label, co2_label)` | maps both labels to carrier sets and intersects them: one carrier → that carrier; several → the more specific label; empty (contradictory signals) or an unknown signal → `"unknown"` |

Example: efficiency → `district_heating`, CO₂ → `fossil_liquid_or_district_heating` →
intersection `{district_heating}`.

#### `load_and_standardise(filepath, sheet_name=None)`

Reads the export (`openpyxl`; an old `.xls` file needs the package `xlrd`, not in `requirements.txt`), picks the sheet, renames columns
via `COL_MAP` (matching after stripping whitespace) and drops unmapped columns. Returns the
renamed DataFrame.

#### `clean_basic(df)` → `(df, flags)`

1. Flags non-building rows by name (`ОСВЕТЛЕНИЕ`, `УЛИЧНО`, `ВИО НА`).
2. `year_built` 0 → NaN.
3. **Duplicate removal**: the key is `epc_number`, set to NaN when it contains no digit
   (some rows carry a label such as "ПАМЕТНИК НА КУЛТУРАТА" instead of a number). Rows are
   sorted by `epc_date_issue` descending and `drop_duplicates(subset=key, keep="first")`
   keeps the most recent certificate per number. Because `drop_duplicates` treats all NaN
   keys as equal, rows without a certificate number collapse to a single row (§7).
4. Numeric coercion of the area, volume, energy, CO₂ and financial columns
   (`pd.to_numeric(errors="coerce")`).
5. `heated_vol_m3` 0 → NaN.

The returned `flags` frame is not used further (the same checks are recomputed in
`validate_ranges`); it is kept for inspection.

#### `harmonise_building_types(df)`

- `building_type` = `building_type_raw` (stripped) mapped through `building_type_MAP`;
  unmapped types are printed and left NaN.
- `has_individual_scale` = raw type starts with "Скала с индивидуални граници на класовете"
  (class rated on a building-specific scale; skipped by the class check).
- **Name-based correction**: a residential record whose name matches
  `АДМИН|ОФИС |БИЗНЕС|БАНК(?!ОВ)|ТЪРГОВСК|ХОТЕЛ` and not `ЖИЛ|ЖИЛИЩ|АПАРТАМЕНТ` is re-typed
  `Administrative`; the marker column `type_corrected_by_name` (84 records) is deliberately
  **not** named `flag_*`, so corrected records stay in `quality_ok`.
- `building_type_detailed`: Commercial split into "unspecified" and "Shop/Warehouse/Mall";
  equal to `building_type` elsewhere (not used by the models).

#### `validate_ranges(df)`

Adds the range and consistency flags and a first `quality_ok` (recomputed later):

| Flag | Condition |
|---|---|
| `ep_delivered_extreme` | delivered > 2,000 or < 0 |
| `ep_delivered_zero` | delivered = 0 |
| `ep_primary_extreme`, `ep_primary_zero` | primary > 5,000 or < 0; primary = 0 |
| `ep_after_ecm_negative` | delivered after the measures < 0 |
| `heated_gt_gfa` | heated area > GFA |
| `gfa_lt_footprint` | GFA < footprint (footprint > 0) |
| `volume_extreme` | heated volume > 1,000,000 m³ |
| `storey_height` | heated volume / heated area outside 2–10 m |
| `cooling_gt_heated_vol` | cooled volume > heated volume |
| `floors_extreme` | GFA / footprint > 50 (footprint > 0) |
| `is_non_building` | name or raw type contains lighting / water-system keywords |
| `building_type_notmapped` | `building_type` NaN |
| `missing_both_areas` | heated area and GFA both missing or both 0 |
| `missing_heated_area` | heated area 0 while GFA > 0 |
| `missing_ep_delivered` | delivered missing or 0 |

Each flag is stored as `flag_<name>`.

#### `validate_classes(df)`

- `regulation_period` from `epc_date_issue`: `pre_2016` (< 2016-03-07), `reg_2016`,
  `reg_2022` (≥ 2022-11-18), `unknown` (no date).
- `class_expected`: the class whose interval `[lo, hi)` in the period's threshold table
  contains `ep_primary_current`; NaN for `pre_2016` (relative scale, no fixed limits),
  `unknown`, individual-scale records, types without thresholds, or primary ≤ 0.
- `class_validation_note`: why a record was not checked.
- `flag_class_mismatch`: stated class ≠ expected class, where both exist.

#### `engineer_features(df)`

| Column | Definition |
|---|---|
| `efficiency_ratio` | delivered / primary (both > 0) |
| `co2_intensity_kgkwh` | `co2_current_tyr × 1000 / energy_total_current_kwh` (both > 0; CO₂ = 0 is a missing-value marker). Above 1.0 kg/kWh, higher than any carrier factor, it is set to missing and marked in `co2_intensity_implausible` |
| `carrier_from_eff`, `carrier_from_co2` | the two carrier signals, thresholds of the record's regulation period (`pre_2016` uses the 2016 factors) |
| `estimated_main_carrier`, `carrier_signals_agree` | `_resolve_carrier` of the two; agree = not `"unknown"` |
| `heated_area_ratio` | heated area / GFA |
| `compactness` | heated area / heated volume |
| `n_floors_est` | round(GFA / footprint), footprint > 0; 0 → NaN |
| `decade` | `year_built // 10 × 10` |
| `building_age` | `2025 − year_built` |
| `is_new` | `epc_type` contains "Нова" (design-phase certificate) |
| `has_cooling` | cooled volume > 0 |
| `flag_ep_delivered_near_zero` | 0 < delivered < 1 |
| `flag_year_before_1850` | `year_built` < 1850 |

Finally **`quality_ok` is recomputed from every `flag_*` column** (19 flags):
`n_quality_flags` = number of true flags, `quality_ok = n_quality_flags == 0`. This last
recomputation is the one that counts: it includes the class check and the two checks above, which did
not exist when `validate_ranges` set the first value.

#### `generate_report(df)`

Prints counts, class and type distributions, energy statistics (quality_ok rows), flag counts,
carrier distribution and feature completeness. No return value.

#### `export(df, output_path)`

Writes the four sheets (§2.1) with `openpyxl`. The `summary` and `per_category` sheets are
built from the same statistics as the report.

#### `run_pipeline(input_path, output_path, sheet_name=None)`

Runs the seven sub-steps in order: `load_and_standardise` → `clean_basic` →
`harmonise_building_types` → `validate_ranges` → `validate_classes` → `engineer_features` →
`generate_report` + `export`. Returns the final DataFrame. The output folder must exist
(the step-01 script creates it).

---

### 3.3 `epc.climate`

Settlement, climate zone and heating degree-days at 19 °C of every record. Entry point
`assign_climate`. Regulation: Наредба № РД-02-20-3 от 9.11.2022 г., Annex 3 (Table 1 =
degree-days per town, Table 2 = base values per climate zone).

#### Constants

| Name | Content |
|---|---|
| `NSI_SETTLEMENTS`, `CLIMATE_ZONES` | `Data/SU_BG_NSI_NM_2025_1.gpkg` (NSI settlement points), `Data/bg_climate_zones_7801.gpkg` (zones digitised at GATE Institute from the regulation's map) |
| `ZONE_CRS` | `EPSG:7801` (BGS2005 / CCS2005, metres) |
| `HEATING_DEGREE_DAYS_TABLE1_2022` | town → (heating days, HDD at 19 °C, heating days, HDD at 17 °C), Table 1 |
| `DD19_IDX` | `1`: position of the HDD at 19 °C in the tuple |
| `HDD19_TABLE2_BY_ZONE` | zone → HDD at 19 °C, Table 2 (zone 1: 2,400 … zone 9: 2,100) |
| `TABLE1_NSI_NAMES`, `TABLE1_UNPLACED` | Table 1 towns renamed since (Преслав → Велики Преслав, Грудово → Средец), and towns that cannot be placed unambiguously |
| `MUNICIPALITY_NSI_NAMES`, `MUNICIPALITY_SEATS` | register → NSI municipality names; seat town of the municipalities not named after their seat (Столична → София, Марица / Родопи → Пловдив, …) |
| `NSI_TYPES` | `гр.` → town, `с.` → village (anything else: other) |

#### Functions

**`load_settlements()`**: the NSI settlement points with their climate zone (the polygon that
contains the point; points just outside every polygon, on the coast or the border, take the
nearest zone, distance kept in `zone_distance_m`) and their Table 1 value if they are a listed town.

**`municipality_seats(settlements)`**: NSI municipality → its seat settlement.

**`match_settlements(df, settlements)`**: the settlement of every record, from its `city` and
`municipality`. Methods, in order: `exact` (type + name + municipality); `name_in_municipality`;
`name_in_province` (if unique); otherwise `municipality_seat` (the location of the
municipality's seat). Records without a municipality stay `unmatched`.

**`assign_climate(df, settlements)`**: adds `settlement_ekatte`, `settlement_match`,
`settlement_type`, `settlement_lon` / `settlement_lat`, `climate_zone` and `hdd19` with its
source `hdd_source`, first available of: `table1` (the settlement is a Table 1 town),
`seat_table1` (its municipality's seat town is), `zone` (Table 2 value of its zone). Table 1 is
preferred because it is per town and includes the altitude (note 2 of Annex 3 applies the zone
values below 500 m only).

**`climate_summary(df)`**: the tables of `02_climate_assignment.xlsx`.

On the 18,989 records of the training data: 13,030 take their own Table 1 value, 2,514 their
seat town's, 3,445 the zone value.

---

### 3.4 `epc.pools`

Builds the climate-assigned register and the training data. Entry point `build_pools`.

**`is_cleaned(df)`**: `quality_ok` and no class mismatch (the definition of "quality-controlled"
used everywhere downstream).

**`POOLS`**: pool name → rule on the climate-assigned register (§2.2). Only records with a
climate (`hdd19` known) enter a pool.

**`build_register_climate()`**: reads `all_records` of the cleaned register, runs
`climate.assign_climate`, adds `record_id`, writes `02_register_climate.xlsx` and the check tables.

**`build_pools(names=None, force=False)`**: builds the climate register if it is missing (or with
`force`) and every pool of `POOLS`; existing files are kept unless `force`.

---

### 3.5 `epc.prediction`

Target preparation, imputation, feature sets, models and cross-validation.

#### Constants

| Name | Value / content |
|---|---|
| `STORY_HEIGHT_FALLBACK` | 2.53 m: storey height when a type has no valid volume/area |
| `POOL_IMPUTE_COLUMNS` | columns imputed by `impute_pool` |
| `CLIMATE_FEATURES` | `hdd19`, `climate_zone`, `settlement_type` |
| `FEATURE_SET_BUILDERS` | `Deployable`, `EPC_based` → `builder(df)` |
| `MODEL_SPECS` | model name → estimator, search space, number of combinations, scaling |
| `MLP_LOG_FEATURES` | size variables log-transformed for the MLP |

#### Utilities

**`convert_european_numbers(value)`**: float from a number or a string with a decimal comma;
anything else → NaN.

**`fillna_by_building_type(values, building_type)`**: fills NaN with the median of the
building's type, then with the overall median for types without any value.

**`estimate_heated_volume(df)`**: for missing heated volume, heated area × the type's median
storey height (volume / area over records with both > 0), or `STORY_HEIGHT_FALLBACK`.

**`impute_pool(df)`**: once per pool, before cross-validation. For each column of
`POOL_IMPUTE_COLUMNS` present: numeric conversion, footprint ≤ 0 → NaN, then
`fillna_by_building_type`. Heated volume via `estimate_heated_volume`. Uses inputs only,
never the target. Returns a copy.

**`prepare_target_data(df, target_column)`** → `(df_clean, target, target_transformed,
use_log_target)`: keeps rows with target > 0; `use_log_target` = |skewness| > 1 (true for
both targets); `target_transformed = log1p(target)`.

#### Feature sets

| Builder | Columns |
|---|---|
| `create_deployable_features` → **Deployable** (7) | `footprint_m2`, `gfa_m2`, `construction_year`, `building_category` + climate (`hdd19`, `climate_zone`, `settlement_type`) |
| `create_epc_based_features` → **EPC_based** (16) | `area_heated`, `area_total` (GFA), `volume_heated`, `construction_year`, `building_category`, `heating_efficiency_ratio` (heated area / GFA), `area_to_volume_ratio` (heated area / volume), `co2_intensity_kgkwh`, `is_new`, `estimated_main_carrier`, `n_floors_est`, `cooling_vol_m3`, `regulation_period` + climate |

The two ratios are given explicitly because tree models split on one variable at a time and
cannot form them from the separate inputs. **`add_climate_features(features, df)`** appends
`CLIMATE_FEATURES` last. In Deployable,
footprint ≤ 0 is set to missing and imputed by type (a footprint of 0 occurs almost only on
design-phase certificates; left as 0 it would reveal the certificate type).

#### Models (`MODEL_SPECS`)

| Model | Estimator (fixed settings) | Search space | Combinations |
|---|---|---|---|
| RF | `RandomForestRegressor(random_state=42)` | `n_estimators` 200/300/500, `max_depth` 15/20/None, `min_samples_split` 2/5/10, `max_features` sqrt/log2/None | 20 |
| XGB | `XGBRegressor(random_state=42)` | `n_estimators` 200/300/500, `max_depth` 4/6/8, `learning_rate` 0.05/0.1/0.15, `subsample` 0.8/0.9/1.0, `colsample_bytree` 0.8/0.9/1.0 | 20 |
| MLP | `MLPRegressor(max_iter=500, early_stopping=True, validation_fraction=0.2, random_state=42)` | `hidden_layer_sizes` (100,50)/(150,100,50)/(200,100,50), `alpha` 0.01/0.1/0.5, `learning_rate_init` 0.001/0.01/0.05 | 15 |

**`_encode_and_impute(X)`**: label-encodes text columns, replaces ±inf by NaN and fills the
rest with column medians. Inputs only.

**`_model_input(X, spec)`**: tree models get `X` unchanged. For the MLP, the columns of
`MLP_LOG_FEATURES` are transformed by `log1p(max(x, 0))` and every column is standardised
(`StandardScaler`, fitted on the whole pool). The log transform keeps a few very large
buildings (e.g. a shopping mall with 650,000 m³, ~27 SD above the mean) from making the
network extrapolate to absurd values.

#### `cross_validated_evaluate(model_name, df_clean, builder, target_transformed, use_log_target, n_splits=5, random_state=42, best_params=None)`

The evaluation of one run (one target, feature set, model and seed):

![Hyperparameter search and cross-validation](cv_scheme.svg)

1. `impute_pool(df_clean)`, features, encoding, `_model_input` (inputs only).
2. **Hyperparameters** (3-fold cross-validation): if `best_params` is given (saved by an earlier run), they are used;
   otherwise `RandomizedSearchCV(n_iter, cv=3, scoring="r2", random_state=seed)` on the whole
   pool and the log target picks them. They are then frozen.
3. **5-fold out-of-fold predictions**: `KFold(shuffle=True, random_state=seed)`; in each fold a
   fresh `clone` of the estimator with the frozen settings is trained on 4/5 and predicts 1/5.

Returns the hyperparameters, fold R² / MAE and `oof_pred` (one prediction per row, log scale).
The seed controls the fold split and the hyperparameter sample; the estimators' own
`random_state` stays 42.

---

### 3.6 `epc.scoring`

Runs the models and computes the metrics. Entry point `run_scoring`.

| Name | Value |
|---|---|
| `RUN_GROUPS` | `delivered` and `primary`: the target × both feature sets × XGB / RF / MLP |
| `EVAL_SETS` | `national` and its segments (§2.3) |
| `SAVED_COLUMNS` | the building columns kept in each run file |
| `MIN_N` | 5: minimum buildings for a segment's metrics |

**`load_pool(pool, target)`**: reads the pool and calls `prepare_target_data` on the raw target.
**`run_file`**, **`params_file`**, **`load_params`**: paths of a run's predictions and
hyperparameters; saved hyperparameters are read back (lists → tuples for the MLP layers).
**`run_one(loaded, feature_set, model, seed, best_params)`**: one cross-validation run; one row
per building, the prediction back-transformed with `expm1`.
**`metrics(sub)`**: for a group of buildings: `n`, `mean_actual`, `sd_actual`; if `n ≥ MIN_N`:
R², RMSE, MAE, MAPE and MdAPE (median of |pred − actual| / actual).
**`eval_records(target)`**: evaluation set → `record_id`s (records of the defining pool with a
valid target).
**`segment_rows(frame, eval_ids)`**: metrics of one run on every evaluation set the pool covers,
overall and per segment.
**`summarize()`**: reads the run files of `RUN_GROUPS` and writes `scores_by_seed.csv` and
`scores_summary.csv`.
**`planned_runs(groups, seeds)`**, **`run_scoring(groups, seeds, summarize_only=False,
retune=False)`**: runs every planned run not yet saved (data loaded once per target), saving predictions and
hyperparameters, then `summarize()`. Saved hyperparameters are reused unless `retune`.

---

### 3.7 `epc.importance`

Permutation importance of a Random Forest. Entry point `run_paper`.

**`_random_forest()`**: fixed settings `n_estimators=300, max_depth=15, min_samples_split=5`
(no search, so the importance does not depend on a hyperparameter sample).
**`_features_split(...)`**: features of the whole pool, encoded, split into training and test rows.
**`fit_and_get_importance(df, feature_builder, label, target_column)`**: prepare the target,
impute the pool, split 80/20 (`random_state=42`), train on the 80%, then
`sklearn.inspection.permutation_importance` on the **20% test part only**: each feature is
shuffled 15 times and the drop in R² (log scale) recorded. Returns `feature`, `importance_mean`,
`importance_std`. With `groups`, the same fitted model also gives (via **`shuffled_drop`**, all
columns of a group shuffled with the same row order, 15 times): the **grouped importance** of
`FEATURE_GROUPS` (size, shape, fuel, certificate, cooling, construction year, building type,
climate; cooled volume alone because it is filled for 7% of the records only and then ≈ heated
volume), and the importance of the **construction year within the in-use and within the
design-phase** test buildings (year shuffled within the subset, R² of the subset).
**`run_paper()`**: both feature sets × both targets →
`permutation_importance.csv`, `permutation_importance_grouped.csv`,
`permutation_importance_year_by_certificate.csv`.

---

### 3.8 `epc.epc_class`

EPC class (A–G) from the saved predictions of step 03; no model is trained. The class is a fixed
function of non-renewable primary energy, building type and the regulation in force at the issue
date (thresholds `CLASS_THRESHOLDS_2016` / `_2022` in `epc.cleaning`).

| Name | Value |
|---|---|
| `FEATURE_SETS`, `MODELS` | both feature sets; `("RF",)` |
| `EVAL_SET` | `"national"` (the training data with a valid target) |
| `WORST_SHARES` | `{"residential": 0.43, "non_residential": 0.16}` (EPBD 2024/1275 Art. 9) |
| `CLASS_ORDER`, `CLASS_RANK` | `AA, A, …, G` and their ranks (for ±1 class and kappa) |
| `BAND4` | class → band A / B / CD / EFG (as in Ali et al. 2021, for the comparison with Ireland) |

#### Metrics and baseline

**`to_class(ep, building_type, regulation_period)`**: class whose `[lo, hi)` contains `ep`
(negative values set to 0), 2022 table for `reg_2022`, else 2016. Same rule as
`cleaning.validate_classes`.
**`class_eligible(df)`**: `reg_2016` or `reg_2022`, no individual scale, a stated class.
**`class_metrics(true_cls, pred_cls)`**: `n_class`, exact accuracy, within ±1 class, four-band
accuracy (`acc_band4`), macro F1, quadratically weighted kappa (on the ranks).
**`class_metrics_by_class(true_cls, pred_cls)`**: per true class: `n_true`, `n_pred`, recall,
within ±1, precision, mean shift (predicted − true rank; > 0 = predicted worse than certified).
**`worst_share(rows, true_col, pred_col)`**: residential and non-residential buildings are ranked
separately by primary energy (all rows with a known value, not only class-eligible ones); share
of the true worst k (k = share × n) also among the predicted worst k. Same k on both sides, so
recall = precision; a random choice scores the share itself.
**`naive_baseline(rows)`**: the most frequent class of each building type × regulation period,
from the evaluated buildings themselves (in-sample, favourable to the baseline); for
`acc_band4`, the most frequent band.

#### Runs

**`load_info()`**, **`saved_runs(target)`**, **`prepare_rows(run, info)`**,
**`subsets(rows, ids)`**: the saved runs with the class columns, split by
subset (`all`, `existing`, `design_phase`) of the national evaluation set (**`national_ids`**).
**`write_outputs(...)`**: the files of §2.4.

**`run_primary_target()`**: primary-energy runs (group `primary`); the class is read
from the predicted primary energy.

**`run_worst_baselines()`** (no-model rankings): on the training data with a
primary energy, **`baseline_scores`** ranks buildings (higher = worse) by `construction_year`
(oldest first) and by `archetype_median`, the median primary energy of the building's type ×
construction era (**`era_of`**: decade, pre-1950 together) over all records (in-sample,
favourable to the baseline). Missing years: type median. A tiny seeded random number orders
equal scores; the five seeds only change that order. Scored with `worst_share` on the same
subsets as the RF. A random selection finds the share itself and is not simulated.

---

### 3.9 `epc.figures`

Figures of the paper, written as PDF to `FIG_DIR` by **`make_figures()`** (needs the
results of steps 02-05). MdAPE is the metric for comparing segments: R²
depends on the spread of the actual values within the segment.

| Function | File |
|---|---|
| `climate_map` | `fig_climate_assignment.pdf`: zones by Table 2 degree-days, records by degree-day source |
| `era_by_class_figure` | `fig_era_by_class.pdf`: records per construction era, stacked by class |
| `energy_by_type_violin` | `fig_energy_by_type_violin.pdf`: delivered energy by type, in-use vs. design-phase |
| `importance_figure` | `fig_permutation_importance_grouped.pdf`: feature groups shuffled together |
| `pred_vs_actual_figure(target)` | `fig_pred_vs_actual_delivered.pdf`, `_primary.pdf`: hexagon density, R² and MdAPE per panel |
| `r2_map` | `fig_r2_map.pdf`: zones and municipalities (≥ 150 records) |
| `mdape_share_figure`, `mdape_share_scatter` | `fig_mdape_shares_municipality.pdf`: municipal MdAPE vs. design-phase and non-residential shares, Spearman ρ, Theil–Sen line |
| `worst_performers_figure` | `fig_worst_performers.pdf`: EPBD Art. 9 worst performers found among in-use certificates, RF (both feature sets) vs. construction year and type × era median, random as a dashed line |

Helpers: `apply_style` (fonts embedded), `_runs`, `_r2`,
`_mdape`, `mdape_by_group` (MdAPE and the two shares per municipality or zone, per seed then
averaged), `municipality_en` (transliteration, Столична = Sofia).

---

## 4. Command-line interface

All commands run from the repository root.

| Script | Arguments |
|---|---|
| `run_all.py` | `--raw FILE` (needed for step 01), `--from STEP`, `--only STEP`, `--list` |
| `01_clean_register.py` | `--input/-i FILE` (required), `--output/-o FILE`, `--sheet/-s NAME` |
| `02_build_training_data.py` | `--force` |
| `03_train_and_score.py` | `--groups delivered primary` (default both), `--seeds`, `--summarize-only`, `--retune` |
| `04_feature_importance.py` | — |
| `05_epc_classes.py` | — |
| `06_figures.py` | — |

`run_all.py` runs each command as a subprocess with the current Python and stops at the first
failure. Without `--raw`, step 01 is skipped if `Output/01_cleaned_epc.xlsx` exists. Notebooks are executed with
`jupyter nbconvert --execute --inplace`.

---

## 5. Notebooks

- **`notebooks/01_register_overview.ipynb`**: the register after cleaning: quality checks, building
  stock, classes, energy intensity, relations between the model inputs, climate.
- **`notebooks/02_results_paper.ipynb`**: accuracy, feature importance, classes, worst performers and
  the numbers cited in the discussion, from the result files.

Both only read files, train nothing and run in about a minute.

The notebooks locate the repository root themselves (first cell).

---

## 6. Reproducibility

- **Seeds**: `SEEDS = 42…46` set the fold split and the hyperparameter sample of each run;
  estimators keep `random_state=42`. Importance uses one 80/20 split with seed 42. With the same
  library versions (`environment.yml`) the results are reproducible to floating-point precision.
- **Resumable runs**: step 02 keeps existing files, step 03 skips saved runs and reuses saved
  hyperparameters (`--retune` to search again). The metric tables are always recomputed from the
  saved runs. A full rerun should start from an empty `Output/`, so that no stale file survives.
- **Determinism of the cleaning**: no randomness; the duplicate removal depends on the sort by
  issue date (ties keep the order of the export).
- **Regulatory figures** are transcribed in the code (`cleaning.py`, `climate.py`) with their
  source; they are not downloaded.

---

## 7. Known limitations and accepted simplifications

| Topic | Behaviour | Effect / reason it is accepted |
|---|---|---|
| Rows without a certificate number | `drop_duplicates` treats all missing keys as one group and keeps one row (1,479 dropped; 1,448 are street or outdoor lighting, 4 have an energy value) | Negligible. The one kept row is excluded by other checks. |
| Certificate numbers are not unique | the duplicate removal by number (597 rows) also removes distinct buildings | Tested (see [decision_log.md](decision_log.md)): national R² changes by ≤ 0.004, MdAPE by ≤ 0.3 points. |
| Repeated certificates of one building | cannot be identified reliably: the cadastral identifier is filled for about half of the records and addresses are not standardised | Some repeats and sections of one project can fall on both sides of a fold, slightly favouring the accuracy. |
| Hyperparameter search | once on the whole pool, including the rows later used as test folds | Slightly optimistic in absolute terms, identical for both feature sets; nested CV would remove it at ~5× the cost. |
| Imputation, encoding, MLP scaling | computed on the whole pool, before the folds | Inputs only, never the target; matches deployment, where the inputs of the whole stock are known. |
| Records without a climate | no municipality → no settlement → left out of the training data (42 quality-controlled records) | Negligible. |
| Degree-days | Table 1 value of the town, else of the seat town, else the zone value | The zone value ignores altitude (Annex 3, note 2); used for 18% of the records. |
| `estimated_main_carrier`, `co2_intensity_kgkwh` | derived from the certificate's own energy results | Certificate features (EPC_based only); EPC_based is an upper bound. |
| Naive class baseline | in-sample mode per type × regulation | Favourable to the baseline, so the comparison is conservative. |
| Percentage errors (MAPE, MdAPE) | relative to the actual value | Undefined for actual ≤ 0 (such rows are not in any target); MAPE is inflated by very small actual values, hence MdAPE in the paper. |
| `pre_2016` certificates | class not checked, not class-eligible | Relative scale without fixed limits. |
| `ml_ready` sheet | has no `epc_number` | Use `all_records` filtered on `quality_ok`. |

---

## 8. Extending the code

**A new export.** Put it in `Data/`, move `Output/` away, run
`python run_all.py --raw "Data/<file>.xlsx"`. If SEDA renames a column, add it to `COL_MAP`;
a new raw building type shows up in the step-01 warning "unmapped building types" and must be
added to `building_type_MAP`.

**A new quality check.** Add a `flags["<name>"] = <boolean Series>` in `validate_ranges`, or a
`df["flag_<name>"]` column in `engineer_features` (before the final recomputation). Any
`flag_*` column excludes records from `quality_ok`; a marker that should not exclude records
must not start with `flag_`.

**Other training data.** Add a rule to `pools.POOLS`, then a run group in `scoring.RUN_GROUPS`.

**A new feature set.** Write `create_<name>_features(df)` returning a DataFrame (text columns
are label-encoded automatically), register it in `FEATURE_SET_BUILDERS`, and use it in a run
group. Features are built once on the whole pool, so they must use input columns only, never
the target (a target-derived statistic would leak the test buildings' energy).

**A new model.** Add an entry to `MODEL_SPECS` (estimator factory, `param_grid`, `n_iter`,
`needs_scaling`) and to `config.MODELS`.

**A new metric.** Add it to `scoring.metrics`, then run
`python pipeline/03_train_and_score.py --summarize-only` (no retraining needed).
