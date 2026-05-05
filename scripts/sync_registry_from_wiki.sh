#!/usr/bin/env bash
set -euo pipefail

ROOT="/Users/zghangyu/Desktop/zy"
SRC="$ROOT/wiki/templates/dataset_registry.json"
DST="$ROOT/alpha-fusion-platform/config/dataset_registry.sample.json"

if [[ ! -f "$SRC" ]]; then
  echo "Source registry not found: $SRC"
  exit 1
fi

cp "$SRC" "$DST"
echo "Synced dataset registry to: $DST"

