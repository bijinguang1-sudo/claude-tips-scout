#!/bin/sh
# Cron / Sprite-automation friendly wrapper: one scout run, log appended.
cd "$(dirname "$0")" || exit 1
mkdir -p out logs
python3 agent/scout.py >> "logs/run-$(date -u +%Y-%m-%d).log" 2>&1
tail -n 5 "logs/run-$(date -u +%Y-%m-%d).log"
