"""EPC class (A-G) and worst-performing buildings from predicted energy, national records.

The Bulgarian EPC class is a fixed function of non-renewable primary energy, building type and
the regulation in force at the issue date (class thresholds CLASS_THRESHOLDS_2016 / _2022 in
epc.cleaning). Everything uses the primary-energy random-forest predictions of step 03 (no model
is trained here).

- Classes and worst performers from the predictions (run_primary_target): the class is read from
  the threshold table of each building's regulation.
- No-model rankings of the worst performers (run_worst_baselines), for comparison with the RF
  and with a random selection.

Evaluation: out-of-fold predictions on the national records (18,989), split into all / existing /
design-phase; for the class, only buildings whose class can be derived from the thresholds
(certificates issued under the 2016 or 2022 regulation, without an individual scale). Metrics:
exact class, within +-1 class, four bands A / B / CD / EFG (BAND4), macro F1, quadratically
weighted kappa, with a no-model reference (most frequent class per building type and regulation
period). Per true class (by_class): share predicted exactly (recall), within +-1 class, precision
of the class when predicted, and mean shift in classes (predicted - true rank; > 0 = predicted
worse than the certificate).
Worst performers (worst_share): the EPBD 2024/1275 Art. 9 groups - the worst 43% of residential
and the worst 16% of non-residential buildings by non-renewable primary energy (kWh/m2), each
ranked separately on all buildings with a known primary energy (not only class-eligible ones).
Share found = |true worst k| intersect |predicted worst k| / k, with k = share x n (same k on both
sides, so it is both recall and precision). A random selection finds on average k x k/n of the
true worst, i.e. the share itself (43% / 16%); it is not simulated. Two no-model rankings
(run_worst_baselines): by construction year (oldest first) and by the median primary energy of
the building's type x construction era, computed on all records of the pool (in-sample, so
generous to the baseline).

Input : Output/national/Results_prediction/_runs/ (step 03), Output/national/pool_national_cleaned.xlsx
Output: Output/national/Results_prediction/class_primary_target_{summary,by_seed,by_class,
        worst_share,naive_baseline}.csv and class_worst_baselines.csv
Run with pipeline/05_epc_classes.py (after step 03).
"""
import numpy as np
import pandas as pd
from sklearn.metrics import cohen_kappa_score, f1_score, r2_score

from epc.cleaning import CLASS_THRESHOLDS_2016, CLASS_THRESHOLDS_2022
from epc.config import RESULTS_DIR, RUNS_DIR, SEEDS, SELECTED_POOL, pool_path
from epc.prediction import fillna_by_building_type
from epc.scoring import eval_records, load_pool

FEATURE_SETS = ("Deployable", "EPC_based")
MODELS = ("RF",)
EVAL_SET = "national"   # records of national_cleaned with a valid target
INFO_COLUMNS = ["record_id", "regulation_period", "class_current", "has_individual_scale"]

WORST_SHARES = {"residential": 0.43, "non_residential": 0.16}   # EPBD 2024/1275 Art. 9

CLASS_ORDER = ["AA", "A", "B", "C", "D", "E", "F", "G"]   # best to worst; AA only in the 2016 scale
CLASS_RANK = {c: i for i, c in enumerate(CLASS_ORDER)}
# Four bands A / B / CD / EFG of the Irish study (Ali et al. 2021), for comparison with it.
BAND4 = {"AA": "A", "A": "A", "B": "B", "C": "CD", "D": "CD", "E": "EFG", "F": "EFG", "G": "EFG"}


# ---------------------------------------------------------------------------------------------
# Class rules and metrics
# ---------------------------------------------------------------------------------------------

def to_class(ep, building_type, regulation_period):
    """Class of a primary-energy value for a building type and regulation period, read from
    the regulation's threshold table (same rule as the cleaning pipeline's class check)."""
    if pd.isna(ep) or pd.isna(building_type):
        return np.nan
    table = CLASS_THRESHOLDS_2022 if regulation_period == "reg_2022" else CLASS_THRESHOLDS_2016
    thresholds = table.get(building_type)
    if not thresholds:
        return np.nan
    ep = max(float(ep), 0.0)
    for cls, (lo, hi) in thresholds.items():
        if lo <= ep < hi:
            return cls
    return np.nan


