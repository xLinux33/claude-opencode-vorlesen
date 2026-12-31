#!/usr/bin/env python3
"""Vorlesen — liest Antworten von Claude Code und opencode laut vor.

Rein lokal: Piper rechnet die Stimme auf diesem Rechner, es geht kein Text
ins Netz. Das Programm hat seine
eigene Python-Umgebung (venv daneben) und seine eigenen Stimmen in
~/.local/share/piper-voices.

Standard ist AUS. Gesprochen wird nur, wenn eingeschaltet wurde:

    vorlesen an | aus | um          ein, aus, umschalten
    vorlesen status                 Zustand als JSON
    vorlesen stopp                  laufende Ansage abbrechen
    vorlesen nochmal                letzte Antwort noch einmal (auch wenn aus)
    vorlesen stimmen                vorhandene Stimmen
    vorlesen stimme karl            Stimme waehlen; sie meldet sich mit dem Gruss
    vorlesen gruss Guten Tag         Gruss beim Stimmwechsel („vorlesen gruss aus“ = keiner)
    vorlesen tempo 1.1              schneller (>1) oder langsamer (<1)
    vorlesen laut 0.8               Lautstaerke 0…1
    vorlesen hoehe 1.15             Stimmlage: >1 heller und niedlicher, <1 tiefer
    vorlesen laenge 1500            hoechstens so viele Zeichen je Antwort
    vorlesen sag "Text"             spricht immer, auch wenn aus
    vorlesen probe                  jede Stimme sagt einen Satz
    vorlesen text                   liest Text von stdin, spricht nur wenn an
    vorlesen haken                  dasselbe fuer den Stop-Hook von Claude Code
                                    (JSON von stdin)
"""

from __future__ import annotations

import json
import os
import re
import signal
import socket
import struct
import subprocess
import sys
import tempfile
import time
from pathlib import Path

try:
    import fcntl
except ImportError:          # Windows
    fcntl = None

WIN = os.name == "nt"
HEIM = Path.home()
EINSTELLUNG = HEIM / ".config" / "vorlesen" / "einstellung.json"
STIMMEN_ORDNER = HEIM / ".local" / "share" / "piper-voices"
LAUF = Path(os.environ.get("XDG_RUNTIME_DIR") or tempfile.gettempdir()) / "vorlesen"
PID_DATEI = LAUF / "sprecher.pid"
LETZTER = LAUF / "letzter.txt"

# Zweiter Stimmmotor: Qwen3-TTS auf der Grafikkarte, ebenfalls lokal.
# Er hat seine eigene Umgebung (venv-qwen) und laeuft als Dienst, weil das
# Laden des Modells viele Sekunden dauert (siehe qwen_dienst.py).
HIER = Path(__file__).resolve().parent
QWEN_ABLAGE = HIER / "qwen-stimmen"
QWEN_PYTHON = HIER / "venv-qwen" / "bin" / "python"
QWEN_DIENST = HIER / "qwen_dienst.py"
QWEN_SOCKEL = LAUF / "qwen.sock"

VORGABE = {"an": False, "stimme": "karl", "tempo": 1.0, "laut": 0.9, "laenge": 1500, "hoehe": 1.0, "gruss": ""}


# ── Unterschiede zwischen den Systemen ───────────────────────────────────
def sperre_nehmen(f, warten: bool = True) -> bool:
    """Dateisperre: Linux und macOS ueber flock, Windows ueber msvcrt (erstes Byte)."""
    while True:
        try:
            if fcntl is not None:
                fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
            else:
                import msvcrt  # noqa: PLC0415

                f.seek(0)
                msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)
            return True
        except OSError:
            if not warten:
                return False
            time.sleep(0.05)


def lebt(pid: int) -> bool:
    if not WIN:
        try:
            os.kill(pid, 0)
            return True
        except OSError:
            return False
    # Windows: os.kill(pid, 0) waere dort ein Strg+C an den Prozess.
    import ctypes  # noqa: PLC0415

    griff = ctypes.windll.kernel32.OpenProcess(0x1000, False, pid)
    if not griff:
        return False
    code = ctypes.c_ulong()
    gut = ctypes.windll.kernel32.GetExitCodeProcess(griff, ctypes.byref(code))
    ctypes.windll.kernel32.CloseHandle(griff)
    return bool(gut) and code.value == 259          # STILL_ACTIVE


