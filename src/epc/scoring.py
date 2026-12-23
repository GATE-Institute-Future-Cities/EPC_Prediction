"""Train the prediction models and score them.

A run = (target, pool, feature set, model, seed). Each run is a 5-fold out-of-fold
cross-validation (epc.prediction.cross_validated_evaluate): every building gets one prediction
from a model that did not see it. The predictions are saved, one file per run, and every metric
is recomputed from those files.

Runs (RUN_GROUPS), each with Deployable / EPC_based x XGB / RF / MLP x seeds 42-46:
  delivered  delivered energy
  primary    non-renewable primary energy

Evaluation: the 18,989 quality-controlled records with a climate, overall and by segment
(building type, climate zone, municipality, settlement type, certificate type is_new).
Metrics (kWh/m2/yr, raw energy): R2, RMSE, MAE, MAPE, median absolute percentage error, and the
mean and SD of the actual values.

Inputs : Output/national/pool_national_cleaned.xlsx (pipeline step 02)
Outputs: Output/national/Results_prediction/_runs/<run>.csv   predictions, one file per run
         Output/national/Results_prediction/_params/<run>.json tuned hyperparameters, one per run
         Output/national/Results_prediction/scores_by_seed.csv   metrics per run and segment
         Output/national/Results_prediction/scores_summary.csv   mean +- SD over the seeds
Run with pipeline/03_train_and_score.py; runs already saved are skipped. A rerun reuses the saved
hyperparameters (no search) unless retune=True.
"""
import json
import time

import numpy as np
import pandas as pd
from sklearn.metrics import mean_absolute_error, r2_score

from epc.config import (
    MODELS, N_FOLDS, PAPER_FEATURE_SETS, PARAMS_DIR, RESULTS_DIR, RUNS_DIR, SEEDS, SELECTED_POOL, TARGETS, pool_path,
)
from epc.prediction import (
    FEATURE_SET_BUILDERS, cross_validated_evaluate, prepare_target_data,
)

MIN_N = 5   # minimum buildings in a segment to compute its metrics

# Group -> list of (target, pools, feature sets, models).
RUN_GROUPS = {
    t: [(t, [SELECTED_POOL], list(PAPER_FEATURE_SETS), MODELS)] for t in TARGETS
}

# Evaluation set -> (pool whose records define it, segment columns).
EVAL_SETS = {
    "national": (SELECTED_POOL, ["building_type", "climate_zone", "municipality", "settlement_type", "is_new"]),
}
SAVED_COLUMNS = ["record_id", "building_type", "municipality", "city", "climate_zone", "settlement_type", "is_new"]


def load_pool(pool, target):
    """Read a training pool and prepare the target (rows with a positive target; log scale if
    skewed; see epc.prediction.prepare_target_data)."""
    df = pd.read_excel(pool_path(pool), sheet_name="training_pool")
    return prepare_target_data(df, TARGETS[target])


def run_file(target, pool, feature_set, model, seed):
    return RUNS_DIR / f"{target}__{pool}__{feature_set}__{model}__seed{seed}.csv"


def params_file(run):
    return PARAMS_DIR / f"{run.stem}.json"


def load_params(path):
    """Saved hyperparameters (lists back to tuples, e.g. the MLP hidden_layer_sizes)."""
    params = json.loads(path.read_text())
    return {k: tuple(v) if isinstance(v, list) else v for k, v in params.items()}


def run_one(loaded, feature_set, model, seed, best_params=None):
    """One cross-validation run; one row per building with its actual and predicted energy
    (kWh/m2/yr, back-transformed from the log scale if needed), and the hyperparameters used."""
    dfc, target, target_transformed, use_log = loaded
    res = cross_validated_evaluate(
        model, dfc, FEATURE_SET_BUILDERS[feature_set], target_transformed, use_log,
        n_splits=N_FOLDS, random_state=seed, best_params=best_params)
    oof = res["oof_pred"]
    out = dfc[SAVED_COLUMNS].reset_index(drop=True).copy()
    out["actual"] = np.asarray(target, dtype=float)
    out["pred"] = np.asarray(np.expm1(oof) if use_log else oof, dtype=float)
    return out, res["best_params"]


def metrics(sub):
    """Metrics of a group of buildings (raw energy, kWh/m2/yr)."""
    a, p = sub["actual"].to_numpy(), sub["pred"].to_numpy()
    out = {"n": len(sub), "mean_actual": a.mean() if len(a) else np.nan,
           "sd_actual": a.std(ddof=1) if len(a) > 1 else np.nan}
    if len(sub) < MIN_N:
        return {**out, "r2": np.nan, "rmse": np.nan, "mae": np.nan, "mape": np.nan, "median_ape": np.nan}
    ape = np.abs(p - a) / a
    return {**out, "r2": r2_score(a, p), "rmse": float(np.sqrt(np.mean((p - a) ** 2))),
            "mae": mean_absolute_error(a, p), "mape": float(ape.mean()), "median_ape": float(np.median(ape))}


