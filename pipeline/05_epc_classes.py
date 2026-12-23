"""Step 05 - EPC class (A-G) and worst-performing buildings (EPBD 2024/1275 Art. 9) from the
predicted primary energy, and the no-model rankings of the worst performers.

Uses the saved predictions of step 03 (run group primary); trains nothing.
Reads : Output/national/Results_prediction/_runs/, Output/national/pool_national_cleaned.xlsx
Writes: Output/national/Results_prediction/class_primary_target_*.csv, class_worst_baselines.csv
Code  : src/epc/epc_class.py

Usage (from the repository root):
    python pipeline/05_epc_classes.py
"""
from epc.epc_class import run_primary_target, run_worst_baselines

if __name__ == "__main__":
    run_primary_target()
    run_worst_baselines()
