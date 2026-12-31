#!/usr/bin/env python3
"""Lauschen — Dauer-Mitschnitt auf der Analogleitung (PCM2902) und am Digitalausgang.

    lausch an         Dauer-Lauschen starten (Hintergrunddienst)
    lausch aus        beenden
    lausch um         umschalten
    lausch status     Zustand + aktueller Pegel als JSON
    lausch letzte     Pfad des letzten Treffers
    lausch liste      letzte Treffer

Gehoert werden zwei Wege:
  eingang = was am Line-In/Mikro des USB-Codec ankommt (Kupferleitung)
  ausgang = der digitale Monitor dessen, was der Rechner ausgibt

Ueberschreitet ein Kanal die Schwelle, wird ein WAV geschrieben
(1 s Vorlauf, bis 2,5 s Stille, hoechstens 120 s). Alles lokal.
"""

from __future__ import annotations

import json
import math
import os
import signal
import struct
import subprocess
import sys
import threading
import time
import wave
from datetime import datetime
from pathlib import Path

HEIM = Path.home()
HIER = HEIM / ".local" / "share" / "lauschen"
AUFNAHMEN = HIER / "aufnahmen"
LOG = HIER / "lausch.log"
EINSTELLUNG = HEIM / ".config" / "lauschen" / "einstellung.json"
LAUF = Path(os.environ.get("XDG_RUNTIME_DIR") or "/tmp") / "lauschen"
PID_DATEI = LAUF / "lausch.pid"
STATUS_DATEI = LAUF / "status.json"
RATE, CH = 48000, 2
FRAME = 2 * CH
BLOCK = FRAME * (RATE // 50)  # 20 ms
VORGABE = {"schwelle_db": -50.0, "warmup_s": 3.0, "eingang": "auto", "ausgang": "auto"}


def lies() -> dict:
    wert = dict(VORGABE)
    try:
        wert.update(json.loads(EINSTELLUNG.read_text(encoding="utf-8")))
    except (OSError, ValueError):
        pass
    return wert


def geraete(wert: dict) -> dict:
    """PipeWire-Namen der Quellen (Eingang) und des Sink-Monitors (Ausgang)."""
    try:
        roh = subprocess.run(
            ["pactl", "-f", "json", "list", "sources"],
            capture_output=True,
            text=True,
            timeout=5,
        ).stdout
        quellen = json.loads(roh)
    except (OSError, ValueError, subprocess.TimeoutExpired):
        quellen = []
    namen = [q.get("name", "") for q in quellen]
    ergebnis = {}

    def waehle(wunsch: str, muster: str, ausschluss: str | None = None) -> str | None:
        if wunsch and wunsch != "auto":
            return wunsch if wunsch in namen else None
        for n in namen:
            if (
                muster in n
                and not n.endswith(".monitor")
                and (ausschluss is None or ausschluss not in n)
            ):
                return n
        return None

    eingang = str(wert.get("eingang", "auto"))
    if eingang and eingang != "auto":
        ergebnis["eingang"] = eingang if eingang in namen else None
    else:
        ergebnis["eingang"] = next(
            (
                n
                for n in namen
                if "USB_Audio_CODEC" in n
                and "output" not in n
                and not n.endswith(".monitor")
            ),
            next((n for n in namen if not n.endswith(".monitor")), None),
        )
    ausgang = str(wert.get("ausgang", "auto"))
    if ausgang and ausgang != "auto":
        if not ausgang.endswith(".monitor"):
            ausgang += ".monitor"
        ergebnis["ausgang"] = ausgang if ausgang in namen else None
    else:
        ergebnis["ausgang"] = next(
            (
                n
                for n in namen
                if "USB_Audio_CODEC" in n and "output" in n and n.endswith(".monitor")
            ),
            next(
                (n for n in namen if "USB_Audio_CODEC" in n and n.endswith(".monitor")),
                None,
            ),
        )
    ergebnis = {k: v for k, v in ergebnis.items() if v}
    return ergebnis


def laeuft_pid() -> int | None:
    try:
        pid = int(PID_DATEI.read_text().strip())
        os.kill(pid, 0)
        if "lausch.py" in Path(f"/proc/{pid}/cmdline").read_text(errors="ignore"):
            return pid
    except (OSError, ValueError):
        pass
    return None


def pegel(block: bytes) -> tuple[float, float]:
    n = len(block) // 2
    s = struct.unpack("<%dh" % n, block)
    l, r = s[0::2], s[1::2]

    def rms(v):
        return math.sqrt(sum(x * x for x in v) / max(1, len(v))) / 32768.0

    return 20 * math.log10(max(rms(l), 1e-9)), 20 * math.log10(max(rms(r), 1e-9))


class Spion(threading.Thread):
    def __init__(
        self, name: str, dev: str, wert: dict, zustand: dict, sperre: threading.Lock
    ):
        super().__init__(daemon=True)
        self.name = name
        self.dev = dev
        self.wert = wert
        self.zustand = zustand
        self.sperre = sperre
        self.schwelle = float(wert["schwelle_db"])
        self.warmup = int(float(wert.get("warmup_s", 3.0)) * 50)

    def melde(self, text: str) -> None:
        with self.sperre:
            with LOG.open("a", encoding="utf-8") as f:
                f.write(time.strftime("%Y-%m-%d %H:%M:%S ") + text + "\n")

    def run(self) -> None:
        while True:
            try:
                self.spawne()
            except Exception as e:  # noqa: BLE001
                self.melde(f"{self.name} FEHLER {e}")
                time.sleep(2)

    def spawne(self) -> None:
        proc = subprocess.Popen(
            [
                "parec",
                "--device=" + self.dev,
                "--format=s16le",
                "--rate=%d" % RATE,
                "--channels=%d" % CH,
                "--latency-msec=50",
                "--raw",
            ],
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
        )
        self.melde(f"{self.name} hoert auf {self.dev}")
        ev = None
        still = blocks = 0
        pre: list[bytes] = []
        try:
            while True:
                raw = proc.stdout.read(BLOCK)
                if not raw or len(raw) < BLOCK:
                    self.melde(f"{self.name} Strom weg")
                    return
                l, r = pegel(raw)
                with self.sperre:
                    self.zustand["pegel"][self.name] = [round(l, 1), round(r, 1)]
                blocks += 1
                if blocks <= self.warmup:
                    if ev is None:
                        pre.append(raw)
                        if len(pre) > 50:
                            pre.pop(0)
                    else:
                        ev["frames"].append(raw)
                        ev["peak_l"] = max(ev["peak_l"], l)
                        ev["peak_r"] = max(ev["peak_r"], r)
                    continue
                jetzt = max(l, r)
                if ev is not None:
                    ev["frames"].append(raw)
                    ev["peak_l"] = max(ev["peak_l"], l)
                    ev["peak_r"] = max(ev["peak_r"], r)
                    if jetzt < self.schwelle:
                        still += 1
                        if still >= 125:  # 2,5 s Stille
                            self.speichere(ev)
                            ev = None
                            still = 0
                    else:
                        still = 0
                    if ev is not None and len(ev["frames"]) >= 6000:  # 120 s
                        self.speichere(ev)
                        ev = None
                        still = 0
                else:
                    if jetzt > self.schwelle:
                        still += 1
                        if still >= 8:  # 160 ms ueber Schwelle
                            ev = {
                                "start": time.time(),
                                "frames": pre[-50:] + [raw],
                                "peak_l": l,
                                "peak_r": r,
                            }
                            still = 0
                    else:
                        still = 0
                    pre.append(raw)
                    if len(pre) > 50:
                        pre.pop(0)
        finally:
            try:
                proc.terminate()
            except OSError:
                pass

    def speichere(self, ev: dict) -> None:
        AUFNAHMEN.mkdir(parents=True, exist_ok=True)
        t = datetime.fromtimestamp(ev["start"]).strftime("%Y%m%d-%H%M%S")
        path = AUFNAHMEN / f"{t}_{self.name}.wav"
        with wave.open(str(path), "wb") as w:
            w.setnchannels(CH)
            w.setsampwidth(2)
            w.setframerate(RATE)
            w.writeframes(b"".join(ev["frames"]))
        dauer = len(ev["frames"]) * BLOCK / FRAME / RATE
        with self.sperre:
            z = self.zustand
            z["treffer"] = int(z.get("treffer", 0)) + 1
            z["letzter"] = str(path)
            z["letzter_zeit"] = ev["start"]
        self.melde(
            f"{self.name} TREFFER {path.name} {dauer:.1f}s  Peak L {ev['peak_l']:.1f} dB  R {ev['peak_r']:.1f} dB"
        )


def lauf() -> int:
    LAUF.mkdir(parents=True, exist_ok=True)
    AUFNAHMEN.mkdir(parents=True, exist_ok=True)
    LOG.parent.mkdir(parents=True, exist_ok=True)
    if laeuft_pid() is not None and laeuft_pid() != os.getpid():
        return 0
    PID_DATEI.write_text(str(os.getpid()))
    wert = lies()
    zustand = {
        "an": True,
        "pid": os.getpid(),
        "seit": time.time(),
        "treffer": 0,
        "letzter": "",
        "schwelle_db": wert["schwelle_db"],
        "geraete": {},
        "pegel": {},
    }
    sperre = threading.Lock()
    stop = threading.Event()

    def ende(*_):
        stop.set()

    signal.signal(signal.SIGTERM, ende)
    signal.signal(signal.SIGINT, ende)
    geraete_namen = geraete(wert)
    zustand["geraete"] = geraete_namen
    with LOG.open("a", encoding="utf-8") as f:
        f.write(
            time.strftime("%Y-%m-%d %H:%M:%S ")
            + f"LAUSCHEN AN (Schwelle {wert['schwelle_db']} dBFS) {geraete_namen}\n"
        )
    for name, dev in geraete_namen.items():
        zustand["pegel"].setdefault(name, [None, None])
        Spion(name, dev, wert, zustand, sperre).start()
    while not stop.is_set():
        with sperre:
            daten = json.loads(json.dumps(zustand))
        try:
            STATUS_DATEI.write_text(
                json.dumps(daten, ensure_ascii=False), encoding="utf-8"
            )
        except OSError:
            pass
        stop.wait(0.5)
    try:
        PID_DATEI.unlink(missing_ok=True)
        STATUS_DATEI.write_text(json.dumps({"an": False}), encoding="utf-8")
    except OSError:
        pass
    return 0


def starte() -> str:
    if laeuft_pid() is not None:
        return "lauscht schon"
    LAUF.mkdir(parents=True, exist_ok=True)
    HIER.mkdir(parents=True, exist_ok=True)
    with LOG.open("a", encoding="utf-8") as f:
        f.write(time.strftime("%Y-%m-%d %H:%M:%S ") + "START angefordert\n")
    subprocess.Popen(
        [sys.executable, str(Path(__file__).resolve()), "_lauf"],
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        start_new_session=True,
        close_fds=True,
    )
    for _ in range(40):
        if laeuft_pid() is not None:
            return "lauscht"
        time.sleep(0.1)
    return "startet nicht"


def stoppe() -> str:
    pid = laeuft_pid()
    if pid is None:
        PID_DATEI.unlink(missing_ok=True)
        return "lauscht nicht"
    try:
        os.kill(pid, signal.SIGTERM)
    except OSError:
        pass
    for _ in range(40):
        try:
            os.kill(pid, 0)
        except OSError:
            break
        time.sleep(0.1)
    PID_DATEI.unlink(missing_ok=True)
    try:
        STATUS_DATEI.write_text(json.dumps({"an": False}), encoding="utf-8")
    except OSError:
        pass
    return "aus"


def status() -> dict:
    pid = laeuft_pid()
    daten = {"an": pid is not None}
    if pid is not None:
        try:
            gespeichert = json.loads(STATUS_DATEI.read_text(encoding="utf-8"))
            if gespeichert.get("pid") == pid:
                daten.update(gespeichert)
        except (OSError, ValueError):
            pass
        daten["an"] = True
        daten["pid"] = pid
    return daten


def haupt(argv: list[str]) -> int:
    befehl = argv[1] if len(argv) > 1 else "status"
    if befehl == "_lauf":
        return lauf()
    if befehl == "an":
        print(starte())
    elif befehl == "aus":
        print(stoppe())
    elif befehl == "um":
        print(stoppe() if laeuft_pid() is not None else starte())
    elif befehl == "status":
        print(json.dumps(status(), ensure_ascii=False))
    elif befehl == "letzte":
        s = status()
        print(s.get("letzter") or "")
    elif befehl == "liste":
        dateien = sorted(AUFNAHMEN.glob("*.wav")) if AUFNAHMEN.exists() else []
        for d in dateien[-20:]:
            print(d)
    elif befehl == "schwelle":
        if len(argv) > 2:
            try:
                w = float(argv[2])
            except ValueError:
                print("Schwelle muss eine Zahl sein (z.B. -48)")
                return 1
            neu = lies()
            neu["schwelle_db"] = w
            EINSTELLUNG.parent.mkdir(parents=True, exist_ok=True)
            EINSTELLUNG.write_text(
                json.dumps(neu, ensure_ascii=False, indent=1), encoding="utf-8"
            )
            if laeuft_pid() is not None:
                stoppe()
                starte()
            print(f"Schwelle {w} dBFS")
        else:
            print(lies()["schwelle_db"])
    else:
        print(__doc__)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(haupt(sys.argv))
