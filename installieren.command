#!/bin/sh
# macOS: Doppelklick im Finder. Ungeprueft; ohne NVIDIA-Karte nur die Piper-Stimme.
cd "$(dirname "$0")" || exit 1
python3 installieren.py "$@"
echo
echo "Fenster kann geschlossen werden."
