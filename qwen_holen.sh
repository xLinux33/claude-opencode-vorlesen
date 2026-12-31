#!/bin/sh
# Holt die beiden Qwen3-TTS-Modelle. Bricht die Leitung ab, wird fortgesetzt.
cd "$HOME/.local/share/vorlesen" || exit 1
export HF_HUB_DISABLE_XET=1 HF_HUB_DOWNLOAD_TIMEOUT=30 HF_HUB_DISABLE_PROGRESS_BARS=1
for modell in Qwen/Qwen3-TTS-12Hz-1.7B-VoiceDesign Qwen/Qwen3-TTS-12Hz-0.6B-Base; do
  versuch=0
  until timeout 900 venv-qwen/bin/hf download "$modell" >/dev/null 2>&1; do
    versuch=$((versuch + 1))
    [ "$versuch" -ge 40 ] && { echo "ABBRUCH $modell nach $versuch Versuchen"; exit 1; }
    sleep 3
  done
  echo "geholt: $modell"
done