def abgeloest() -> dict:
    """Popen-Angaben fuer einen Prozess, der ohne dieses Fenster weiterlaeuft."""
    if WIN:
        return {"creationflags": 0x00000200 | 0x08000000}   # eigene Gruppe, kein Konsolenfenster
    return {"start_new_session": True}


# ── Einstellung ──────────────────────────────────────────────────────────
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


def stimmen() -> dict[str, Path]:
    """Kurzname → Modell. „de_DE-thorsten-medium.onnx“ heisst „thorsten“."""
    gefunden: dict[str, Path] = {}
    if STIMMEN_ORDNER.is_dir():
        for onnx in sorted(STIMMEN_ORDNER.glob("*.onnx")):
            if not Path(str(onnx) + ".json").exists():
                continue
            teile = onnx.stem.split("-")
            name = teile[1] if len(teile) >= 2 else onnx.stem
            gefunden.setdefault(name, onnx)
    return gefunden


def qwen_stimmen() -> list[str]:
    """Entworfene Stimmen: je ein Ordner mit vorlage.wav und vorlage.txt."""
    if not (QWEN_PYTHON.exists() and QWEN_ABLAGE.is_dir()):
        return []
    return sorted(o.name for o in QWEN_ABLAGE.iterdir()
                  if (o / "vorlage.wav").exists() and (o / "vorlage.txt").exists())


# Ohne Grafikkarte sprechen dieselben acht Namen ueber Piper auf dem Prozessor:
# Name → (Piper-Modell, Sprecher-Nummer oder None).
ERSATZ = {
    "karl": ("karlsson", None), "jonas": ("thorsten", None), "max": ("pavoque", None),
    "gerri": ("mls", 10), "süsse": ("ramona", None), "resi": ("eva_k", None),
    "sarah": ("mls", 12), "tina": ("mls", 15),
}


def alle_stimmen() -> list[str]:
    qwen = qwen_stimmen()
    piper = stimmen()
    ersatz = [n for n, (kurz, _) in ERSATZ.items() if kurz in piper and n not in qwen]
    benutzt = {kurz for kurz, _ in ERSATZ.values()}
    rest = [n for n in piper if n not in qwen and n not in ersatz and n not in benutzt]
    return qwen + ersatz + rest


def status() -> dict:
    wert = lies()
    wert["stimmen"] = alle_stimmen()
    wert["spricht"] = sprecher_pid() is not None
    return wert


