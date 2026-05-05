#!/usr/bin/env bash
set -euo pipefail

ROOT="/Users/zghangyu/Desktop/zy/alpha-fusion-platform"
cd "$ROOT"

if [[ ! -d ".venv" ]]; then
  python3 -m venv .venv
fi

source .venv/bin/activate
pip install -r requirements.txt
streamlit run apps/alpha_dashboard/app.py