def class_eligible(df):
    """True for buildings whose class can be derived from fixed thresholds (2016 / 2022
    regulation, no individual scale, a stated class)."""
    return (
        df["regulation_period"].isin(["reg_2016", "reg_2022"])
        & ~df["has_individual_scale"].fillna(False).astype(bool)
        & df["class_current"].isin(CLASS_ORDER)
    )


def class_metrics(true_cls, pred_cls):
    """Exact accuracy, accuracy within +-1 class, accuracy on four bands (BAND4, as in the Irish
    study of Ali et al. 2021), macro F1 and quadratically weighted kappa."""
    t = true_cls.map(CLASS_RANK)
    p = pred_cls.map(CLASS_RANK)
    ok = t.notna() & p.notna()
    band_t, band_p = true_cls[ok].map(BAND4), pred_cls[ok].map(BAND4)
    t, p = t[ok].astype(int), p[ok].astype(int)
    return {
        "n_class": int(ok.sum()),
        "acc_exact": float((t == p).mean()),
        "acc_within1": float(((t - p).abs() <= 1).mean()),
        "acc_band4": float((band_t == band_p).mean()),
        "f1_macro": float(f1_score(t, p, average="macro")),
        "qwk": float(cohen_kappa_score(t, p, weights="quadratic")),
    }


def class_metrics_by_class(true_cls, pred_cls):
    """Per true class: n, recall (exact), within +-1 class, precision (share of the buildings
    predicted in that class that truly are) and mean shift (predicted - true rank, > 0 = worse)."""
    t = true_cls.map(CLASS_RANK)
    p = pred_cls.map(CLASS_RANK)
    ok = t.notna() & p.notna()
    t, p = t[ok].astype(int), p[ok].astype(int)
    out = []
    for cls in CLASS_ORDER:
        is_true, is_pred = t == CLASS_RANK[cls], p == CLASS_RANK[cls]
        if not is_true.any():
            continue
        out.append({
            "class": cls,
            "n_true": int(is_true.sum()),
            "n_pred": int(is_pred.sum()),
            "recall": float((p[is_true] == t[is_true]).mean()),
            "within1": float(((p[is_true] - t[is_true]).abs() <= 1).mean()),
            "precision": float((is_true & is_pred).sum() / is_pred.sum()) if is_pred.any() else np.nan,
            "shift": float((p[is_true] - t[is_true]).mean()),
        })
    return out


def worst_share(rows, true_col, pred_col):
    """Share of the true worst performers (WORST_SHARES, residential and non-residential ranked
    separately by primary energy) that are also among the predicted worst."""
    ok = rows[true_col].notna() & rows[pred_col].notna()
    rows = rows[ok]
    is_res = rows["building_type"].str.startswith("Residential")
    out = []
    for group, share in WORST_SHARES.items():
        g = rows[is_res] if group == "residential" else rows[~is_res]
        k = int(len(g) * share)
        if k == 0:
            continue
        true_top = set(g.nlargest(k, true_col)["record_id"])
        pred_top = set(g.nlargest(k, pred_col)["record_id"])
        out.append({"group": group, "share": share, "n": len(g), "k": k,
                    "found": len(true_top & pred_top) / k})
    return out


def naive_baseline(rows):
    """No-model baseline: the most frequent class of each building type x regulation period,
    taken from the evaluated buildings themselves (in-sample, so generous to the baseline). For
    acc_band4 the rule is applied to the bands: the most frequent band of each type x regulation
    period (more generous than the band of the most frequent class)."""
    elig = rows[rows["class_eligible"]].copy()
    keys = list(zip(elig["building_type"], elig["regulation_period"]))
    groups = elig.groupby(["building_type", "regulation_period"])
    mode = groups["class_current"].agg(lambda s: s.value_counts().idxmax())
    elig["class_pred"] = [mode.get(k) for k in keys]
    out = class_metrics(elig["class_current"], elig["class_pred"])
    elig["band"] = elig["class_current"].map(BAND4)
    band_mode = elig.groupby(["building_type", "regulation_period"])["band"].agg(
        lambda s: s.value_counts().idxmax())
    out["acc_band4"] = float((elig["band"] == pd.Series([band_mode.get(k) for k in keys], index=elig.index)).mean())
    return out


