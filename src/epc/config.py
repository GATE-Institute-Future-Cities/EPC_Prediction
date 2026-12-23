"""Shared settings: paths, training data, seeds, models, feature sets, figure palette.

Every module and pipeline step imports from here, so a setting is changed in one place only.
Settings used by a single module stay in that module.
"""
from pathlib import Path

# --- Paths --------------------------------------------------------------------------------------
REPO_ROOT = Path(__file__).resolve().parents[2]       # src/epc/config.py -> repository root
DATA_DIR = REPO_ROOT / "Data"                        # raw SEDA export (not in the repository)
OUTPUT_DIR = REPO_ROOT / "Output"                    # everything generated (not in the repository)
CLEANED_REGISTER = OUTPUT_DIR / "01_cleaned_epc.xlsx"  # output of pipeline step 01
RUN_DIR = OUTPUT_DIR / "national"                    # outputs of steps 02-06
REGISTER_CLIMATE = RUN_DIR / "02_register_climate.xlsx"      # step 02: register + climate columns
CLIMATE_ASSIGNMENT = RUN_DIR / "02_climate_assignment.xlsx"  # step 02: tables of the climate check
RESULTS_DIR = RUN_DIR / "Results_prediction"         # prediction results used in the paper
RUNS_DIR = RESULTS_DIR / "_runs"                    # per-building predictions, one file per run
PARAMS_DIR = RESULTS_DIR / "_params"                # tuned hyperparameters, one file per run
FIG_DIR = RUN_DIR / "figures"


def pool_path(pool):
    """File of a training pool (built by pipeline step 02)."""
    return RUN_DIR / f"pool_{pool}.xlsx"


# --- Training data (definition in epc/pools.py) -------------------------------------------------
SELECTED_POOL = "national_cleaned"    # every quality-controlled record with a climate

# --- Experiment ---------------------------------------------------------------------------------
SEEDS = (42, 43, 44, 45, 46)          # each seed = a different random split into folds
N_FOLDS = 5
MODELS = ("XGB", "RF", "MLP")

# Feature sets used in the paper (definitions in epc/prediction.py).
#   Deployable : known without an EPC (cadastre + construction year from NSI)
#   EPC_based  : fields of the energy performance certificate
PAPER_FEATURE_SETS = ("Deployable", "EPC_based")

# Targets: name -> column (raw energy intensity, kWh/m2/yr; climate is a feature).
TARGETS = {"delivered": "ep_delivered_current", "primary": "ep_primary_current"}

# --- Figures ----------------------------------------
INK, INK_SECONDARY, INK_MUTED = "#0b0b0b", "#52514e", "#898781"
GRID, SURFACE = "#e1e0d9", "#fcfcfb"
BLUE, RED, GRAY_OTHER = "#2a78d6", "#e34948", "#c3c2b7"