# ── Text saeubern ────────────────────────────────────────────────────────
# Vorgelesen wird der Fliesstext. Code, Tabellen und Pfade klingen
# vorgelesen nur nach Zeichensalat, deshalb fallen sie heraus.
def saeubern(text: str, laenge: int) -> str:
    text = re.sub(r"```.*?(```|\Z)", " ", text, flags=re.S)
    zeilen = []
    for zeile in text.splitlines():
        z = zeile.strip()
        if z.startswith("|") or re.fullmatch(r"[-=*_ ]{3,}", z):
            continue
        z = re.sub(r"^#{1,6}\s*", "", z)
        z = re.sub(r"^([-*+]|\d+[.)])\s+", "", z)
        z = re.sub(r"^>\s*", "", z)
        if z:
            # Ueberschrift oder Listenpunkt ohne Satzzeichen bekommt einen Punkt,
            # sonst liest die Stimme alles in einem Atemzug.
            zeilen.append(z if z[-1] in ".!?:;," else z + ".")
    text = " ".join(zeilen)
    text = re.sub(r"!\[[^\]]*\]\([^)]*\)", " ", text)
    text = re.sub(r"\[([^\]]+)\]\([^)]*\)", r"\1", text)
    text = re.sub(r"https?://\S+", " ", text)

    def code(m: re.Match) -> str:
        inhalt = m.group(1)
        # Pfade und Befehle weglassen, einzelne Namen behalten.
        if "/" in inhalt or "\\" in inhalt or " " in inhalt.strip() or len(inhalt) > 40:
            return " "
        return inhalt

    text = re.sub(r"`([^`]*)`", code, text)
    text = re.sub(r"[*_~]{1,3}", "", text)
    text = re.sub(r"[#<>{}\[\]|]", " ", text)
    text = re.sub(r"\s+([.,;:!?])", r"\1", text)
    text = re.sub(r"([.:;,])\1+", r"\1", text)
    text = re.sub(r"\s+", " ", text).strip()
    if len(text) > laenge:
        kurz = text[:laenge]
        ende = max(kurz.rfind(". "), kurz.rfind("! "), kurz.rfind("? "))
        text = (kurz[: ende + 1] if ende > laenge // 2 else kurz) + " Der Rest steht am Bildschirm."
    return text


def saetze(text: str) -> list[str]:
    return [s.strip() for s in re.split(r"(?<=[.!?:])\s+", text) if s.strip()]


# ── Sprecher (eigener Prozess) ───────────────────────────────────────────
def sprecher_pid() -> int | None:
    try:
        pid = int(PID_DATEI.read_text().strip())
        return pid if lebt(pid) else None
    except (OSError, ValueError):
        return None


def stopp() -> bool:
    pid = sprecher_pid()
    if pid is None:
        return False
    try:
        # Der Sprecher ist Fuehrer seiner Prozessgruppe; so faellt der
        # Abspieler mit, statt den Rest des Puffers noch auszuspielen.
        if WIN:      # /T nimmt den Abspieler mit
            subprocess.run(["taskkill", "/PID", str(pid), "/T", "/F"], capture_output=True, check=False)
        else:
            os.killpg(pid, signal.SIGTERM)
    except OSError:
        pass
    try:
        PID_DATEI.unlink()
    except OSError:
        pass
    return True


def merke(text: str) -> None:
    """Haelt den letzten Text fest, damit „nochmal“ ihn wiederholen kann —
    auch dann, wenn beim ersten Mal gar nicht gesprochen wurde (Schalter aus)."""
    if text:
        LAUF.mkdir(parents=True, exist_ok=True)
        LETZTER.write_text(text, encoding="utf-8")


def sprich(text: str, merken: bool = True) -> bool:
    """Startet den Sprecher abgeloest und kehrt sofort zurueck."""
    if not text:
        return False
    stopp()
    if merken:  # der Gruss soll „nochmal“ nicht ueberschreiben
        merke(text)
    LAUF.mkdir(parents=True, exist_ok=True)
    datei = LAUF / f"text-{os.getpid()}.txt"
    datei.write_text(text, encoding="utf-8")
    subprocess.Popen(
        [sys.executable, str(Path(__file__).resolve()), "_sprecher", str(datei)],
        stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        **abgeloest(),
    )
    return True


def abspieler(rate: int, laut: float) -> subprocess.Popen | None:
    for befehl in (
        ["pw-play", "--raw", "--rate", str(rate), "--channels", "1", "--format", "s16",
         "--volume", f"{laut:.3f}", "-"],
        ["paplay", "--raw", f"--rate={rate}", "--channels=1", "--format=s16le",
         f"--volume={int(laut * 65536)}", "/dev/stdin"],
        ["aplay", "-q", "-t", "raw", "-r", str(rate), "-c", "1", "-f", "S16_LE", "-"],
        # ffplay gibt es auch auf macOS (brew install ffmpeg) — dort fehlen die drei oben.
        ["ffplay", "-nodisp", "-autoexit", "-loglevel", "quiet", "-f", "s16le",
         "-ar", str(rate), "-ch_layout", "mono", "-af", f"volume={laut:.3f}", "-i", "-"],
    ):
        try:
            return subprocess.Popen(befehl, stdin=subprocess.PIPE,
                                    stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                    **({"creationflags": 0x08000000} if WIN else {}))
        except OSError:
            continue
    # macOS und Windows: keines der Programme oben ist dabei. afplay (macOS) und winsound
    # (Windows) gehoeren zum System, spielen aber nur Dateien — ein Zwischenschritt sammelt
    # den Ton und spielt ihn dann ab.
    if sys.platform == "darwin" or WIN:
        try:
            return subprocess.Popen(
                [sys.executable, str(Path(__file__).resolve()), "_afplay", str(rate), f"{laut:.3f}"],
                stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                **({"creationflags": 0x08000000} if WIN else {}))
        except OSError:
            pass
    return None


def afplay(rate: int, laut: float) -> int:
    """Rohton (16 Bit, Mono) von der Eingabe in eine WAV-Datei, dann mit afplay abspielen."""
    import wave
    ton = sys.stdin.buffer.read()
    if not ton:
        return 0
    if WIN and laut < 0.999:     # winsound kennt keine Lautstaerke: den Ton selbst leiser rechnen
        import array  # noqa: PLC0415

        werte = array.array("h")
        werte.frombytes(ton[: len(ton) // 2 * 2])
        ton = array.array("h", (int(w * laut) for w in werte)).tobytes()
    LAUF.mkdir(parents=True, exist_ok=True)
    datei = LAUF / f"ton-{os.getpid()}.wav"
    try:
        with wave.open(str(datei), "wb") as w:
            w.setnchannels(1)
            w.setsampwidth(2)
            w.setframerate(rate)
            w.writeframes(ton)
        # Nur fuer Pruefungen ohne Lautsprecher: den fertigen Ton zusaetzlich ablegen.
        if os.environ.get("VORLESEN_TON_NACH"):
            import shutil  # noqa: PLC0415

            shutil.copyfile(datei, os.environ["VORLESEN_TON_NACH"])
        if WIN:
            import winsound  # noqa: PLC0415

            try:
                winsound.PlaySound(str(datei), winsound.SND_FILENAME)
            except RuntimeError:       # kein Ausgabegeraet
                return 5
            return 0
        return subprocess.call(["afplay", "-v", f"{laut:.3f}", str(datei)])
    finally:
        try:
            datei.unlink()
        except OSError:
            pass


# ── Qwen-Dienst ──────────────────────────────────────────────────────────
def qwen_lebt() -> bool:
    try:
        with socket.socket(socket.AF_UNIX) as probe:
            probe.settimeout(1)
            probe.connect(str(QWEN_SOCKEL))
        return True
    except OSError:
        return False


def qwen_bereit(warte: float = 120.0) -> bool:
    """Startet den Dienst bei Bedarf und wartet, bis das Modell geladen ist."""
    if qwen_lebt():
        return True
    kind = subprocess.Popen(
        [str(QWEN_PYTHON), str(QWEN_DIENST)],
        stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        **abgeloest(),  # eigene Gruppe: „stopp“ darf den Dienst nicht mitreissen
    )
    ende = time.time() + warte
    while time.time() < ende:
        if qwen_lebt():
            return True
        if kind.poll() is not None:  # gestorben, z. B. zu wenig Grafikspeicher
            return False
        time.sleep(0.5)
    return False


def qwen_stuecke(text: str, stimme: str):
    """Liefert (Abtastrate, Ton) Stueck fuer Stueck, so wie der Dienst rechnet.
    Bricht bei einem Fehler still ab."""
    try:
        with socket.socket(socket.AF_UNIX) as leitung:
            leitung.settimeout(60)
            leitung.connect(str(QWEN_SOCKEL))
            leitung.sendall(json.dumps({"text": text, "stimme": stimme}).encode() + b"\n")

            def lies_genau(anzahl: int) -> bytes:
                teile = bytearray()
                while len(teile) < anzahl:
                    stueck = leitung.recv(min(1 << 20, anzahl - len(teile)))
                    if not stueck:
                        raise OSError("Verbindung zu frueh zu")
                    teile += stueck
                return bytes(teile)

            while True:
                rate, laenge = struct.unpack("<II", lies_genau(8))
                if rate == 0 or laenge == 0:
                    return
                yield rate, lies_genau(laenge)
    except OSError:
        return


def bloecke(text: str, groesse: int = 220) -> list[str]:
    """Der erste Satz allein (schneller erster Ton), danach Saetze gebuendelt —
    in groesseren Stuecken betont das Modell natuerlicher."""
    alle = saetze(text)
    if not alle:
        return []
    fertig, lauf = [alle[0]], ""
    for satz in alle[1:]:
        if lauf and len(lauf) + len(satz) > groesse:
            fertig.append(lauf)
            lauf = satz
        else:
            lauf = (lauf + " " + satz).strip()
    if lauf:
        fertig.append(lauf)
    return fertig


def sprecher_qwen(text: str, wert: dict) -> bool:
    """True, wenn gesprochen wurde. False = Dienst nicht da, dann spricht Piper."""
    if not qwen_bereit():
        return False
    stimme = str(wert["stimme"])
    laut = min(1.0, max(0.0, float(wert["laut"])))
    # Dieses Modell kennt weder Tempo noch Stimmlage; beides wirkt hier
    # gemeinsam ueber die Abspielgeschwindigkeit.
    faktor = (min(1.5, max(0.7, float(wert.get("hoehe", 1.0))))
              * min(2.0, max(0.5, float(wert["tempo"]))))
    spieler = None
    for block in bloecke(text):
        for rate, ton in qwen_stuecke(block, stimme):
            if spieler is None:
                spieler = abspieler(int(rate * faktor), laut)
                if spieler is None or spieler.stdin is None:
                    return False
            spieler.stdin.write(ton)
            spieler.stdin.flush()
    if spieler is None or spieler.stdin is None:
        return False
    spieler.stdin.close()
    spieler.wait()
    return True


# Eine Sprech-Reihe fuer den ganzen Rechner: wer spricht, haelt die Sperrdatei; der Naechste
# wartet. So reden mehrere Programme nicht uebereinander.
SPRECH_SPERRE = Path(tempfile.gettempdir()) / "bd-sprechen.sperre"
_SPERRE_OFFEN = None


def sprech_reihe(hoechstens: float = 240.0) -> None:
    """Anstehen, bis niemand mehr spricht. Die Sperre gilt bis zum Ende dieses Prozesses."""
    global _SPERRE_OFFEN
    try:
        f = SPRECH_SPERRE.open("a+b")
    except OSError:
        return
    ende = time.monotonic() + hoechstens
    while time.monotonic() < ende and not sperre_nehmen(f, warten=False):
        time.sleep(0.15)
    _SPERRE_OFFEN = f


def sprecher(datei: Path) -> int:
    """Laeuft abgeloest: Stimme laden, Satz fuer Satz rechnen und abspielen."""
    LAUF.mkdir(parents=True, exist_ok=True)
    PID_DATEI.write_text(str(os.getpid()))
    try:
        text = datei.read_text(encoding="utf-8")
        datei.unlink(missing_ok=True)
        try:      # Zahlen sprechbar machen (Betraege mit Cent, „Komma“, Datum) — Datei liegt daneben
            from sprechtext import sprechbar  # noqa: PLC0415

            text = sprechbar(text)
        except ImportError:
            pass
        wert = lies()
        sprech_reihe()
        if str(wert["stimme"]) in qwen_stimmen() and sprecher_qwen(text, wert):
            return 0
        vorhanden = stimmen()
        # Ohne die gewaehlte Stimme (Qwen-Stimme, aber keine Grafikkarte): die beste Piper-Stimme
        # nehmen (Thorsten, „high“), nicht die erste der Liste — das waere die kleinste.
        kurz, sprecher_nr = ERSATZ.get(str(wert["stimme"]), (str(wert["stimme"]), None))
        modell = vorhanden.get(kurz)
        if modell is None:
            sprecher_nr = None
            modell = vorhanden.get("thorsten") or next(iter(vorhanden.values()), None)
        if modell is None:
            return 3
        try:
            from piper_tts import PiperVoice, SynthesisConfig  # noqa: PLC0415
        except ImportError:  # aeltere Fassungen heissen noch „piper“
            from piper import PiperVoice, SynthesisConfig  # noqa: PLC0415

        stimme = PiperVoice.load(str(modell))
        tempo = min(2.0, max(0.5, float(wert["tempo"])))
        # length_scale dehnt die Laute: groesser = langsamer, also Kehrwert.
        # Stimmlage: Piper kennt keine Tonhoehe. Deshalb wird der Ton schneller
        # abgespielt (heller) und dafuer um denselben Faktor langsamer
        # gerechnet — das Sprechtempo bleibt, nur die Lage steigt.
        hoehe = min(1.5, max(0.7, float(wert.get("hoehe", 1.0))))
        einstellung = SynthesisConfig(length_scale=hoehe / tempo, speaker_id=sprecher_nr)
        laut = min(1.0, max(0.0, float(wert["laut"])))
        spieler = abspieler(int(stimme.config.sample_rate * hoehe), laut)
        if spieler is None or spieler.stdin is None:
            return 4
        # Satzweise, damit der erste Ton nach einer halben Sekunde kommt und
        # nicht erst, wenn die ganze Antwort gerechnet ist.
        for satz in saetze(text):
            for stueck in stimme.synthesize(satz, einstellung):
                spieler.stdin.write(stueck.audio_int16_bytes)
            spieler.stdin.flush()
        spieler.stdin.close()
        spieler.wait()
        return 0
    except BrokenPipeError:
        return 0
    finally:
        try:
            if PID_DATEI.read_text().strip() == str(os.getpid()):
                PID_DATEI.unlink()
        except OSError:
            pass


# ── Stop-Hook von Claude Code ────────────────────────────────────────────
def letzte_antwort(daten: dict) -> str:
    text = daten.get("last_assistant_message")
    if isinstance(text, str) and text.strip():
        return text
    # Aeltere Fassungen liefern nur den Pfad zum Verlauf (JSONL).
    try:
        zeilen = Path(str(daten.get("transcript_path") or "")).read_text(encoding="utf-8").splitlines()
    except OSError:
        return ""
    for zeile in reversed(zeilen):
        try:
            eintrag = json.loads(zeile)
        except ValueError:
            continue
        if eintrag.get("type") != "assistant":
            continue
        teile = (eintrag.get("message") or {}).get("content") or []
        text = "\n".join(t.get("text", "") for t in teile
                         if isinstance(t, dict) and t.get("type") == "text")
        if text.strip():
            return text
    return ""


# ── Befehle ──────────────────────────────────────────────────────────────
def zahl(wert: str, von: float, bis: float) -> float | None:
    try:
        z = float(wert.replace(",", "."))
    except ValueError:
        return None
    return z if von <= z <= bis else None


def haupt(arg: list[str]) -> int:
    befehl = arg[0] if arg else "status"
    rest = arg[1:]
    wert = lies()
    if WIN:      # Windows nimmt sonst die Zeichentabelle des Fensters, Claude und opencode schicken UTF-8
        for strom in (sys.stdin, sys.stdout):
            try:
                strom.reconfigure(encoding="utf-8")
            except (AttributeError, ValueError):
                pass

    if befehl == "_sprecher" and rest:
        return sprecher(Path(rest[0]))
    if befehl == "_afplay" and len(rest) == 2:
        return afplay(int(rest[0]), float(rest[1]))

    if befehl in ("an", "aus", "um"):
        wert["an"] = (not wert["an"]) if befehl == "um" else befehl == "an"
        schreib(wert)
        if not wert["an"]:
            stopp()
        print("Vorlesen ist " + ("AN" if wert["an"] else "AUS"))
        return 0
    if befehl == "status":
        print(json.dumps(status(), ensure_ascii=False))
        return 0
    if befehl == "stopp":
        print("abgebrochen" if stopp() else "es spricht niemand")
        return 0
    if befehl == "stimmen":
        piper = stimmen()
        for name in alle_stimmen():
            woher = "Qwen3-TTS (Grafikkarte)" if name in qwen_stimmen() else f"Piper  {piper[name].name}"
            print(("* " if name == wert["stimme"] else "  ") + f"{name:10} {woher}")
        return 0
    if befehl == "stimme" and rest:
        if rest[0] not in alle_stimmen():
            print(f"Stimme „{rest[0]}“ gibt es nicht. Vorhanden: {', '.join(alle_stimmen())}")
            return 1
        wert["stimme"] = rest[0]
        schreib(wert)
        print(f"Stimme: {rest[0]}")
        if str(wert.get("gruss") or "").strip():
            sprich(str(wert["gruss"]), merken=False)
        return 0
    if befehl == "gruss":
        neu = " ".join(rest).strip()
        wert["gruss"] = "" if neu.lower() in ("", "aus", "kein", "keiner") else neu[:200]
        schreib(wert)
        print(f"Gruss: {wert['gruss'] or '(keiner)'}")
        return 0
    if befehl in ("tempo", "laut", "laenge", "hoehe") and rest:
        grenzen = {"tempo": (0.5, 2.0), "laut": (0.0, 1.0), "laenge": (100, 20000), "hoehe": (0.7, 1.5)}[befehl]
        z = zahl(rest[0], *grenzen)
        if z is None:
            print(f"{befehl}: Wert zwischen {grenzen[0]} und {grenzen[1]}")
            return 1
        wert[befehl] = int(z) if befehl == "laenge" else round(z, 2)
        schreib(wert)
        print(f"{befehl}: {wert[befehl]}")
        return 0
    if befehl == "sag" and rest:
        return 0 if sprich(saeubern(" ".join(rest), 20000)) else 1
    if befehl == "probe":
        # Nacheinander, im Vordergrund: jede Stimme stellt sich vor.
        alt = wert["stimme"]
        for name in alle_stimmen():
            wert["stimme"] = name
            schreib(wert)
            print(name, flush=True)
            LAUF.mkdir(parents=True, exist_ok=True)
            datei = LAUF / f"probe-{os.getpid()}.txt"
            datei.write_text(f"Hallo, ich bin {name}. So klinge ich, wenn ich dir eine Antwort vorlese.",
                             encoding="utf-8")
            sprecher(datei)
        wert["stimme"] = alt
        schreib(wert)
        return 0
    if befehl == "nochmal":
        try:
            text = LETZTER.read_text(encoding="utf-8")
        except OSError:
            print("Es gibt noch nichts zum Wiederholen")
            return 1
        sprich(text)
        print("lese noch einmal vor")
        return 0
    if befehl in ("text", "haken"):
        roh = sys.stdin.read()
        if befehl == "haken":
            try:
                roh = letzte_antwort(json.loads(roh))
            except ValueError:
                return 0
        text = saeubern(roh, int(wert["laenge"]))
        # Dieselbe Antwort kann zweimal ankommen (opencode: Fenster-Teil und
        # Server-Teil). Die zweite binnen 20 Sekunden wird uebergangen, sonst
        # wuerde sie die laufende Ansage abbrechen und von vorn beginnen.
        # Pruefen und Merken unter einer Sperre: beide Meldungen kommen fast
        # gleichzeitig, ohne Sperre saehen beide „noch nicht gesprochen“
        # (gemessen am 28.12.2026: zwei Ansagen im Abstand von einer Sekunde).
        LAUF.mkdir(parents=True, exist_ok=True)
        with (LAUF / "sperre").open("w") as sperre:
            sperre_nehmen(sperre)
            try:
                doppelt = (LETZTER.read_text(encoding="utf-8") == text
                           and time.time() - LETZTER.stat().st_mtime < 20)
            except OSError:
                doppelt = False
            if doppelt:
                return 0
            merke(text)
        if wert["an"]:
            sprich(text)
        return 0

    print(__doc__)
    return 0 if befehl in ("hilfe", "-h", "--help") else 1


if __name__ == "__main__":
    sys.exit(haupt(sys.argv[1:]))
