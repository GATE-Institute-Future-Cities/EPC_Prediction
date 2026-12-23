# Data

## The raw export

The national register of energy performance certificates (EPC) of the Sustainable Energy Development
Agency (SEDA, Агенция за устойчиво енергийно развитие) can be exported as an `.xlsx` file from
https://portal.seea.government.bg. It is **not included** in this repository. The paper uses the
export of 17 July 2026: one sheet, 23,916 rows, 32 columns, one row per certificate. A newer export
with the same columns can be used (`python run_all.py --raw "Data/<file>.xlsx"`); its numbers will
differ slightly.

### Columns

The cleaning step renames the Bulgarian column names to the names used in the code
(`COL_MAP` in `src/epc/cleaning.py`). Areas in m², volumes in m³, energy intensities in kWh per
m² of heated area per year. ESM (ЕСМ) = energy-saving measures recommended in the certificate.

| Column in the export | Name in the code | Meaning |
|---|---|---|
| Сертификат | `epc_number` | certificate number (identifies the certificate) |
| Наименование | `name` | name of the building |
| Област | `province` | province |
| Община | `municipality` | municipality (Sofia = "община Столична") |
| Населено място | `city` | settlement (Sofia city = "гр. София") |
| Адрес | `address` | address |
| Година на въвеждане в експлоатация | `year_built` | year the building was put into use (0 = unknown) |
| Кадастрален идентификатор | `cadastral_id` | cadastral identifier (often empty) |
| Тип | `building_type_raw` | building type as registered (harmonised into 12 types) |
| Тип сертификат | `epc_type` | certificate type: "Нова" (new, design phase) or "Съществуваща" (existing building) |
| Клас актуално състояние | `class_current` | energy class of the current state (A-G, AA in the 2016 scale) |
| Клас след ЕСМ | `class_after_ecm` | class after the recommended measures |
| Дата на издаване на сертификата | `epc_date_issue` | issue date (decides which regulation applies) |
| Крайна дата на валидност на сертификата | `epc_date_expiry` | expiry date |
| ЗП, m2 | `footprint_m2` | footprint (0 = not recorded) |
| Разг.застр. площ, m2 | `gfa_m2` | gross floor area (GFA) |
| Отопляема площ, m2 | `heated_area_m2` | heated floor area |
| Отопляем обем, m3 | `heated_vol_m3` | heated volume (0 = not recorded) |
| Oбем на охл., m3 | `cooling_vol_m3` | cooled volume (0 = no cooling) |
| Потребна енергия акт. състояние, KWh/m2 | `ep_delivered_current` | **delivered (final) energy intensity**, current state - the main prediction target |
| Потребна енергия след ЕСМ, KWh/m2 | `ep_delivered_after_ecm` | delivered energy intensity after the measures |
| Първична акт. състояние, KWh/m2 | `ep_primary_current` | **non-renewable primary energy intensity**, current state - decides the class |
| Първична след ЕСМ, KWh/m2 | `ep_primary_after_ecm` | primary energy intensity after the measures |
| Емисии CO2 | `co2_current_tyr` | CO₂ emissions, current state (t/yr) |
| Генерирани СO2 след ЕСМ, т./год | `co2_after_ecm_tyr` | CO₂ emissions after the measures (t/yr) |
| Потребна енергия акт.състояние, KWh/год. | `energy_total_current_kwh` | delivered energy of the whole building (kWh/yr) |
| Потребна енергия след ЕСМ, KWh/год. | `energy_total_after_ecm_kwh` | the same after the measures |
| Спестена потребна енергия, KWh/год. | `energy_saved_kwh` | energy saved by the measures (kWh/yr) |
| Спестени средства, лв./год. | `funds_saved_bgn` | money saved (BGN/yr) |
| Спестени Со2, т./год. | `co2_saved_tyr` | CO₂ saved (t/yr) |
| Необходими инвестиции лв./год. | `investment_bgn` | investment needed (BGN) |
| Срок на откупуване, год. | `payback_years` | payback time (years) |

### Things that are easy to misread

- **Delivered energy is calculated, not metered.** It is the energy bought by the building
  (fuel or electricity input) according to the certificate's calculation method. For heating
  with low-efficiency stoves (wood) it is high, because it counts the fuel before combustion.
- **Primary energy is non-renewable primary energy** (factor f_P,nren of the carrier). For
  biomass the fuel itself counts as renewable, so primary energy can be lower than delivered
  energy - it is for every wood-heated building, and for no fossil, electric or
  district-heated one.
