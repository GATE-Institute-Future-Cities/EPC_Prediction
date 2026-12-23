"""Features, imputation, models and cross-validation for predicting energy intensity.

Module of the epc package (imported by the pipeline steps; it does nothing when run on its own).

Main pieces
-----------
- impute_pool()                       fill missing inputs on a whole training pool
- create_*_features()                 the two feature sets (see FEATURE_SET_BUILDERS)
- MODEL_SPECS                         models and their hyperparameter search spaces
- cross_validated_evaluate()          5-fold out-of-fold evaluation of one model on one pool:
                                      every building gets exactly one prediction from a model
                                      that did not see it

Feature sets
------------
  Deployable       footprint, GFA, building type, construction year
                   (known for buildings without an EPC: cadastre + NSI) + climate (7 features)
  EPC_based        fields of the energy performance certificate + climate (16 features)
  climate          = heating degree-days at 19 C, climate zone, settlement type (town /
                     village / other), from epc.climate; known for every building from its address

Hyperparameters
---------------
For each (pool, feature set, model, seed) a randomised search (internal 3-fold CV, scored by
R2) picks the hyperparameters once on the whole pool; the chosen settings are then frozen and
a fresh model is trained in each of the 5 folds. The search therefore sees all buildings, a
small selection effect that full nested cross-validation would remove at ~5x the cost.
"""
import warnings

import numpy as np
import pandas as pd
import xgboost as xgb
from scipy import stats
from sklearn.base import clone
from sklearn.ensemble import RandomForestRegressor
from sklearn.metrics import mean_absolute_error, r2_score
from sklearn.model_selection import KFold, RandomizedSearchCV
from sklearn.neural_network import MLPRegressor
from sklearn.preprocessing import LabelEncoder, StandardScaler

warnings.filterwarnings("ignore")

STORY_HEIGHT_FALLBACK = 2.53   # m, used when a building type has no storey height to borrow


# ---------------------------------------------------------------------------------------------
# Helpers and imputation
# ---------------------------------------------------------------------------------------------

def convert_european_numbers(value):
    """Return a number as float; strings with a decimal comma ("12,5") are converted too.
    Anything that is not a number becomes NaN."""
    if pd.isna(value):
        return np.nan
    if isinstance(value, (int, float)):
        return float(value)
    if isinstance(value, str):
        try:
            return float(value.replace(",", "."))
        except ValueError:
            return np.nan
    return np.nan


def fillna_by_building_type(values, building_type):
    """Fill missing values with the median of the building's own type (pooled median if the
    type has no value at all). A pooled median would mis-impute the smaller types, because the
    variables differ strongly between types (e.g. construction year of single-family houses)."""
    pooled_median = values.median()
    median_by_type = values.groupby(building_type).median()
    filled = values.copy()
    missing = filled.isna()
    filled.loc[missing] = building_type[missing].map(median_by_type).fillna(pooled_median)
    return filled


# Raw input columns filled by impute_pool().
POOL_IMPUTE_COLUMNS = ["heated_area_m2", "gfa_m2", "footprint_m2", "year_built",
                       "co2_intensity_kgkwh", "n_floors_est"]


def impute_pool(df):
    """Fill the missing input values of a whole training pool, once, before cross-validation.

    Uses input columns only, never the target, so no information about the energy leaks into
    the features; it corresponds to deployment, where the inputs of the whole stock are known.
    - each column of POOL_IMPUTE_COLUMNS -> median of the building's type;
    - footprint 0 is treated as missing: it is a register gap that occurs almost only for
      design-phase certificates, so left as 0 it would reveal the certificate type;
    - heated volume -> heated area x median storey height of the type.
    Returns a copy of df."""
    df = df.copy()
    for col in POOL_IMPUTE_COLUMNS:
        if col not in df.columns:
            continue
        values = df[col].apply(convert_european_numbers)
        if col == "footprint_m2":
            values = values.where(values > 0)
        df[col] = fillna_by_building_type(values, df["building_type"])
    if "heated_vol_m3" in df.columns and "heated_area_m2" in df.columns:
        df["heated_vol_m3"] = fillna_by_building_type(estimate_heated_volume(df), df["building_type"])
    return df


