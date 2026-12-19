#!/bin/sh
set -eu
cd "$(dirname "$0")"
export PYTHONDONTWRITEBYTECODE=1
python3 --version
(
 cd ../pareto2
 python3 prepare.py ../../raw
 python3 -m unittest -v test_research verify
 python3 run.py
)
python3 study.py
python3 -m unittest -v test_pilot
python3 audit.py
