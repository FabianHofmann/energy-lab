#!/usr/bin/env bash
# Interleaved fresh-process timing of three stack combinations. Usage: ab.sh ROUNDS OUT.jsonl RECORD...
set -euo pipefail
cd "$(git rev-parse --show-toplevel)"
rounds=$1 out=$2; shift 2
declare -A pypsa=([v2]=49be419 [pr1045]=49be419 [head]=exp/cold-start)
declare -A mathspec=([v2]=1ea31a70 [pr1045]=exp/cold-start [head]=exp/cold-start)
declare -A datarecord=([v2]=c726447 [pr1045]=exp/cold-start [head]=exp/cold-start)
for r in $(seq "$rounds"); do
  for cfg in v2 pr1045 head; do
    git -C repos/PyPSA checkout -q "${pypsa[$cfg]}"
    git -C repos/mathspec checkout -q "${mathspec[$cfg]}"
    git -C repos/datarecord checkout -q "${datarecord[$cfg]}"
    for rec in "$@"; do
      res=$(uv run --no-sync python experiments/cold-start/bench.py "$rec" 2>/dev/null | tail -1)
      echo "{\"cfg\": \"$cfg\", \"record\": \"$(basename "$rec")\", \"round\": $r, \"t\": $res}" >> "$out"
    done
  done
done
for repo in PyPSA mathspec datarecord; do git -C repos/$repo checkout -q exp/cold-start; done