def estimate_heated_volume(df):
    """Heated volume, with missing values estimated as heated area x the median storey height
    (heated volume / heated area) of the building's type."""
    area = df["heated_area_m2"].apply(convert_european_numbers)
    vol = df["heated_vol_m3"].apply(convert_european_numbers)

    valid = (area > 0) & (vol > 0)
    story_h_by_type = (vol[valid] / area[valid]).groupby(df.loc[valid, "building_type"]).median()

    vol_filled = vol.copy()
    missing = vol_filled.isna() & area.notna()
    ratio = df.loc[missing, "building_type"].map(story_h_by_type).fillna(STORY_HEIGHT_FALLBACK)
    vol_filled.loc[missing] = area[missing] * ratio
    return vol_filled


def prepare_target_data(df, target_column):
    """Keep the rows with a positive target and decide whether to model it on a log scale.

    Returns (df_clean, target, target_transformed, use_log_target). The target is modelled as
    log(1 + y) when its skewness exceeds 1 in absolute value (energy intensity is right-skewed);
    predictions are transformed back before any metric is computed."""
    target = df[target_column].apply(convert_european_numbers)
    valid_idx = target.notna() & (target > 0)
    target_cleaned = target[valid_idx]
    df_cleaned = df[valid_idx].copy()

    use_log_target = abs(stats.skew(target_cleaned)) > 1
    target_transformed = np.log1p(target_cleaned) if use_log_target else target_cleaned.copy()
    return df_cleaned, target_cleaned, target_transformed, use_log_target


# ---------------------------------------------------------------------------------------------
# Feature sets
# ---------------------------------------------------------------------------------------------
# Note: the order of the columns matters for reproducibility (RF and XGB sample columns by
# position), so do not reorder them. Missing values are already filled by impute_pool; the
# fills below only matter if a builder is called on a pool that was not imputed.

def _number(series):
    return series.apply(convert_european_numbers)


def _replace_inf(features, fill):
    """Replace infinite values in the numeric columns and fill what is missing with `fill`."""
    for col in features.select_dtypes(include=[np.number]).columns:
        features[col] = fill(features[col].replace([np.inf, -np.inf], np.nan))
    return features


CLIMATE_FEATURES = ["hdd19", "climate_zone", "settlement_type"]


def add_climate_features(features, df):
    """Append the climate columns (CLIMATE_FEATURES, from epc.climate), last, so the other
    columns keep their positions."""
    features = features.copy()
    features["hdd19"] = df["hdd19"].astype(float)
    features["climate_zone"] = df["climate_zone"].astype(float)
    features["settlement_type"] = df["settlement_type"].fillna("unknown")
    return features


def create_epc_based_features(df):
    """EPC_based: fields of the energy performance certificate (13 columns) + climate.

    heated area, GFA, heated volume, construction year, building type, heated area / GFA,
    heated area / heated volume (~ 1 / storey height), CO2 intensity, certificate type
    (design-phase 1 / existing 0), estimated main carrier, estimated number of storeys
    (GFA / footprint), cooled volume, regulation period."""
    bt = df["building_type"]
    f = pd.DataFrame(index=df.index)
    f["area_heated"] = fillna_by_building_type(_number(df["heated_area_m2"]), bt)
    f["area_total"] = fillna_by_building_type(_number(df["gfa_m2"]), bt)
    f["volume_heated"] = fillna_by_building_type(estimate_heated_volume(df), bt)
    f["construction_year"] = fillna_by_building_type(_number(df["year_built"]), bt)
    f["building_category"] = bt.fillna("Other")
    # Ratios are given explicitly: tree models split on one variable at a time and cannot
    # form them from the separate inputs.
    f["heating_efficiency_ratio"] = f["area_heated"] / (f["area_total"] + 1)    # heated area / GFA
    f["area_to_volume_ratio"] = f["area_heated"] / (f["volume_heated"] + 1)     # ~ 1 / storey height
    f = _replace_inf(f, lambda s: s.fillna(s.median()))

    # CO2 per kWh delivered: in practice identifies the heating fuel.
    f["co2_intensity_kgkwh"] = fillna_by_building_type(_number(df["co2_intensity_kgkwh"]), bt)
    f["is_new"] = df["is_new"].astype(int)
    f["estimated_main_carrier"] = df["estimated_main_carrier"].fillna("unknown")
    f["n_floors_est"] = fillna_by_building_type(_number(df["n_floors_est"]), bt)
    f["cooling_vol_m3"] = _number(df["cooling_vol_m3"]).fillna(0)
    # Regulation the certificate was calculated under (from the issue date): pre_2016 / reg_2016 / reg_2022.
    f["regulation_period"] = df["regulation_period"].fillna("unknown")
    return add_climate_features(f, df)


