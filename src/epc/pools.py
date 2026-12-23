"""Build the climate-assigned register and the training data.

1. Every record of the cleaned register gets its settlement, climate zone and heating
   degree-days (epc.climate.assign_climate); the result and the tables of the assignment
   check are saved.
2. The training data (POOLS) are a subset of that register:
   - national_cleaned     every quality-controlled record with a climate
   The target is the raw energy intensity; climate enters the models as features.

Input : Output/01_cleaned_epc.xlsx (sheet all_records)
Output: Output/national/02_register_climate.xlsx (sheet all_records: the register + climate columns),
        Output/national/02_climate_assignment.xlsx (tables of the check, quality-controlled records),
        Output/national/pool_<name>.xlsx (sheet training_pool), one per pool
Run with pipeline/02_build_training_data.py.
"""
import pandas as pd

from epc.climate import assign_climate, climate_summary
from epc.config import CLEANED_REGISTER, CLIMATE_ASSIGNMENT, REGISTER_CLIMATE, pool_path


def is_cleaned(df):
    """Records that pass every quality check (quality_ok, which includes the class-consistency
    check)."""
    return df["quality_ok"].astype(bool) & ~df["flag_class_mismatch"].astype(bool)


# Pool name -> function(register with climate) -> boolean mask of the records in the pool.
# Every pool keeps only records with a climate (hdd19); see epc.climate.
POOLS = {
    "national_cleaned": lambda df: is_cleaned(df),
}


def build_register_climate():
    """Read the cleaned register, assign the climate, save the register and the check tables.
    Returns the register with the climate columns."""
    REGISTER_CLIMATE.parent.mkdir(parents=True, exist_ok=True)
    df = assign_climate(pd.read_excel(CLEANED_REGISTER, sheet_name="all_records"))
    # Row number in the cleaned register: a unique key of every record (the certificate number
    # is not unique for the few records without one), used to score pools on the same records.
    df.insert(0, "record_id", range(len(df)))
    df.to_excel(REGISTER_CLIMATE, sheet_name="all_records", index=False)
    print(f"{REGISTER_CLIMATE.name}: {len(df):,} records, {df['hdd19'].notna().sum():,} with a climate")

    tables = climate_summary(df[is_cleaned(df)])
    with pd.ExcelWriter(CLIMATE_ASSIGNMENT) as xw:
        for name, t in tables.items():
            t.to_excel(xw, sheet_name=name, index=False)
    print(f"{CLIMATE_ASSIGNMENT.name}: climate check of the {is_cleaned(df).sum():,} quality-controlled records")
    for name in ("settlement_match", "hdd_source"):
        print(tables[name].to_string(index=False))
    return df


def build_pools(names=None, force=False):
    """Build the climate-assigned register (if missing, or with force) and the pools of POOLS
    (or only `names`); existing pool files are kept unless force."""
    unknown = set(names or []) - set(POOLS)
    if unknown:
        raise ValueError(f"unknown pool(s): {sorted(unknown)}; choose from {list(POOLS)}")
    if REGISTER_CLIMATE.exists() and not force:
        df = pd.read_excel(REGISTER_CLIMATE, sheet_name="all_records")
        print(f"{REGISTER_CLIMATE.name}: exists, reused (use --force to rebuild)")
    else:
        df = build_register_climate()

    for name, select in POOLS.items():
        if names and name not in names:
            continue
        out_path = pool_path(name)
        if out_path.exists() and not force:
            print(f"{out_path.name}: exists, skipping (use --force to rebuild)")
            continue
        pool = df[select(df) & df["hdd19"].notna()]
        pool.to_excel(out_path, sheet_name="training_pool", index=False)
        print(f"{out_path.name}: {len(pool):,} records")
