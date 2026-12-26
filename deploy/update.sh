#!/usr/bin/env bash
# Weekly job: download the zone files, then rebuild the list.
# Some zones failing is normal: their previous copy is used, so build anyway. The
# job is still marked as failed afterwards, to make it show up in systemctl.
set -uo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")/.."

download=0
.venv/bin/python -u scripts/czds_download.py || download=$?
.venv/bin/python -u scripts/build_db.py --sort-mem 2G || exit
exit "$download"
