"""Step 04 - Permutation feature importance of the two feature sets (Random Forest).

Reads : Output/national/pool_national_cleaned.xlsx
Writes: Output/national/Results_prediction/permutation_importance.csv (single features),
        permutation_importance_grouped.csv, permutation_importance_year_by_certificate.csv
Code  : src/epc/importance.py

Usage (from the repository root):
    python pipeline/04_feature_importance.py
"""
from epc.importance import run_paper

if __name__ == "__main__":
    run_paper()