- **Design-phase vs. existing certificates.** New buildings are certified at the design stage,
  under standard assumptions and before anyone uses them; existing buildings are certified
  after an energy audit. 36% of the quality-controlled records, and 95% of those built from
  2010 on, are design-phase certificates. The two kinds are analysed separately throughout.
- **Three regulations,** chosen by the issue date: Наредба РД-16-1058/2009 (until 06.03.2016;
  class relative to a reference building), Е-РД-04-2/2016 (07.03.2016-17.11.2022; fixed class
  limits per building type, scale AA-G) and РД-02-20-3/2022 (from 18.11.2022; scale A-G). The
  primary-energy factors also changed (e.g. electricity 3.0 in 2016, 2.3 in 2022).
- **0 often means "not recorded":** year built 0, heated volume 0 and footprint 0 are treated
  as missing. A footprint of 0 occurs almost only for design-phase certificates.
- **No heating-fuel column.** The main carrier is estimated from the CO₂ intensity and the
  primary/delivered ratio (`estimated_main_carrier`); it is "unknown" for 45% of the records
  (mixed carriers).
- **Not every row is a building:** about 1,450 rows are street or outdoor lighting
  (type "Улично осветление на селище" / "Външно изкуствено осветление на зона"); they have no
  certificate number and are removed in step 01 (the duplicate removal keeps only one of the
  rows without a number; see the technical report, §7).
- **Certificate numbers are not unique.** 584 numbers occur for more than one record, often for
  different buildings. Only the most recent record per number is kept, which also removes distinct
  buildings; the effect on the results is negligible (see [decision_log.md](decision_log.md)).

## Geographic files

Used to give every record a climate zone and heating degree-days (`src/epc/climate.py`).

- **`Data/bg_climate_zones_7801.gpkg`**: the 9 climate zones of Bulgaria (column `climate_z`,
  22 polygons, EPSG:7801 BGS2005 / CCS2005). Digitised at GATE Institute from the
  climate-zone map of Наредба № РД-02-20-3 от 9.11.2022 г.; the degree-days of each zone are in
  Table 2 of the same regulation. 13 of the polygons have no zone value; they are slivers of
  about 0 km² left by the digitisation.