def create_deployable_features(df):
    """Deployable: footprint, GFA, construction year, building type (4 columns) + climate.
    Known for buildings without a certificate (cadastre + NSI)."""
    bt = df["building_type"]
    f = pd.DataFrame(index=df.index)
    # Footprint 0 is a register gap (design-phase certificates), not a real value: see impute_pool.
    f["footprint_m2"] = _number(df["footprint_m2"]).where(lambda v: v > 0)
    f["gfa_m2"] = _number(df["gfa_m2"])
    f["construction_year"] = _number(df["year_built"])
    for col in ["footprint_m2", "gfa_m2", "construction_year"]:
        f[col] = fillna_by_building_type(f[col], bt)
    f["building_category"] = bt.fillna("Other")
    f = _replace_inf(f, lambda s: fillna_by_building_type(s, bt))
    return add_climate_features(f, df)


# Name -> builder(df).
FEATURE_SET_BUILDERS = {
    "Deployable": create_deployable_features,
    "EPC_based": create_epc_based_features,
}


# ---------------------------------------------------------------------------------------------
# Models
# ---------------------------------------------------------------------------------------------
# estimator: model with fixed settings; param_grid: values tried by the randomised search;
# n_iter: number of random combinations tried; needs_scaling: standardise inputs (MLP only).

MODEL_SPECS = {
    "RF": dict(
        estimator=lambda: RandomForestRegressor(random_state=42, n_jobs=-1),
        param_grid={
            "n_estimators": [200, 300, 500],
            "max_depth": [15, 20, None],
            "min_samples_split": [2, 5, 10],
            "max_features": ["sqrt", "log2", None],
        },
        n_iter=20,
        needs_scaling=False,
    ),
    "XGB": dict(
        estimator=lambda: xgb.XGBRegressor(random_state=42, n_jobs=-1, verbosity=0),
        param_grid={
            "n_estimators": [200, 300, 500],
            "max_depth": [4, 6, 8],
            "learning_rate": [0.05, 0.1, 0.15],
            "subsample": [0.8, 0.9, 1.0],
            "colsample_bytree": [0.8, 0.9, 1.0],
        },
        n_iter=20,
        needs_scaling=False,
    ),
    "MLP": dict(
        # early_stopping: 20% of the training data is held out; training stops when the score on
        # it has not improved for 10 iterations (at most 500).
        estimator=lambda: MLPRegressor(max_iter=500, random_state=42, early_stopping=True, validation_fraction=0.2),
        param_grid={
            "hidden_layer_sizes": [(100, 50), (150, 100, 50), (200, 100, 50)],
            "alpha": [0.01, 0.1, 0.5],
            "learning_rate_init": [0.001, 0.01, 0.05],
        },
        n_iter=15,
        needs_scaling=True,
    ),
}


# Size variables log-transformed for the MLP (log(1 + x)) before standardisation. They are very
# right-skewed: a few huge buildings (e.g. a shopping mall with 650,000 m3 heated and cooled
# volume, ~27 standard deviations above the mean) make the network extrapolate to absurd
# predictions. Tree models are unaffected by this transformation and do not use it.
MLP_LOG_FEATURES = ["area_heated", "area_total", "volume_heated", "cooling_vol_m3", "n_floors_est",
                    "footprint_m2", "gfa_m2"]


