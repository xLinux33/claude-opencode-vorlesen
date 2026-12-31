#!/usr/bin/env python3
"""Stimmen entwerfen — einmalige Arbeit, nicht der Alltag.

Das grosse Modell (Qwen3-TTS 1.7B VoiceDesign) spricht einen Mustersatz in
einer Stimme, die in Worten beschrieben ist. Der Mustersatz wird als
Vorlage abgelegt; im Alltag spricht das kleine Modell (0.6B Base) mit
dieser Vorlage weiter (siehe qwen_dienst.py).

    venv-qwen/bin/python qwen_entwurf.py                 alle Stimmen unten
    venv-qwen/bin/python qwen_entwurf.py mila            nur diese
    venv-qwen/bin/python qwen_entwurf.py neu "Beschreibung auf Englisch"

Ablage: ~/.local/share/vorlesen/qwen-stimmen/<name>/vorlage.wav + vorlage.txt
"""

from __future__ import annotations

import os
import sys
import time
from pathlib import Path

ABLAGE = Path.home() / ".local" / "share" / "vorlesen" / "qwen-stimmen"
MODELL = "Qwen/Qwen3-TTS-12Hz-1.7B-VoiceDesign"

# Der Mustersatz traegt die Stimme. Er soll Frage, Ausruf und ruhige
# Aussage enthalten, damit die Vorlage Betonung mitbringt.
MUSTER = ("Hallo Chef, schön, dass du da bist! Ich habe mir alles angesehen "
          "und erzähle dir gleich, was ich gefunden habe. Wollen wir anfangen?")

# Beschreibungen auf Englisch: so stehen sie in den Beispielen des Modells.
STIMMEN = {
    # 28.12.2026: vier sachliche Frauenstimmen und vier Maennerstimmen fuer den
    # Alltag (wenn die Lautsprecher an sind).
    "anna":  "Adult woman in her thirties, clear, friendly and neutral voice like a radio news presenter, "
             "medium pitch, calm and professional, natural pace.",
    "julia": "Adult woman around forty, warm, mature and composed voice, slightly lower pitch, "
             "reassuring and matter-of-fact, relaxed pace.",
    "sarah": "Adult woman in her late twenties, bright, lively and confident voice, cheerful but "
             "professional, crisp articulation.",
    "petra": "Adult woman around fifty, deep, steady and serious voice, experienced and calm, "
             "speaks precisely and without hurry.",
    "max":   "Adult man in his late twenties, relaxed, friendly voice, medium pitch, casual and "
             "natural like a good colleague.",
    "jonas": "Adult man in his thirties, warm baritone, calm and clear like a documentary narrator, "
             "even pace.",
    "karl":  "Adult man around fifty, deep, mature and authoritative voice, steady and serious, "
             "speaks slowly and firmly.",
    "felix": "Adult man in his twenties, bright tenor, energetic and upbeat, quick and cheerful, "
             "clear articulation.",
}


def haupt(arg: list[str]) -> int:
    import soundfile as sf  # noqa: PLC0415
    import torch  # noqa: PLC0415
    from qwen_tts import Qwen3TTSModel  # noqa: PLC0415

    # Eigener Mustersatz (z. B. in Mundart, damit die Vorlage den Klang
    # mitbringt): Umgebungsvariable VORLESEN_MUSTER.
    global MUSTER  # noqa: PLW0603
    MUSTER = os.environ.get("VORLESEN_MUSTER") or MUSTER
    if arg and arg[0] == "neu" and len(arg) >= 3:
        auftrag = {arg[1]: " ".join(arg[2:])}
    elif arg:
        auftrag = {name: STIMMEN[name] for name in arg if name in STIMMEN}
    else:
        auftrag = dict(STIMMEN)
    if not auftrag:
        print("Nichts zu tun. Bekannt:", ", ".join(STIMMEN))
        return 1

    t0 = time.time()
    try:
        modell = Qwen3TTSModel.from_pretrained(MODELL, device_map="cuda:0", dtype=torch.bfloat16)
        ort = "Grafikkarte"
    except Exception as fehler:  # noqa: BLE001 — zu wenig Grafikspeicher: dann langsam auf der CPU
        print("Grafikkarte reicht nicht:", str(fehler)[:160])
        torch.cuda.empty_cache()
        modell = Qwen3TTSModel.from_pretrained(MODELL, device_map="cpu", dtype=torch.float32)
        ort = "CPU"
    print(f"Modell geladen auf {ort} in {time.time() - t0:.1f} s", flush=True)

    for name, beschreibung in auftrag.items():
        t1 = time.time()
        ton, rate = modell.generate_voice_design(text=MUSTER, language="German", instruct=beschreibung)
        ordner = ABLAGE / name
        ordner.mkdir(parents=True, exist_ok=True)
        sf.write(str(ordner / "vorlage.wav"), ton[0], rate)
        (ordner / "vorlage.txt").write_text(MUSTER, encoding="utf-8")
        (ordner / "beschreibung.txt").write_text(beschreibung, encoding="utf-8")
        print(f"{name}: {len(ton[0]) / rate:.1f} s Ton in {time.time() - t1:.1f} s gerechnet", flush=True)
    if ort == "Grafikkarte":
        print(f"Grafikspeicher Spitze: {torch.cuda.max_memory_allocated() / 2**20:.0f} MiB")
    return 0


if __name__ == "__main__":
    sys.exit(haupt(sys.argv[1:]))
