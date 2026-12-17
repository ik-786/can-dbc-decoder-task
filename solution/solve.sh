#!/bin/bash
# Reference solution: installs the decoder at /app/candecode.py.
set -euo pipefail
APP_DIR="${APP_DIR:-/app}"
cp "$(dirname "$0")/candecode.py" "$APP_DIR/candecode.py"
