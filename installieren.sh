#!/bin/sh
# Linux (und WSL): startet den Installer mit dem vorhandenen Python.
cd "$(dirname "$0")" || exit 1
exec python3 installieren.py "$@"
