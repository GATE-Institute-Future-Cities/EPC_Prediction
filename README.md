# Bulgarian EPC Register: Cleaning, Climate and Energy Prediction

Python code to work with the national register of Energy Performance Certificates (EPC) of
Bulgaria. It

1. **cleans** the register exported from the Sustainable Energy Development Agency (SEDA) and flags
   implausible certificates;
2. gives every certificate its **climate**: settlement, climate zone and heating degree-days of
   Regulation No. РД-02-20-3/2022;
3. **predicts** the delivered and the non-renewable primary energy of every building with Random
   Forest, XGBoost and a multilayer perceptron (MLP), from features available without a certificate
   (*Deployable*) or from certificate features (*EPC-based*);
4. **evaluates** the predictions by building type, certificate type and region, with the importance
   of the features;
5. converts the predicted energy into the **EPC class** (A-G) and checks how many of the
   worst-performing buildings (EPBD 2024/1275, Art. 9) are found.

Documentation:
- [docs/data.md](docs/data.md): the register, its columns, the quality checks, the output files
- [docs/technical_report.md](docs/technical_report.md): every module and function, file formats,
  limitations, how to extend the code
- [docs/decision_log.md](docs/decision_log.md): methodological decisions and their evidence

## Installation

Python 3.11 or later; the results were produced with Python 3.13 and the versions pinned in
`requirements.txt`.

```bash
git clone https://github.com/GATE-Institute-Future-Cities/EPC_Prediction.git
cd EPC_Prediction

conda env create -f environment.yml     # or: pip install -r requirements.txt
conda activate epc-bg
pip install -e .                        # the "epc" package of this repository
```

## Data