def _model_input(X, spec):
    """Numeric matrix given to a model: as is for the tree models; for the MLP, size variables
    log-transformed (MLP_LOG_FEATURES) and every column standardised (on the whole pool)."""
    if not spec["needs_scaling"]:
        return X.to_numpy()
    X = X.copy()
    for col in [c for c in MLP_LOG_FEATURES if c in X.columns]:
        X[col] = np.log1p(X[col].clip(lower=0))
    return StandardScaler().fit_transform(X)


def _encode_and_impute(X):
    """Turn text categories into numbers (label encoding), replace infinite values, and fill
    any value still missing with the column median. Inputs only, never the target."""
    X_clean = X.copy()
    for col in X_clean.select_dtypes(include=["object"]).columns:
        X_clean[col] = LabelEncoder().fit_transform(X_clean[col].astype(str))
    X_clean = X_clean.replace([np.inf, -np.inf], np.nan)
    return X_clean.fillna(X_clean.median(numeric_only=True))


# ---------------------------------------------------------------------------------------------
# Cross-validation
# ---------------------------------------------------------------------------------------------

def cross_validated_evaluate(model_name, df_clean, builder, target_transformed, use_log_target,
                             n_splits=5, random_state=42, best_params=None):
    """Out-of-fold evaluation of one model and one feature set on one training pool.

    Steps:
    1. impute the whole pool (impute_pool), build the features, encode them (and, for the MLP,
       log-transform the size variables and standardise everything) - inputs only, never the
       target;
    2. randomised hyperparameter search on the whole pool; the best settings are frozen;
    3. 5 folds: in each, a fresh model with the frozen settings is trained on 4/5 of the pool
       and predicts the remaining 1/5.
    `random_state` (the seed) sets both the fold split and the hyperparameter sample.
    `best_params`: settings saved by an earlier run; when given, step 2 is skipped.

    Returns a dict with the chosen hyperparameters, fold-level R2 / MAE and `oof_pred`: one
    prediction per row of df_clean, in the modelling scale (log if use_log_target)."""
    spec = MODEL_SPECS[model_name]
    y_arr = np.asarray(target_transformed, dtype=float)
    df_clean = impute_pool(df_clean)
    n = len(df_clean)

    X = _encode_and_impute(builder(df_clean))
    n_features = X.shape[1]
    X_arr = _model_input(X, spec)

    # Hyperparameter search on the whole pool.
    if best_params is None:
        search = RandomizedSearchCV(spec["estimator"](), spec["param_grid"], n_iter=spec["n_iter"], cv=3,
                                    scoring="r2", random_state=random_state, n_jobs=-1)
        search.fit(X_arr, y_arr)
        best_params = search.best_params_

    # Out-of-fold predictions with the frozen settings.
    k = max(2, min(n_splits, n))
    kf = KFold(n_splits=k, shuffle=True, random_state=random_state)
    oof_pred = np.full(n, np.nan)
    fold_r2, fold_mae = [], []

    for train_idx, test_idx in kf.split(df_clean):
        y_train, y_test = y_arr[train_idx], y_arr[test_idx]
        est = clone(spec["estimator"]())
        est.set_params(**best_params)
        est.fit(X_arr[train_idx], y_train)
        pred = est.predict(X_arr[test_idx])
        oof_pred[test_idx] = pred

        y_test_o, pred_o = (np.expm1(y_test), np.expm1(pred)) if use_log_target else (y_test, pred)
        fold_r2.append(r2_score(y_test_o, pred_o))
        fold_mae.append(mean_absolute_error(y_test_o, pred_o))

    return {
        "best_params": best_params,
        "n_splits": k,
        "n_features": n_features,
        "r2_mean": float(np.mean(fold_r2)),
        "r2_std": float(np.std(fold_r2)),
        "mae_mean": float(np.mean(fold_mae)),
        "mae_std": float(np.std(fold_mae)),
        "oof_pred": oof_pred,
    }
