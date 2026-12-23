"""Step 03 - Train the models and score their out-of-fold predictions.

Reads : Output/national/pool_national_cleaned.xlsx
Writes: Output/national/Results_prediction/_runs/   one CSV of predictions per run
        Output/national/Results_prediction/scores_summary.csv (+ scores_by_seed.csv)
Code  : src/epc/scoring.py, src/epc/prediction.py

Usage (from the repository root):
    python pipeline/03_train_and_score.py                      # both targets (see epc.scoring)
    python pipeline/03_train_and_score.py --groups delivered   # only one target
    python pipeline/03_train_and_score.py --seeds 42           # one seed (quick check)
    python pipeline/03_train_and_score.py --summarize-only     # recompute the metrics from saved runs
    python pipeline/03_train_and_score.py --retune             # search the hyperparameters again
Runs already saved are skipped (delete or move a run file to recompute it). A recomputed run
reuses its saved hyperparameters (_params/) unless --retune is given.
"""
import argparse

from epc.config import SEEDS
from epc.scoring import RUN_GROUPS, run_scoring

if __name__ == "__main__":
    ap = argparse.ArgumentParser(description="Step 03 - train and score the prediction models.")
    ap.add_argument("--groups", nargs="+", default=list(RUN_GROUPS), choices=list(RUN_GROUPS))
    ap.add_argument("--seeds", nargs="+", type=int, default=list(SEEDS))
    ap.add_argument("--summarize-only", action="store_true", help="only recompute the metrics")
    ap.add_argument("--retune", action="store_true", help="search the hyperparameters again")
    args = ap.parse_args()
    run_scoring(args.groups, args.seeds, args.summarize_only, args.retune)
