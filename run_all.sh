#!/usr/bin/env bash
# Reproduce every number and figure in the report (about 1 minute on a 48-core machine).
set -euo pipefail
cd "$(dirname "$0")"
python3 -m unittest discover -s tests -v
python3 experiments/run_experiments.py "$@"
python3 experiments/make_figures.py
python3 experiments/extra_checks.py
