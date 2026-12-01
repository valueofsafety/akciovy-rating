#!/bin/bash
cd "$(dirname "$0")" || exit 1
if [ ! -d .venv ]; then
  echo "Prvé spustenie: inštalujem knižnice, chvíľu to potrvá..."
  python3 -m venv .venv
  source .venv/bin/activate
  python -m pip install --upgrade pip
  python -m pip install -r requirements.txt
else
  source .venv/bin/activate
fi
python run.py "$@"