| Data | Where | Source |
|---|---|---|
| EPC register | **not included**; export it from the [SEDA portal](https://portal.seea.government.bg) and save the `.xlsx` file in `Data/` | Sustainable Energy Development Agency (SEDA) |
| Climate zones | `Data/bg_climate_zones_7801.gpkg` | digitised at GATE Institute from the map of Regulation No. РД-02-20-3/2022 |
| Settlements | `Data/SU_BG_NSI_NM_2025_1.gpkg` | National Statistical Institute (NSI), free use with attribution |

The code was developed with the export of **17 July 2026** (23,916 certificates). The register is
updated continuously, so a newer export gives slightly different numbers. The columns the code
expects are listed in [docs/data.md](docs/data.md).

## Quickstart

Run from the repository root:

```bash
python run_all.py --raw "Data/<SEDA export>.xlsx"   # everything, from the raw export
python run_all.py --list                            # show the steps
python run_all.py --from 03                         # start at step 03
python run_all.py --only 06                         # run one step
```

All outputs are written to `Output/`, which is not part of the repository.

## Repository layout

```
run_all.py                      runs the pipeline steps in order
pipeline/                       the steps, numbered in run order (short scripts)
  01_clean_register.py          raw SEDA export        -> Output/01_cleaned_epc.xlsx
  02_build_training_data.py     climate, training data -> Output/national/02_register_climate.xlsx,
                                                          pool_national_cleaned.xlsx
  03_train_and_score.py         models and metrics     -> Output/national/Results_prediction/scores_*.csv
  04_feature_importance.py      feature importance     -> .../permutation_importance*.csv
  05_epc_classes.py             classes, worst performers -> .../class_*.csv
  06_figures.py                 figures                -> Output/national/figures/*.pdf
src/epc/                        the code (installed with pip install -e .; import epc)
  config.py                     paths, seeds, models, feature sets
  cleaning.py                   cleaning and validation of the register
  climate.py                    settlement, climate zone, heating degree-days
  pools.py                      climate-assigned register and training data
  prediction.py                 feature sets, imputation, models, cross-validation
  scoring.py                    training runs and metrics
  importance.py                 permutation feature importance
  epc_class.py                  EPC class and worst performers from predicted energy
  figures.py                    figures
notebooks/
  01_register_overview.ipynb    the register after cleaning: checks, building stock, energy, climate
  02_results_paper.ipynb        tables of the prediction results, from the saved result files
docs/                           data description, technical report, methodological decisions
Data/                           climate zones and settlements (place the SEDA export here)
Output/                         everything generated (not included)
```

## The steps

Each step can be run alone once the previous ones have been run. The header of each script lists
what it reads and writes.

### 01 - Clean the register

```bash
python pipeline/01_clean_register.py --input "Data/<SEDA export>.xlsx"
```

Renames the Bulgarian columns, keeps the most recent record of each certificate number and
harmonises the building types into 12 categories. It then flags implausible records: missing or
impossible energy values, inconsistent areas and volumes, and a stated class that does not match the
thresholds of the regulation. It also derives variables such as the CO₂ intensity, the estimated main
energy carrier and the number of floors. No flagged record is deleted: `quality_ok` marks the records
that pass every check.

### 02 - Climate and training data

```bash
python pipeline/02_build_training_data.py            # --force to rebuild
```

Matches every record to its settlement and gives it a climate zone and heating degree-days at 19 °C:
the value of the town if the regulation lists it, else that of the municipality's seat town, else that
of the climate zone. The quality-controlled records with a climate become the training data.

### 03 - Train and score the models

```bash
python pipeline/03_train_and_score.py                # --groups delivered, --seeds 42, --retune
```

Trains Random Forest, XGBoost and MLP for two targets (delivered and primary energy), two feature
sets and five seeds: 60 runs. Each run first chooses the hyperparameters by a random
search with 3-fold cross-validation, then predicts every building with 5-fold cross-validation, by a
model that did not see it. The metrics (R², RMSE, MAE, MAPE and median
absolute percentage error) are computed for all records and by building type, certificate type,
climate zone, municipality and settlement type. This is the longest step; every run is saved, so an
interrupted run continues where it stopped.

### 04 - Feature importance

```bash
python pipeline/04_feature_importance.py
```

Random Forest only. Trains a forest with fixed settings on 80% of the records and measures how much its
accuracy on the other 20% drops when a feature is shuffled, for single features and for groups of
features that describe the same property (size, shape, fuel, ...). It does not use the runs of step 03.

### 05 - EPC classes and worst performers

```bash
python pipeline/05_epc_classes.py
```

Random Forest only. Reads the EPC class from the primary energy predicted in step 03 and compares it with the certified class.
Ranks the buildings by predicted primary energy and measures the share of the worst performers found
(43% of residential and 16% of non-residential buildings), against rankings that need no model.
Trains nothing.

### 06 - Figures

```bash
python pipeline/06_figures.py
```

Draws the figures as PDF: climate map, building stock, predicted against certified energy, accuracy
map, worst performers and feature importance.

### Notebooks

`run_all.py` executes both notebooks at the end (step 07). They read the saved files, show the tables,
and train nothing.

## License

[MIT](LICENSE), for the code. The EPC data belong to SEDA and the settlement data to NSI.

## Contributors

Sinda M'Saada (GATE Institute) and [@DDDimitrov13](https://github.com/DDDimitrov13).

## Paper and citation

This code was written for the paper *"Towards Next-Generation Energy Performance Certificates:
Assessing the Predictive Capacity and Data Requirements of EPC Registers"* by Sinda M'Saada, Ali
Aghazadeh Ardebili, Evgeny Shirinyan and Dessislava Petrova-Antonova. If you use it, please cite the
paper; see [CITATION.cff](CITATION.cff).

Where each result of the paper comes from:

| Result | Produced by |
|---|---|
| Quality checks, building stock, classes, energy intensity, climate | `notebooks/01_register_overview.ipynb` |
| Model comparison and accuracy tables, by segment and by municipality | step 03, `notebooks/02_results_paper.ipynb` (section 1) |
| EPC classes, worst-performing buildings | step 05, `notebooks/02_results_paper.ipynb` (section 3) |
| Numbers cited in the discussion | `notebooks/02_results_paper.ipynb` (section 4) |
| Climate-zone map | step 06, `fig_climate_assignment.pdf` |
| EPC class by construction era | step 06, `fig_era_by_class.pdf` |
| Delivered energy by building type | step 06, `fig_energy_by_type_violin.pdf` |
| Predicted against certified energy | step 06, `fig_pred_vs_actual_delivered.pdf`, `fig_pred_vs_actual_primary.pdf` |
| R² by climate zone and municipality | step 06, `fig_r2_map.pdf` |
| Worst performers found | step 06, `fig_worst_performers.pdf` |
| Grouped feature importance | step 04, step 06, `fig_permutation_importance_grouped.pdf` |
| Municipal error against the building mix | step 06, `fig_mdape_shares_municipality.pdf` |
