"""Run the whole pipeline, step by step, in order.

    python run_all.py --raw "Data/<raw SEDA export>.xlsx"   # everything, from the raw export
    python run_all.py                                        # everything after cleaning (01 skipped
                                                             # if Output/01_cleaned_epc.xlsx exists)
    python run_all.py --from 03                              # start at step 03
    python run_all.py --only 05                              # one step
    python run_all.py --list                                 # show the steps

Steps (each is a script in pipeline/, see its header):
    01  clean the register                    -> Output/01_cleaned_epc.xlsx
    02  climate of every record + training data -> Output/national/02_register_climate.xlsx,
                                                 pool_national_cleaned.xlsx
    03  train and score the models            -> Output/national/Results_prediction/_runs/, scores_*.csv
    04  feature importance                    -> Output/national/Results_prediction/permutation_importance*.csv
    05  EPC classes and worst performers      -> Output/national/Results_prediction/class_*.csv
    06  figures                               -> Output/national/figures/*.pdf
    07  execute the two notebooks: they rebuild the numbers and tables of the paper

Steps 02-05 skip what is already saved, so re-running only computes what is missing.
"""
import argparse
import subprocess
import sys

from epc.config import CLEANED_REGISTER, REPO_ROOT

PY = sys.executable


def notebook(path):
    return ["jupyter", "nbconvert", "--to", "notebook", "--execute", "--inplace", path]


def steps(raw):
    """(id, description, list of commands)."""
    clean = ([[PY, "pipeline/01_clean_register.py", "--input", raw]] if raw else [])
    return [
        ("01", "clean the register", clean),
        ("02", "climate of every record and training data", [[PY, "pipeline/02_build_training_data.py"]]),
        ("03", "train and score the models",
         [[PY, "pipeline/03_train_and_score.py"]]),
        ("04", "feature importance", [[PY, "pipeline/04_feature_importance.py"]]),
        ("05", "EPC classes and worst performers", [[PY, "pipeline/05_epc_classes.py"]]),
        ("06", "figures", [[PY, "pipeline/06_figures.py"]]),
        ("07", "notebooks with the numbers of the paper",
         [notebook("notebooks/01_register_overview.ipynb"), notebook("notebooks/02_results_paper.ipynb")]),
    ]


def main():
    ap = argparse.ArgumentParser(description="Run the pipeline steps in order.")
    ap.add_argument("--raw", help="raw SEDA export; needed for step 01 unless the cleaned register exists")
    ap.add_argument("--from", dest="start", help="first step to run (e.g. 03)")
    ap.add_argument("--only", help="run a single step (e.g. 05)")
    ap.add_argument("--list", action="store_true", help="list the steps and exit")
    args = ap.parse_args()

    all_steps = steps(args.raw)
    ids = [s[0] for s in all_steps]
    if args.list:
        for sid, desc, _ in all_steps:
            print(f"{sid:>4}  {desc}")
        return
    for value in (args.start, args.only):
        if value and value not in ids:
            sys.exit(f"unknown step {value!r}; steps: {', '.join(ids)}")

    selected = all_steps
    if args.only:
        selected = [s for s in all_steps if s[0] == args.only]
    elif args.start:
        selected = all_steps[ids.index(args.start):]

    for sid, desc, commands in selected:
        print(f"\n=== step {sid}: {desc} ===", flush=True)
        if sid == "01" and not commands:
            if CLEANED_REGISTER.exists():
                print(f"no --raw given; using the existing {CLEANED_REGISTER.relative_to(REPO_ROOT)}")
                continue
            sys.exit("step 01 needs the raw export: python run_all.py --raw \"Data/<raw SEDA export>.xlsx\"")
        for cmd in commands:
            print("$ " + " ".join(cmd), flush=True)
            subprocess.run(cmd, cwd=REPO_ROOT, check=True)
    print("\nDone.")


if __name__ == "__main__":
    main()
