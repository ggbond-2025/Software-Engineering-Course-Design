#!/bin/sh
set -eu
cd "$(dirname "$0")"
exec python3 start-v2.py
