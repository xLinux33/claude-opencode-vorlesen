#!/usr/bin/env python3
"""Diktat — Sprechen statt Tippen, fuer Claude Code und opencode.

Rein lokal: aufgenommen wird ueber PipeWire, den Text rechnet Whisper
(faster-whisper) auf diesem Rechner. Es geht keine Aufnahme ins Netz; nur
das Modell wird beim ersten Mal einmal heruntergeladen. Das Gegenstueck
zu „vorlesen“, mit eigener Umgebung (venv-diktat daneben).

    diktat um                 Aufnahme starten — beim zweiten Mal beenden und Text ausgeben
    diktat start              Aufnahme starten
    diktat ende               Aufnahme beenden, Text auf stdout
    diktat abbruch            Aufnahme verwerfen
    diktat status             Zustand als JSON
    diktat sprache de         Sprache: de, en … oder auto
    diktat mikro NAME         Mikrofon waehlen (Name aus „diktat status“, „standard“ = Systemvorgabe)
    diktat modell small       Modell: tiny, base, small, medium, large-v3-turbo
    diktat datei X.wav        eine fertige Aufnahme umwandeln (zum Pruefen)

Waehrend der Aufnahme schweigt „vorlesen“, sonst hoert das Mikrofon die Ansage mit.
"""

from __future__ import annotations

import json
import os
import signal
import subprocess
import sys
import tempfile
import time
from pathlib import Path

HEIM = Path.home()
EINSTELLUNG = HEIM / ".config" / "vorlesen" / "diktat.json"
LAUF = Path(os.environ.get("XDG_RUNTIME_DIR") or tempfile.gettempdir()) / "vorlesen"
PID_DATEI = LAUF / "diktat.pid"
AUFNAHME = LAUF / "diktat.wav"
MODELLE = ["tiny", "base", "small", "medium", "large-v3-turbo"]
# „woerter“: Namen, die Whisper sonst verhoert. In diktat.json aenderbar.
VORGABE = {"sprache": "de", "mikro": "standard", "modell": "small",
           "woerter": "opencode, Claude, GitHub"}
LAENGSTE = 300          # Sekunden; eine vergessene Aufnahme endet von selbst
# macOS hat kein PipeWire: dort nimmt dieses Programm selbst auf (Paket sounddevice, Befehl „_aufnahme“).
MAC = sys.platform == "darwin"
WIN = os.name == "nt"
EIGEN = MAC or WIN        # Windows nimmt genauso selbst auf
STOPP = LAUF / "diktat.stopp"   # Windows: „Aufnahme beenden“ ueber diese Datei statt ueber ein Signal


def lebt(pid: int) -> bool:
    if not WIN:
        try:
            os.kill(pid, 0)
            return True
        except OSError:
            return False
    import ctypes  # noqa: PLC0415 — os.kill(pid, 0) waere unter Windows ein Strg+C

    griff = ctypes.windll.kernel32.OpenProcess(0x1000, False, pid)
    if not griff:
        return False
    code = ctypes.c_ulong()
    gut = ctypes.windll.kernel32.GetExitCodeProcess(griff, ctypes.byref(code))
    ctypes.windll.kernel32.CloseHandle(griff)
    return bool(gut) and code.value == 259


def lies() -> dict:
    wert = dict(VORGABE)
    try:
        wert.update(json.loads(EINSTELLUNG.read_text(encoding="utf-8")))
    except (OSError, ValueError):
        pass
    return wert


def schreib(wert: dict) -> None:
    EINSTELLUNG.parent.mkdir(parents=True, exist_ok=True)
    neu = EINSTELLUNG.with_suffix(".neu")
    neu.write_text(json.dumps(wert, ensure_ascii=False, indent=1), encoding="utf-8")
    neu.replace(EINSTELLUNG)


def mikros() -> list[dict]:
    """Eingaenge aus PipeWire, ohne die Mithoer-Quellen der Ausgaenge."""
    if EIGEN:
        try:
            import sounddevice as sd  # noqa: PLC0415

            return [{"name": g["name"], "titel": g["name"]} for g in sd.query_devices() if g["max_input_channels"] > 0]
        except Exception:  # noqa: BLE001
            return []
    try:
        roh = subprocess.run(["pactl", "-f", "json", "list", "sources"], capture_output=True, text=True, timeout=5).stdout
        alle = json.loads(roh)
    except (OSError, ValueError, subprocess.TimeoutExpired):
        return []
    return [{"name": q["name"], "titel": q.get("description") or q["name"]}
            for q in alle if q.get("monitor_source") in (None, "") and not q["name"].endswith(".monitor")]


