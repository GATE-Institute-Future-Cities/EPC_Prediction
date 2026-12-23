"""Permutation feature importance of the two feature sets.

A Random Forest is trained on 80% of a training pool and evaluated on the other 20%. For each
feature, its values are shuffled among the test buildings (15 times) and the drop in R2 is
recorded: the larger the drop, the more the model relies on that feature. Only the test data
are shuffled; the model is never retrained. Preprocessing is the same as in the main runs
(epc.prediction: imputation and encoding on the whole pool).

With the same fitted model, two further measures:
- grouped importance: the columns of a group (FEATURE_GROUPS, features describing the same
  thing, e.g. heated area, GFA and heated volume) are shuffled together, with the same order of
  buildings. Correlated features share their information, so shuffling one at a time
  understates what they carry together.
- construction year by certificate type: the year is shuffled within the in-use and within the
  design-phase test buildings separately, and the drop in R2 is measured within each. The year
  is strongly linked to the certificate type (almost every recent building is a design-phase
  certificate); if its importance is much lower among in-use buildings, much of it comes from
  telling design-phase from in-use certificates.

Note: the R2 drop is measured on the modelling scale (log of the energy intensity), with a Random
Forest with fixed settings (300 trees, depth 15), on one 80/20 split of the whole pool.

Computed for both targets (delivered and non-renewable primary energy).

Input : Output/national/pool_<SELECTED_POOL>.xlsx (national_cleaned)
Output: Output/national/Results_prediction/permutation_importance.csv (single features),
        permutation_importance_grouped.csv, permutation_importance_year_by_certificate.csv
Run with pipeline/04_feature_importance.py.
"""
import numpy as np
import pandas as pd
from sklearn.ensemble import RandomForestRegressor
from sklearn.inspection import permutation_importance
from sklearn.metrics import mean_absolute_error, r2_score
from sklearn.model_selection import train_test_split

from epc.config import RESULTS_DIR, SELECTED_POOL, TARGETS, pool_path
from epc.prediction import (
    _encode_and_impute, create_deployable_features, create_epc_based_features, impute_pool,
    prepare_target_data,
)

N_REPEATS = 15

# Features describing the same thing, shuffled together. Cooled volume is its own group: it is
# filled for 7% of the records only (mostly commercial, administrative, hospitality) and then
# almost equals the heated volume, so it mainly tells whether the building is cooled.
CLIMATE = ["hdd19", "climate_zone", "settlement_type"]
FEATURE_GROUPS = {
    "EPC_based": {
        "Size": ["area_heated", "area_total", "volume_heated"],
        "Shape": ["heating_efficiency_ratio", "area_to_volume_ratio", "n_floors_est"],
        "Fuel": ["co2_intensity_kgkwh", "estimated_main_carrier"],
        "Certificate": ["is_new", "regulation_period"],
        "Cooling": ["cooling_vol_m3"],
        "Construction year": ["construction_year"],
        "Building type": ["building_category"],
        "Climate": CLIMATE,
    },
    "Deployable": {
        "Size": ["footprint_m2", "gfa_m2"],
        "Construction year": ["construction_year"],
        "Building type": ["building_category"],
        "Climate": CLIMATE,
    },
}


def _features_split(df_clean, feature_builder, train_index, test_index):
    """Feature matrices of the training and test rows (encoding on the whole pool, inputs only)."""
    X_all = _encode_and_impute(feature_builder(df_clean))
    return X_all.loc[train_index], X_all.loc[test_index]


def _random_forest():
    return RandomForestRegressor(n_estimators=300, max_depth=15, min_samples_split=5, random_state=42, n_jobs=-1)


def shuffled_drop(model, X, y, columns, seed=42):
    """Drop in R2 when `columns` are shuffled together (same order of rows for all of them),
    N_REPEATS times. Returns (mean, std)."""
    rng = np.random.default_rng(seed)
    base = r2_score(y, model.predict(X))
    drops = []
    for _ in range(N_REPEATS):
        Xp = X.copy()
        Xp[columns] = X[columns].to_numpy()[rng.permutation(len(X))]
        drops.append(base - r2_score(y, model.predict(Xp)))
    return float(np.mean(drops)), float(np.std(drops))


