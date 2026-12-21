#!/bin/sh
# Throwaway Trove on 127.0.0.1:11999, with made-up media. Nothing here touches a real server.
# First time: python3 -m venv venv && venv/bin/pip install -e ../.. && venv/bin/python seed_media.py
# TROVE_TEST_HOME keeps venv, data and media somewhere else. Trove's web pages show if ../../web is built.
cd "$(dirname "$0")"
HERE="$PWD"; HOME_DIR="${TROVE_TEST_HOME:-$PWD}"
export TROVE_DATA_DIR="$HOME_DIR/data" TROVE_SECRET_KEY=throwaway-test-secret-key-0123456789abcdef TROVE_EXTERNAL_URL=http://127.0.0.1:11999 TROVE_SCAN_INTERVAL_MINUTES=0
export TROVE_OIDC_ISSUER=http://127.0.0.1:11998 TROVE_OIDC_CLIENT_ID=trove TROVE_OIDC_CLIENT_SECRET=throwaway TROVE_OIDC_NAME="Test sign-on"
"$HOME_DIR/venv/bin/python" "$HERE/idp.py" & IDP=$!
trap 'kill $IDP $WEB 2>/dev/null' EXIT INT TERM
export PYTHONPATH="$HERE/../..:$HERE" PYTHONDONTWRITEBYTECODE=1
cd ../..; "$HOME_DIR/venv/bin/uvicorn" app:app --host 127.0.0.1 --port 11999 & WEB=$!
wait $WEB
