"""Step 02 - Climate of every record (settlement, climate zone, degree-days) and the training data.

Reads : Output/01_cleaned_epc.xlsx, Data/SU_BG_NSI_NM_2025_1.gpkg, Data/bg_climate_zones_7801.gpkg
Writes: Output/national/02_register_climate.xlsx, Output/national/02_climate_assignment.xlsx,
        Output/national/pool_national_cleaned.xlsx
Code  : src/epc/climate.py, src/epc/pools.py

Usage (from the repository root):
    python pipeline/02_build_training_data.py            # what is not built yet
    python pipeline/02_build_training_data.py --force    # rebuild everything
"""
import argparse

from epc.pools import build_pools

if __name__ == "__main__":
    ap = argparse.ArgumentParser(description="Step 02 - climate and training data.")
    ap.add_argument("--force", action="store_true", help="rebuild the climate register and the training data")
    args = ap.parse_args()
    build_pools(force=args.force)
