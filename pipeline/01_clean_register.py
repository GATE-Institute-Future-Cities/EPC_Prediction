"""Step 01 - Clean and validate the raw SEDA export of the EPC register.

Reads : the raw SEDA export (.xlsx), e.g. Data/<raw SEDA export>.xlsx
Writes: Output/01_cleaned_epc.xlsx (sheets all_records, ml_ready, summary, per_category)
Code  : src/epc/cleaning.py

Usage (from the repository root):
    python pipeline/01_clean_register.py --input "Data/<raw SEDA export>.xlsx"
"""
import argparse
from pathlib import Path

from epc.cleaning import run_pipeline
from epc.config import CLEANED_REGISTER

if __name__ == "__main__":
    ap = argparse.ArgumentParser(description="Step 01 - clean and validate the EPC register.")
    ap.add_argument("--input", "-i", required=True, help="raw SEDA export (.xls/.xlsx)")
    ap.add_argument("--output", "-o", default=str(CLEANED_REGISTER), help="cleaned register (.xlsx)")
    ap.add_argument("--sheet", "-s", default=None, help="sheet name (default: auto-detect)")
    args = ap.parse_args()
    Path(args.output).parent.mkdir(parents=True, exist_ok=True)
    run_pipeline(args.input, args.output, args.sheet)
