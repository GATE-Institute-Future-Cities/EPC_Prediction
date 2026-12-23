"""Step 06 - Figures of the paper.

Reads : Output/national/02_register_climate.xlsx, Data/bg_climate_zones_7801.gpkg,
        Output/national/Results_prediction/ (results of steps 03-05)
Writes: Output/national/figures/*.pdf (listed in the header of src/epc/figures.py)
Code  : src/epc/figures.py

Usage (from the repository root):
    python pipeline/06_figures.py
"""
import matplotlib

matplotlib.use("Agg")   # write files only, no window

from epc.figures import make_figures  # noqa: E402

if __name__ == "__main__":
    make_figures()