# ---------------------------------------------------------------------------------------------
# Shared: saved predictions of step 03, evaluation subsets, outputs
# ---------------------------------------------------------------------------------------------

def load_info():
    """Columns needed for the classes, per record of the national pool."""
    info = pd.read_excel(pool_path(SELECTED_POOL), sheet_name="training_pool", usecols=INFO_COLUMNS)
    return info.drop_duplicates("record_id")


def saved_runs(target):
    """(feature set, model, seed, predictions) of the saved step-03 runs on the national pool."""
    for fs in FEATURE_SETS:
        for model in MODELS:
            files = sorted(RUNS_DIR.glob(f"{target}__{SELECTED_POOL}__{fs}__{model}__seed*.csv"))
            if not files:
                print(f"no saved runs for {target} / {fs} / {model} (run step 03 first)")
            for f in files:
                yield fs, model, int(f.stem.split("seed")[-1]), pd.read_csv(f)


def prepare_rows(run, info):
    """Predictions of one run with the class columns; eligible = class derivable from thresholds."""
    rows = run.merge(info, on="record_id", how="left")
    rows["class_eligible"] = class_eligible(rows).to_numpy()
    return rows


def national_ids(target):
    """{"national": record_ids} of the national evaluation set."""
    return {EVAL_SET: eval_records(target)[EVAL_SET]}


def subsets(rows, ids):
    """(evaluation set, subset, rows): national x all / existing / design-phase."""
    for name, id_set in ids.items():
        base = rows[rows["record_id"].isin(id_set)]
        for subset, sub in [("all", base), ("existing", base[base["is_new"] == False]),  # noqa: E712
                            ("design_phase", base[base["is_new"] == True])]:  # noqa: E712
            yield name, subset, sub


def write_outputs(prefix, long, by_class, worst, rows, ids, keys, metrics):
    """by_seed, summary (mean / std over seeds), by_class and worst_share (mean over seeds), and
    the no-model baseline (on `rows`, the records of any one run)."""
    worst = pd.DataFrame(worst)
    worst = worst.groupby(["eval_set", "subset"] + keys + ["group"], sort=False).agg(
        share=("share", "first"), n=("n", "first"), k=("k", "first"), n_seeds=("seed", "nunique"),
        found_mean=("found", "mean"), found_std=("found", "std"),
    ).round(3).reset_index()
    worst.to_csv(RESULTS_DIR / f"{prefix}_worst_share.csv", index=False)

    by_class = pd.DataFrame(by_class)
    class_metrics_cols = ["recall", "within1", "precision", "shift"]
    by_class.groupby(["eval_set", "subset"] + keys + ["class"], sort=False).agg(
        n_true=("n_true", "first"), n_pred=("n_pred", "mean"), n_seeds=("seed", "nunique"),
        **{f"{m}_mean": (m, "mean") for m in class_metrics_cols},
    ).round(3).reset_index().to_csv(RESULTS_DIR / f"{prefix}_by_class.csv", index=False)

    long = pd.DataFrame(long)
    long.to_csv(RESULTS_DIR / f"{prefix}_by_seed.csv", index=False)
    agg = long.groupby(["eval_set", "subset"] + keys, sort=False).agg(
        n=("n", "first"), n_class=("n_class", "first"), n_seeds=("seed", "nunique"),
        **{f"{m}_mean": (m, "mean") for m in metrics}, **{f"{m}_std": (m, "std") for m in metrics},
    ).round(3).reset_index()
    agg.to_csv(RESULTS_DIR / f"{prefix}_summary.csv", index=False)

    naive = pd.DataFrame([{"eval_set": e, "subset": s, **naive_baseline(sub)}
                          for e, s, sub in subsets(rows, ids)]).round(3)
    naive.to_csv(RESULTS_DIR / f"{prefix}_naive_baseline.csv", index=False)

    pd.set_option("display.width", 220)
    show = ["eval_set"] + keys + ["n_class"] + [f"{m}_mean" for m in metrics]
    print(agg[agg.subset == "all"][show].to_string(index=False))
    print("\nNo-model baseline (most frequent class per type x regulation):")
    print(naive.to_string(index=False))


