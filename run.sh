#!/bin/sh
# Rebuild every result from scratch, then run the checks.
set -e
cd "$(dirname "$0")"
python3 src/fetch_cfpb.py        # skips months already saved in data/raw
python3 src/analyze_cfpb.py
python3 src/simulate.py
python3 -m pytest -q tests