def aufnahme_pid() -> int | None:
    try:
        pid = int(PID_DATEI.read_text().strip())
        if not lebt(pid):
            return None
        if WIN:
            return pid
        if MAC:
            zeile = subprocess.run(["ps", "-p", str(pid), "-o", "command="], capture_output=True, text=True, timeout=5).stdout
            return pid if "_aufnahme" in zeile else None
        if b"pw-record" in Path(f"/proc/{pid}/cmdline").read_bytes():
            return pid
    except (OSError, ValueError):
        pass
    return None


def status() -> dict:
    wert = lies()
    return {"nimmt_auf": aufnahme_pid() is not None, "sprache": wert["sprache"], "mikro": wert["mikro"],
            "modell": wert["modell"], "mikros": mikros(), "modelle": MODELLE}


def start() -> str:
    if aufnahme_pid() is not None:
        return "nimmt schon auf"
    LAUF.mkdir(parents=True, exist_ok=True)
    # Die laufende Ansage wuerde mit aufgenommen.
    try:
        subprocess.run([str(HEIM / ".local" / "bin" / ("vorlesen.cmd" if WIN else "vorlesen")), "stopp"],
                       capture_output=True, timeout=10, check=False)
    except (OSError, subprocess.TimeoutExpired):
        pass
    wert = lies()
    befehl = ["timeout", str(LAENGSTE), "pw-record", "--rate", "16000", "--channels", "1", "--format", "s16"]
    if wert["mikro"] != "standard":
        befehl += ["--target", wert["mikro"]]
    AUFNAHME.unlink(missing_ok=True)
    if EIGEN:
        STOPP.unlink(missing_ok=True)
        kind = subprocess.Popen([sys.executable, str(Path(__file__).resolve()), "_aufnahme", str(AUFNAHME), str(wert["mikro"])],
                                stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                **({"creationflags": 0x00000200 | 0x08000000} if WIN else {"start_new_session": True}))
        PID_DATEI.write_text(str(kind.pid))
        return "nimmt auf"
    # exec ueber sh entfaellt: timeout reicht SIGINT an pw-record weiter, die PID ist die von timeout.
    kind = subprocess.Popen(befehl + [str(AUFNAHME)], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                            stderr=subprocess.DEVNULL, start_new_session=True)
    PID_DATEI.write_text(str(kind.pid))
    return "nimmt auf"


