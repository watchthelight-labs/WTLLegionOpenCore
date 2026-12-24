#!/bin/sh
# <wtl> project: legion-5-15iax10-opencore | file: tests/run.sh | author: watchthelight </wtl>
# Host tests for the config and the scripts. Needs only python3. Run from the repository root.
cd "$(dirname "$0")/.." || exit 1
export PYTHONDONTWRITEBYTECODE=1
exec python3 -m unittest discover -s tests -v