def eval_records(target):
    """Evaluation set -> record_ids (records of the defining pool with a valid target)."""
    return {name: set(load_pool(pool, target)[0]["record_id"]) for name, (pool, _) in EVAL_SETS.items()}


def segment_rows(frame, eval_ids):
    """Metrics of one run on every evaluation set it covers (all its records must be in the
    pool), overall and per segment."""
    rows = []
    for name, ids in eval_ids.items():
        base = frame[frame["record_id"].isin(ids)]
        if len(base) < len(ids):   # the pool does not contain the whole evaluation set
            continue
        rows.append({"eval_set": name, "grouping": "ALL", "segment": "ALL", **metrics(base)})
        for col in EVAL_SETS[name][1]:
            for val, sub in base.groupby(col):
                rows.append({"eval_set": name, "grouping": col, "segment": str(val), **metrics(sub)})
    return rows


def summarize():
    """Recompute all metrics from the saved runs; write scores_by_seed.csv and
    scores_summary.csv (mean and SD over the seeds)."""
    eval_ids = {t: eval_records(t) for t in TARGETS}
    long = []
    files = sorted(f for f in (run_file(*run) for run in planned_runs(RUN_GROUPS, SEEDS)) if f.exists())
    for f in files:
        target, pool, fs, model, seed = f.stem.split("__")
        frame = pd.read_csv(f)
        for r in segment_rows(frame, eval_ids[target]):
            long.append({"target": target, "pool": pool, "feature_set": fs, "model": model,
                         "seed": int(seed.replace("seed", "")), **r})
    long = pd.DataFrame(long)
    long.to_csv(RESULTS_DIR / "scores_by_seed.csv", index=False)

    keys = ["target", "eval_set", "pool", "feature_set", "model", "grouping", "segment"]
    mcols = ["r2", "rmse", "mae", "mape", "median_ape"]
    agg = long.groupby(keys)[mcols].agg(["mean", "std"])
    agg.columns = [f"{m}_{s}" for m, s in agg.columns]
    agg = agg.join(long.groupby(keys)[["n", "mean_actual", "sd_actual"]].first())
    agg["n_seeds"] = long.groupby(keys)["seed"].nunique()
    agg = agg.reset_index().round(4)
    agg.to_csv(RESULTS_DIR / "scores_summary.csv", index=False)
    print(f"Written: scores_by_seed.csv ({len(long)} rows), scores_summary.csv\n")
    show = agg[agg["grouping"] == "ALL"][["target", "eval_set", "pool", "feature_set", "model", "n",
                                          "n_seeds", "r2_mean", "r2_std", "rmse_mean", "mae_mean", "median_ape_mean"]]
    print(show.to_string(index=False))


def planned_runs(groups, seeds):
    """(target, pool, feature set, model, seed) of the chosen RUN_GROUPS, without repeats."""
    runs = []
    for g in groups:
        for target, pools, fsets, models in RUN_GROUPS[g]:
            for pool in pools:
                for fs in fsets:
                    for model in models:
                        for seed in seeds:
                            runs.append((target, pool, fs, model, seed))
    return list(dict.fromkeys(runs))


def run_scoring(groups=tuple(RUN_GROUPS), seeds=SEEDS, summarize_only=False, retune=False):
    """Run every planned run not yet saved (pools loaded once), then recompute all metrics.
    Saved hyperparameters are reused unless retune=True."""
    RUNS_DIR.mkdir(parents=True, exist_ok=True)
    PARAMS_DIR.mkdir(parents=True, exist_ok=True)
    if not summarize_only:
        loaded = {}
        for target, pool, fs, model, seed in planned_runs(groups, seeds):
            out = run_file(target, pool, fs, model, seed)
            if out.exists():
                continue
            if (pool, target) not in loaded:
                loaded[(pool, target)] = load_pool(pool, target)
            t0 = time.time()
            pfile = params_file(out)
            saved = load_params(pfile) if pfile.exists() and not retune else None
            frame, params = run_one(loaded[(pool, target)], fs, model, seed, saved)
            frame.to_csv(out, index=False)
            pfile.write_text(json.dumps(params, default=lambda o: o.item(), indent=1))
            print(f"{out.stem}: R2 (own pool) = {r2_score(frame['actual'], frame['pred']):.3f}  "
                  f"({time.time() - t0:.0f}s{', saved settings' if saved else ''})", flush=True)
    summarize()