def aufnahme_mac(ziel: Path, mikro: str) -> int:
    """macOS: vom Mikrofon in eine WAV-Datei (16 kHz, mono), bis SIGINT kommt oder LAENGSTE um ist."""
    import queue  # noqa: PLC0415
    import wave  # noqa: PLC0415

    import sounddevice as sd  # noqa: PLC0415

    schluss = {"jetzt": False}

    def ende(*_):
        schluss["jetzt"] = True

    signal.signal(signal.SIGINT, ende)
    signal.signal(signal.SIGTERM, ende)
    reihe: queue.Queue = queue.Queue()
    with wave.open(str(ziel), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(16000)
        with sd.RawInputStream(samplerate=16000, channels=1, dtype="int16",
                               device=None if mikro == "standard" else mikro,
                               callback=lambda daten, *_: reihe.put(bytes(daten))):
            bis = time.monotonic() + LAENGSTE
            while not schluss["jetzt"] and not STOPP.exists() and time.monotonic() < bis:
                try:
                    w.writeframes(reihe.get(timeout=0.1))
                except queue.Empty:
                    pass
        while not reihe.empty():
            w.writeframes(reihe.get())
    return 0


def anhalten() -> bool:
    pid = aufnahme_pid()
    if pid is None:
        return False
    if WIN:
        STOPP.write_text("1", encoding="utf-8")      # der Aufnehmer sieht die Datei und schliesst die WAV
    else:
        try:
            os.killpg(pid, signal.SIGINT)          # pw-record schreibt bei SIGINT den WAV-Kopf fertig
        except OSError:
            pass
    for _ in range(60):
        if not lebt(pid):
            break
        time.sleep(0.05)
    if WIN:
        if lebt(pid):
            subprocess.run(["taskkill", "/PID", str(pid), "/T", "/F"], capture_output=True, check=False)
        STOPP.unlink(missing_ok=True)
    PID_DATEI.unlink(missing_ok=True)
    return True


def klang(datei: Path):
    """WAV als Gleitkomma, mono, 16 kHz — selbst gelesen, ohne PyAV (dessen Fassung passte nicht)."""
    import wave  # noqa: PLC0415

    import numpy as np  # noqa: PLC0415

    with wave.open(str(datei), "rb") as w:
        rate, kanaele, breite = w.getframerate(), w.getnchannels(), w.getsampwidth()
        roh = w.readframes(w.getnframes())
    if breite != 2:
        raise ValueError("nur 16-Bit-WAV")
    daten = np.frombuffer(roh, dtype="<i2").astype(np.float32) / 32768.0
    if kanaele > 1:
        daten = daten[: len(daten) // kanaele * kanaele].reshape(-1, kanaele).mean(axis=1)
    if rate != 16000 and len(daten):
        ziel = np.linspace(0, len(daten) - 1, int(len(daten) * 16000 / rate))
        daten = np.interp(ziel, np.arange(len(daten)), daten).astype(np.float32)
    return daten


def wandle(datei: Path) -> str:
    wert = lies()
    from faster_whisper import WhisperModel  # noqa: PLC0415 — erst hier, der Import kostet Zeit

    # Hoeflich rechnen: oft laeuft nebenher eine MT5-Optimierung auf allen Kernen.
    if hasattr(os, "nice"):
        os.nice(5)
    kerne = 4
    modell = WhisperModel(wert["modell"], device="cpu", compute_type="int8", cpu_threads=kerne)
    sprache = None if wert["sprache"] == "auto" else wert["sprache"]
    stuecke, _ = modell.transcribe(klang(datei), language=sprache, beam_size=5, vad_filter=True,
                                   condition_on_previous_text=False, hotwords=wert.get("woerter") or None,
                                   # Ohne Rueckfall-Temperaturen: bei Geraeusch statt Sprache rechnete Whisper
                                   # sonst jede Stelle bis zu sechsmal (gemessen 29.12.2026: ueber 90 s fuer 3 s).
                                   temperature=0.0, without_timestamps=True, max_new_tokens=200)
    return " ".join(s.text.strip() for s in stuecke).strip()


def ende() -> str:
    if not anhalten():
        return ""
    if not AUFNAHME.exists() or AUFNAHME.stat().st_size < 4000:      # unter einer Achtelsekunde
        return ""
    try:
        return wandle(AUFNAHME)
    finally:
        AUFNAHME.unlink(missing_ok=True)       # die Aufnahme bleibt nicht liegen


def haupt(arg: list[str]) -> int:
    befehl = arg[0] if arg else "status"
    if WIN:
        try:
            sys.stdout.reconfigure(encoding="utf-8")
        except (AttributeError, ValueError):
            pass
    if befehl == "_aufnahme" and len(arg) == 3:
        return aufnahme_mac(Path(arg[1]), arg[2])
    if befehl == "status":
        print(json.dumps(status(), ensure_ascii=False))
    elif befehl == "start":
        print(start())
    elif befehl == "ende":
        print(ende())
    elif befehl == "um":
        print(ende() if aufnahme_pid() is not None else start())
    elif befehl == "abbruch":
        anhalten()
        AUFNAHME.unlink(missing_ok=True)
        print("verworfen")
    elif befehl == "datei" and len(arg) > 1:
        print(wandle(Path(arg[1])))
    elif befehl in ("sprache", "mikro", "modell") and len(arg) > 1:
        wert = lies()
        neu = arg[1]
        if befehl == "modell" and neu not in MODELLE:
            print(f"Unbekanntes Modell. Möglich: {', '.join(MODELLE)}")
            return 2
        if befehl == "mikro" and neu != "standard" and neu not in [m["name"] for m in mikros()]:
            print("Dieses Mikrofon gibt es nicht. Namen stehen in „diktat status“.")
            return 2
        wert[befehl] = neu
        schreib(wert)
        print(f"{befehl}: {neu}")
    else:
        print(__doc__)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(haupt(sys.argv[1:]))
