#!/bin/sh
# Throwaway Trove on 127.0.0.1:11999, with made-up media. Nothing here touches a real server.
# First time: python3 -m venv venv && venv/bin/pip install -e ../.. && venv/bin/python seed_media.py
# TROVE_TEST_HOME keeps venv, data and media somewhere else. Trove's web pages show if ../../web is built.
cd "$(dirname "$0")"
HERE="$PWD"; HOME_DIR="${TROVE_TEST_HOME:-$PWD}"
export TROVE_DATA_DIR="$HOME_DIR/data" TROVE_SECRET_KEY=throwaway-test-secret-key-0123456789abcdef TROVE_EXTERNAL_URL=http://127.0.0.1:11999 TROVE_SCAN_INTERVAL_MINUTES=0
export TROVE_OIDC_ISSUER=http://127.0.0.1:11998 TROVE_OIDC_CLIENT_ID=trove TROVE_OIDC_CLIENT_SECRET=throwaway TROVE_OIDC_NAME="Test sign-on"
# Google Drive answers from a folder on disk: see google.py. Save any client id and secret in Trove's settings.
G=http://127.0.0.1:11996
export TROVE_GOOGLE_AUTH_URL=$G/auth TROVE_GOOGLE_TOKEN_URL=$G/token TROVE_GOOGLE_REVOKE_URL=$G/revoke TROVE_GOOGLE_DRIVE_URL=$G/drive
export TROVE_USER_LIBRARIES_PATH="$HOME_DIR/people" TROVE_DRIVE_CHECK_MINUTES=1
"$HOME_DIR/venv/bin/python" "$HERE/idp.py" & IDP=$!
"$HOME_DIR/venv/bin/python" "$HERE/google.py" & GOOGLE=$!
trap 'kill $IDP $GOOGLE $WEB 2>/dev/null' EXIT INT TERM
export PYTHONPATH="$HERE/../..:$HERE" PYTHONDONTWRITEBYTECODE=1
cd ../..; "$HOME_DIR/venv/bin/uvicorn" app:app --host 127.0.0.1 --port 11999 & WEB=$!
wait $WEB
