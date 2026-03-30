#!/usr/bin/env bash
set -euo pipefail

cd /var/www/feedeliza.com
VENV_PY="/var/www/feedeliza.com/.venv/bin/python"

$VENV_PY manage.py publer_sync_analytics --period 7 --force
$VENV_PY manage.py publer_sync_analytics --period 30 --force
$VENV_PY manage.py publer_sync_analytics --period 90 --force