def fit_and_get_importance(df, feature_builder, label, target_column=TARGETS["delivered"], groups=None):
    """Permutation importance on a 20% test split of `df`, single features and (with `groups`)
    feature groups and the construction year by certificate type.
    Returns (single, grouped, year_by_certificate) tables; the last two are None without groups."""
    df_clean, _, target_transformed, use_log_target = prepare_target_data(df, target_column)
    df_clean = impute_pool(df_clean)
    df_train, df_test, y_train, y_test = train_test_split(df_clean, target_transformed, test_size=0.2, random_state=42)
    X_train, X_test = _features_split(df_clean, feature_builder, df_train.index, df_test.index)

    model = _random_forest().fit(X_train, y_train)
    pred = model.predict(X_test)
    y_test_o, pred_o = (np.expm1(y_test), np.expm1(pred)) if use_log_target else (y_test, pred)
    print(f"\n[{label}] test R2={r2_score(y_test_o, pred_o):.3f}  MAE={mean_absolute_error(y_test_o, pred_o):.2f}")

    perm = permutation_importance(model, X_test, y_test, n_repeats=N_REPEATS, random_state=42, n_jobs=-1, scoring="r2")
    imp_df = pd.DataFrame({
        "feature": X_train.columns,
        "importance_mean": perm.importances_mean,
        "importance_std": perm.importances_std,
    }).sort_values("importance_mean", ascending=False)
    print(imp_df.round(4).to_string(index=False))
    if groups is None:
        return imp_df, None, None

    missing = set(X_test.columns) - {c for cols in groups.values() for c in cols}
    assert not missing, f"features without a group: {missing}"
    grouped = pd.DataFrame([{"group": g, "features": ", ".join(cols),
                             **dict(zip(["importance_mean", "importance_std"], shuffled_drop(model, X_test, y_test, cols)))}
                            for g, cols in groups.items()]).sort_values("importance_mean", ascending=False)
    print(grouped.round(4).to_string(index=False))

    is_new = df_test["is_new"].astype(bool).to_numpy()
    by_cert = []
    for subset, mask in [("all", np.ones(len(is_new), bool)), ("in-use", ~is_new), ("design-phase", is_new)]:
        Xs, ys = X_test[mask], y_test[mask]
        mean, std = shuffled_drop(model, Xs, ys, ["construction_year"])
        by_cert.append({"subset": subset, "n": int(mask.sum()), "r2_subset": r2_score(ys, model.predict(Xs)),
                        "importance_mean": mean, "importance_std": std})
    by_cert = pd.DataFrame(by_cert)
    print(by_cert.round(4).to_string(index=False))
    return imp_df, grouped, by_cert


def run_paper():
    """Importance of the two paper feature sets on SELECTED_POOL (national_cleaned), for both
    targets: single features, feature groups, and the construction year by certificate type."""
    df = pd.read_excel(pool_path(SELECTED_POOL), sheet_name="training_pool")
    tables = {"": [], "_grouped": [], "_year_by_certificate": []}
    for target in ("delivered", "primary"):
        for label, builder in [("EPC_based", create_epc_based_features), ("Deployable", create_deployable_features)]:
            results = fit_and_get_importance(df, builder, f"{target} / {label}", TARGETS[target],
                                             groups=FEATURE_GROUPS[label])
            for suffix, table in zip(tables, results):
                table.insert(0, "feature_set", label)
                table.insert(0, "scenario", SELECTED_POOL)
                table.insert(0, "target", target)
                tables[suffix].append(table)
    RESULTS_DIR.mkdir(parents=True, exist_ok=True)
    for suffix, parts in tables.items():
        out = RESULTS_DIR / f"permutation_importance{suffix}.csv"
        pd.concat(parts, ignore_index=True).to_csv(out, index=False)
        print(f"Written: {out}")
