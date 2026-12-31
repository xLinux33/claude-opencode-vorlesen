#!/usr/bin/env python3
"""Stimmdienst fuer „vorlesen“ — haelt das kleine Qwen3-TTS-Modell geladen.

Warum ein Dienst: das Modell zu laden dauert viele Sekunden. Einmal
geladen, rechnet es Satz fuer Satz. Der Dienst wird von vorlesen.py bei
Bedarf gestartet und beendet sich nach RUHE_SEKUNDEN ohne Auftrag selbst,
damit der Grafikspeicher wieder frei wird (daneben laeuft der llama-server).

Rein lokal: ein Unix-Socket im Laufzeitordner des Nutzers, kein Netzwerk.

Ablauf je Auftrag (eine Verbindung, ein Textblock):
    hin:     eine JSON-Zeile {"text": "...", "stimme": "mila"}
    zurueck: Stuecke, sobald sie gerechnet sind. Jedes Stueck beginnt mit
             8 Bytes (Abtastrate, Laenge in Bytes; je uint32 little endian),
             dann der Ton als rohe 16-Bit-Werte, mono.
             Laenge 0 = Ende; Abtastrate 0 = Fehler.

Gerechnet wird mit faster-qwen3-tts (CUDA-Graphen). Gemessen am 28.12.2026
auf der RTX 4060 Ti: erster Ton nach 0,3–0,6 s, 9,7 s Ton in 3,8 s, 2,6 GB
Grafikspeicher. Das unbeschleunigte qwen-tts brauchte 11,5 s fuer 8,6 s Ton.
transformers ist auf 5.15.1 festgesetzt: mit 5.24.1 laedt das Modell nicht
(„property 'upsample' … has no setter“).
"""

from __future__ import annotations

import json
import os
import socket
import struct
import sys
import tempfile
import time
from pathlib import Path

# Kein Netz (31.12.2026): ohne diese Schalter fragt from_pretrained bei jedem
# Start huggingface.co, ob es eine neuere Fassung gibt (gemessen: eine
# Verbindung zu CloudFront :443). Das Modell liegt in ~/.cache/huggingface;
# gesetzt werden muss das, bevor die Bibliotheken geladen sind.
os.environ["HF_HUB_OFFLINE"] = "1"
os.environ["TRANSFORMERS_OFFLINE"] = "1"
os.environ["HF_HUB_DISABLE_TELEMETRY"] = "1"

ABLAGE = Path.home() / ".local" / "share" / "vorlesen" / "qwen-stimmen"
LAUF = Path(os.environ.get("XDG_RUNTIME_DIR") or tempfile.gettempdir()) / "vorlesen"
SOCKEL = LAUF / "qwen.sock"
PROTOKOLL = LAUF / "qwen.log"
MODELL = "Qwen/Qwen3-TTS-12Hz-0.6B-Base"
RUHE_SEKUNDEN = 600


def notiere(zeile: str) -> None:
    with PROTOKOLL.open("a", encoding="utf-8") as datei:
        datei.write(time.strftime("%H:%M:%S ") + zeile + "\n")


def haupt() -> int:
    LAUF.mkdir(parents=True, exist_ok=True)
    PROTOKOLL.write_text("", encoding="utf-8")

    # Laeuft schon einer? Dann nicht doppelt laden.
    if SOCKEL.exists():
        try:
            with socket.socket(socket.AF_UNIX) as probe:
                probe.settimeout(1)
                probe.connect(str(SOCKEL))
            return 0
        except OSError:
            SOCKEL.unlink(missing_ok=True)

    import numpy as np  # noqa: PLC0415
    from faster_qwen3_tts import FasterQwen3TTS  # noqa: PLC0415

    t0 = time.time()
    modell = FasterQwen3TTS.from_pretrained(MODELL)
    modell.warmup()
    notiere(f"Modell geladen in {time.time() - t0:.1f} s")

    lausch = socket.socket(socket.AF_UNIX)
    lausch.bind(str(SOCKEL))
    os.chmod(SOCKEL, 0o600)
    lausch.listen(4)
    lausch.settimeout(RUHE_SEKUNDEN)
    notiere("bereit")
    try:
        while True:
            try:
                verbindung, _ = lausch.accept()
            except socket.timeout:
                notiere("Ruhe — Dienst endet, Grafikspeicher wird frei")
                return 0
            with verbindung:
                try:
                    verbindung.settimeout(30)
                    roh = b""
                    while not roh.endswith(b"\n"):
                        stueck = verbindung.recv(65536)
                        if not stueck:
                            break
                        roh += stueck
                    if not roh.strip():
                        continue  # nur eine Lebensprobe
                    auftrag = json.loads(roh)
                    t1 = time.time()
                    ordner = ABLAGE / str(auftrag["stimme"])
                    werte_gesamt, rate = 0, 24000
                    for stueck, rate, _ in modell.generate_voice_clone_streaming(
                        text=str(auftrag["text"]), language="German",
                        ref_audio=str(ordner / "vorlage.wav"),
                        ref_text=(ordner / "vorlage.txt").read_text(encoding="utf-8"),
                        chunk_size=8,  # 8 Schritte, etwa 0,67 s Ton je Stueck
                    ):
                        werte = (np.clip(stueck, -1.0, 1.0) * 32767).astype("<i2").tobytes()
                        werte_gesamt += len(werte)
                        verbindung.sendall(struct.pack("<II", int(rate), len(werte)) + werte)
                    verbindung.sendall(struct.pack("<II", int(rate), 0))
                    notiere(f"{werte_gesamt / 2 / rate:.1f} s Ton in {time.time() - t1:.1f} s "
                            f"({len(str(auftrag['text']))} Zeichen)")
                except (BrokenPipeError, ConnectionResetError):
                    notiere("Hoerer weg (Stopp) — Block abgebrochen")
                except Exception as fehler:  # noqa: BLE001 — der Dienst soll weiterleben
                    notiere(f"FEHLER {type(fehler).__name__}: {str(fehler)[:300]}")
                    try:
                        verbindung.sendall(struct.pack("<II", 0, 0))
                    except OSError:
                        pass
    finally:
        lausch.close()
        SOCKEL.unlink(missing_ok=True)


if __name__ == "__main__":
    sys.exit(haupt())