- **`Data/SU_BG_NSI_NM_2025_1.gpkg`**: locations of the 5,256 settlements of Bulgaria (points,
  EPSG:4326, version v2025.1, classification of 19.12.2025), with their official name, type
  (town / village / monastery), EKATTE code and municipality. Attributes are described in
  `Data/SU_BG_NSI_NM_2025_Description.txt`. Source: National Statistical Institute (НСИ,
  https://www.nsi.bg/nrnm/pages/za-nrnm); free use provided the source is cited.

## The cleaned register: `Output/01_cleaned_epc.xlsx`

Written by step 01. From the 23,916 rows, 1,479 of the 1,480 rows without a certificate number (mostly street
lighting) and the older duplicates of re-issued certificates (597) are removed, which leaves **21,840 records**; **19,031 (87.1%)** pass every quality check (`quality_ok`).

| Sheet | Content |
|---|---|
| `all_records` | the 21,840 records with every column below |
| `ml_ready` | the 19,031 `quality_ok` records, a selection of columns (without `epc_number`), same order as in `all_records` |
| `summary` | counts and distributions of the run |
| `per_category` | counts and quality per building type |

### Columns added by the cleaning

| Column | Meaning |
|---|---|
| `building_type` | harmonised type (12 types, e.g. "Residential - Multi-family", "Administrative") |
| `building_type_detailed` | finer split of some types (not used by the models) |
| `type_corrected_by_name` | registered as residential, but the name identifies an office, bank, hotel or shop: the type was changed to Administrative (84 records). A marker, not a quality flag: the record stays in `quality_ok` |
| `has_individual_scale` | class rated on an individual, building-specific scale |
| `regulation_period` | `pre_2016` / `reg_2016` / `reg_2022`, from the issue date |
| `class_expected`, `class_validation_note` | class implied by the primary energy and the regulation's thresholds |
| `co2_intensity_kgkwh` | CO₂ per kWh delivered (identifies the fuel mix); above 1.0 kg/kWh it is impossible and set to missing (871 records, marked in `co2_intensity_implausible`) |
| `efficiency_ratio` | delivered / primary energy |
| `carrier_from_eff`, `carrier_from_co2`, `estimated_main_carrier`, `carrier_signals_agree` | estimated main energy carrier from the two signals, and whether they agree |
| `heated_area_ratio`, `compactness`, `n_floors_est` | heated area / GFA, heated area / heated volume, GFA / footprint (rounded) |
| `decade`, `building_age`, `is_new`, `has_cooling` | construction decade, age, design-phase certificate, cooled volume > 0 |
| `flag_*` | one column per quality check (below) |
| `n_quality_flags`, `quality_ok` | number of failed checks; `quality_ok` = no failed check |

### Quality checks (`flag_*` columns)

Counts in the current cleaned register (21,840 records); a record can fail several checks.

| Flag | Records | Meaning |
|---|---:|---|
| `flag_heated_gt_gfa` | 1,040 | heated area larger than the gross floor area |
| `flag_class_mismatch` | 813 | stated class differs from the class implied by the primary energy and the regulation's thresholds (2016 and 2022 regulations only) |
| `flag_storey_height` | 316 | heated volume / heated area outside 2-10 m |
| `flag_building_type_notmapped` | 311 | building type could not be harmonised |
| `flag_ep_primary_zero` | 140 | primary energy = 0 |
| `flag_missing_heated_area` | 134 | heated area 0 while GFA > 0 |
| `flag_ep_delivered_zero`, `flag_missing_ep_delivered` | 117 | delivered energy missing or 0 |
| `flag_ep_after_ecm_negative` | 76 | negative delivered energy after the measures |
| `flag_gfa_lt_footprint` | 64 | GFA smaller than the footprint |
| `flag_missing_both_areas` | 45 | heated area and GFA both missing |
| `flag_cooling_gt_heated_vol` | 44 | cooled volume larger than heated volume |
| `flag_ep_delivered_extreme` | 31 | delivered energy < 0 or > 2,000 kWh/m²/yr, every carrier (24 of the 31 are wood-heated) |
| `flag_ep_primary_extreme` | 8 | primary energy < 0 or > 5,000 kWh/m²/yr |
| `flag_ep_delivered_near_zero` | 5 | delivered energy between 0 and 1 kWh/m²/yr |
| `flag_floors_extreme` | 16 | GFA / footprint > 50 (implied number of floors) |
| `flag_year_before_1850` | 10 | built before 1850 |
| `flag_volume_extreme` | 4 | heated volume > 1,000,000 m³ |
| `flag_is_non_building` | 1 | not a building (e.g. street lighting) |

Every `flag_*` column excludes the record from `quality_ok`; markers that should not exclude a
record (`type_corrected_by_name`, `has_individual_scale`, `co2_intensity_implausible`) are deliberately not named `flag_*`.

## Files produced by the pipeline (`Output/`)

| File | Step | Content |
|---|---|---|
| `01_cleaned_epc.xlsx` | 01 | the cleaned register (above) |
| `national/02_register_climate.xlsx` | 02 | the 21,840 records with `record_id` and their climate: `settlement_ekatte`, `settlement_match`, `settlement_type`, `settlement_lon` / `settlement_lat`, `climate_zone`, `hdd19`, `hdd_source` |
| `national/02_climate_assignment.xlsx` | 02 | tables of the climate-assignment check |
| `national/pool_national_cleaned.xlsx` | 02 | the training data (sheet `training_pool`): the 18,989 quality-controlled records with a climate |
| `national/Results_prediction/_runs/*.csv` | 03 | one file per run (target, pool, feature set, model, seed): per building `record_id`, type, municipality, city, climate zone, settlement type, `is_new`, `actual`, `pred` |
| `national/Results_prediction/_params/*.json` | 03 | tuned hyperparameters of each run |
| `national/Results_prediction/scores_summary.csv` | 03 | R², RMSE, MAE, MAPE, MdAPE: mean and SD over the seeds, per target × pool × feature set × model × evaluation set × segment |
| `national/Results_prediction/scores_by_seed.csv` | 03 | the same per seed |
| `national/Results_prediction/permutation_importance.csv` | 04 | importance of every feature, both feature sets and targets |
| `national/Results_prediction/permutation_importance_grouped.csv`, `_year_by_certificate.csv` | 04 | importance of feature groups; importance of the construction year within in-use and within design-phase buildings |
| `national/Results_prediction/class_primary_target_{summary,by_seed,by_class,worst_share,naive_baseline}.csv` | 05 | EPC class and worst performers from the predicted primary energy (RF) |
| `national/Results_prediction/class_worst_baselines.csv` | 05 | worst performers found by the no-model rankings (construction year; type × era median) |
| `national/figures/*.pdf` | 06 | figures of the paper |

The file formats are described in [technical_report.md](technical_report.md) §2.