# ---------------------------------------------------------------------------------------------
# Classes and worst performers from the primary-energy predictions
# ---------------------------------------------------------------------------------------------

def run_primary_target():
    ids = national_ids("primary")
    info = load_info()
    long, by_class, worst = [], [], []
    for fs, model, seed, run in saved_runs("primary"):
        rows = prepare_rows(run, info)
        rows["class_pred"] = [to_class(p, bt, rp) for p, bt, rp in
                              zip(rows["pred"], rows["building_type"], rows["regulation_period"])]
        for e, s, sub in subsets(rows, ids):
            elig = sub[sub["class_eligible"]]
            long.append({"eval_set": e, "subset": s, "feature_set": fs, "model": model, "seed": seed,
                         "n": len(sub), "r2_primary": r2_score(sub["actual"], sub["pred"]),
                         **class_metrics(elig["class_current"], elig["class_pred"])})
            by_class += [{"eval_set": e, "subset": s, "feature_set": fs, "model": model, "seed": seed, **c}
                         for c in class_metrics_by_class(elig["class_current"], elig["class_pred"])]
            worst += [{"eval_set": e, "subset": s, "feature_set": fs, "model": model, "seed": seed, **w}
                      for w in worst_share(sub, "actual", "pred")]
    print("=== EPC class from predicted primary energy (mean over seeds) ===")
    write_outputs("class_primary_target", long, by_class, worst, rows, ids,
                  ["feature_set", "model"], ["r2_primary", "acc_exact", "acc_within1", "acc_band4", "f1_macro", "qwk"])


# ---------------------------------------------------------------------------------------------
# No-model rankings of the worst performers
# ---------------------------------------------------------------------------------------------

WORST_BASELINES = ("construction_year", "archetype_median")


def era_of(year):
    """Construction era: the decade of the year, everything before 1950 together."""
    decade = int(year // 10 * 10)
    return "Pre-1950" if decade < 1950 else f"{decade}s"


def baseline_scores(rows, seed):
    """Two no-model rankings (higher score = ranked worse):
    construction_year  the older the building, the worse;
    archetype_median   median primary energy of the building's type x construction era, over
                       all records (in-sample, so generous to the baseline).
    Missing years are filled with the median of the type, as for the models. A tiny random
    number (fixed by the seed) orders the many buildings with the same score."""
    year = fillna_by_building_type(rows["year_built"].astype(float), rows["building_type"])
    era = year.map(era_of)
    archetype = rows.groupby([rows["building_type"], era])["actual"].transform("median")
    jitter = np.random.default_rng(seed).random(len(rows)) * 1e-6
    return pd.DataFrame({"construction_year": -year + jitter,
                         "archetype_median": archetype + jitter}, index=rows.index)


def run_worst_baselines():
    """Share of the worst performers found by the no-model rankings, on the same records and
    subsets (all / existing / design-phase) as the RF; mean and std over the five seeds, which
    only change the order among equal scores. Output: class_worst_baselines.csv."""
    ids = national_ids("primary")
    df, target, _, _ = load_pool(SELECTED_POOL, "primary")
    rows = df.reset_index(drop=True)
    rows["actual"] = np.asarray(target, dtype=float)
    out = []
    for seed in SEEDS:
        scores = baseline_scores(rows, seed)
        for method in WORST_BASELINES:
            rows["score"] = scores[method]
            for e, s, sub in subsets(rows, ids):
                out += [{"eval_set": e, "subset": s, "method": method, "seed": seed, **w}
                        for w in worst_share(sub, "actual", "score")]
    res = pd.DataFrame(out).groupby(["eval_set", "subset", "method", "group"], sort=False).agg(
        share=("share", "first"), n=("n", "first"), k=("k", "first"), n_seeds=("seed", "nunique"),
        found_mean=("found", "mean"), found_std=("found", "std")).round(3).reset_index()
    res.to_csv(RESULTS_DIR / "class_worst_baselines.csv", index=False)
    print("=== No-model rankings of the worst performers (mean over seeds) ===")
    print(res.to_string(index=False))
