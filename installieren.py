#!/usr/bin/env python3
"""Installer fuer „vorlesen“ — Sprachausgabe fuer Claude Code und opencode.

Nur Standardbibliothek, damit er auf einem frischen Rechner laeuft.

    python3 installieren.py              alles, was auf diesem Rechner geht
    python3 installieren.py --ohne-qwen  nur die kleine Piper-Stimme (CPU)
    python3 installieren.py --mit-entwurf  dazu das grosse Modell zum Entwerfen
                                           neuer Stimmen (4,3 GB)
    python3 installieren.py --pruefen    nichts aendern, nur zeigen, was da ist

Was er einrichtet:
  1. Programm nach ~/.local/share/vorlesen (falls nicht schon dort)
  2. kleine Umgebung (venv) mit Piper und die Piper-Stimmen fuer Rechner ohne Grafikkarte
  3. Befehl ~/.local/bin/vorlesen
  4. mit NVIDIA-Karte: Umgebung venv-qwen (faster-qwen3-tts, transformers
     fest auf 5.15.1) und das Sprechmodell Qwen3-TTS 0.6B (2,4 GB)
  5. Claude Code: Bedienfeld nach ~/.claude/skills/vorlesen
  6. opencode: Eintrag in cli.json (Fenster-Teil) und opencode.jsonc (Server-Teil)

Geprueft ist der Weg auf Linux (Arch, RTX 4060 Ti) am 28.12.2026. macOS
laeuft nur mit der Piper-Stimme und ist ungeprueft. Windows wird nicht
unterstuetzt (das Programm braucht Unix-Sockets und Prozessgruppen); unter
WSL gilt der Linux-Weg.
"""

from __future__ import annotations

import json
import os
import platform
import shutil
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

HEIM = Path.home()
QUELLE = Path(__file__).resolve().parent
ZIEL = HEIM / ".local" / "share" / "vorlesen"
STIMMEN = HEIM / ".local" / "share" / "piper-voices"
WIN = platform.system() == "Windows"
BEFEHL = HEIM / ".local" / "bin" / ("vorlesen.cmd" if WIN else "vorlesen")


def vpy(umgebung: Path) -> Path:
    """Das Python einer Umgebung: unter Windows Scripts\\python.exe, sonst bin/python."""
    return umgebung / "Scripts" / "python.exe" if WIN else umgebung / "bin" / "python"


def befehl_schreiben(ziel: Path, umgebung: str, programm_datei: str, wozu: str) -> None:
    """Der Startbefehl in ~/.local/bin: unter Windows eine .cmd, sonst ein sh-Skript."""
    ziel.parent.mkdir(parents=True, exist_ok=True)
    if WIN:
        ziel.write_text(
            "@echo off\r\n"
            f"rem {wozu}\r\n"
            f'"%USERPROFILE%\\.local\\share\\vorlesen\\{umgebung}\\Scripts\\python.exe" '
            f'"%USERPROFILE%\\.local\\share\\vorlesen\\{programm_datei}" %*\r\n', encoding="utf-8", newline="")
        return
    ziel.write_text(
        "#!/bin/sh\n"
        f"# {wozu}\n"
        f'exec "$HOME/.local/share/vorlesen/{umgebung}/bin/python" '
        f'"$HOME/.local/share/vorlesen/{programm_datei}" "$@"\n', encoding="utf-8")
    ziel.chmod(0o755)


def pfad_windows() -> None:
    """~/.local/bin in den Suchpfad des Benutzers (Windows), wenn es dort fehlt."""
    ordner = str(HEIM / ".local" / "bin")
    skript = ("$p=[Environment]::GetEnvironmentVariable('Path','User'); "
              f"if (-not ($p -split ';' -contains '{ordner}')) "
              f"{{ [Environment]::SetEnvironmentVariable('Path', ($p.TrimEnd(';') + ';{ordner}'), 'User'); 'neu' }}")
    try:
        r = subprocess.run(["powershell", "-NoProfile", "-Command", skript], capture_output=True, text=True, timeout=60)
        if "neu" in r.stdout:
            sag("  Suchpfad: " + ordner + " eingetragen (gilt ab dem naechsten Fenster)")
    except (OSError, subprocess.TimeoutExpired):
        sag("  Suchpfad: liess sich nicht eintragen — " + ordner + " von Hand in PATH aufnehmen")
PIPER_BASIS = "https://huggingface.co/rhasspy/piper-voices/resolve/main/de/de_DE"
# Die Piper-Modelle hinter den acht Namen (siehe ERSATZ in vorlesen.py), zusammen rund 330 MB.
PIPER_STIMMEN = ("thorsten/medium/de_DE-thorsten-medium", "karlsson/low/de_DE-karlsson-low",
                 "pavoque/low/de_DE-pavoque-low", "ramona/low/de_DE-ramona-low",
                 "eva_k/x_low/de_DE-eva_k-x_low", "mls/medium/de_DE-mls-medium")
SPRECHMODELL = "Qwen/Qwen3-TTS-12Hz-0.6B-Base"
ENTWURFSMODELL = "Qwen/Qwen3-TTS-12Hz-1.7B-VoiceDesign"

# Was aus dem Projektordner mitgeht. Umgebungen, Sicherungen und der
# Zwischenspeicher bleiben draussen.
DATEIEN = ["vorlesen.py", "sprechtext.py", "diktat.py", "qwen_dienst.py", "qwen_entwurf.py", "qwen_holen.sh",
           "qwen_messen.py", "akzentrunde.sh", "installieren.py", "installieren.sh",
           "installieren.command", "installieren.bat", "README.md", ".gitignore"]
ORDNER = ["opencode", "claude", "qwen-stimmen", "lauschen"]

NUR_PRUEFEN = "--pruefen" in sys.argv
OHNE_QWEN = "--ohne-qwen" in sys.argv
MIT_ENTWURF = "--mit-entwurf" in sys.argv


def sag(text: str) -> None:
    print(text, flush=True)


def lauf(befehl: list[str], **mehr) -> int:
    return subprocess.run(befehl, **mehr).returncode


def sichern(datei: Path) -> None:
    if datei.exists():
        shutil.copy2(datei, datei.with_name(datei.name + ".vor-" + time.strftime("%Y%m%d-%H%M%S")))


# ── 1 Programm ───────────────────────────────────────────────────────────
def programm() -> None:
    if QUELLE == ZIEL:
        sag("1 Programm: liegt schon in " + str(ZIEL))
        return
    if NUR_PRUEFEN:
        sag("1 Programm: wuerde nach " + str(ZIEL) + " kopiert")
        return
    ZIEL.mkdir(parents=True, exist_ok=True)
    for name in DATEIEN:
        if (QUELLE / name).exists():
            shutil.copy2(QUELLE / name, ZIEL / name)
    for name in ORDNER:
        if not (QUELLE / name).is_dir():
            continue
        # Vorhandene Stimmen bleiben: nur Fehlendes kommt dazu.
        shutil.copytree(QUELLE / name, ZIEL / name, dirs_exist_ok=True,
                        ignore=shutil.ignore_patterns("*.vor-*", "__pycache__"))
    sag("1 Programm: nach " + str(ZIEL) + " kopiert")


# ── Diktat: Spracheingabe, lokal mit Whisper ─────────────────────────────
def diktat() -> None:
    python = vpy(ZIEL / "venv-diktat")
    ziel = HEIM / ".local" / "bin" / ("diktat.cmd" if WIN else "diktat")
    if NUR_PRUEFEN:
        sag(f"  Diktat: Umgebung {'da' if python.exists() else 'fehlt'}, Befehl {'da' if ziel.exists() else 'fehlt'}")
        return
    mac = platform.system() == "Darwin" or WIN      # beide nehmen selbst auf (sounddevice)
    if not mac and not shutil.which("pw-record"):
        sag("  Diktat: uebersprungen — pw-record (PipeWire) fehlt, ohne das gibt es keine Aufnahme")
        return
    if not python.exists():
        lauf([sys.executable, "-m", "venv", str(ZIEL / "venv-diktat")])
    # macOS: kein PipeWire, das Programm nimmt selbst auf (sounddevice).
    if lauf([str(python), "-m", "pip", "install", "-q", "faster-whisper"] + (["sounddevice"] if mac else [])) != 0:
        sag("  Diktat: faster-whisper liess sich nicht einrichten — Vorlesen geht trotzdem")
        return
    befehl_schreiben(ziel, "venv-diktat", "diktat.py", "Diktat: lokale Spracheingabe (Whisper) fuer Claude Code und opencode.")
    sag("  Diktat: eingerichtet (das Modell kommt beim ersten Sprechen, einmalig aus dem Netz)")


# ── 2 Piper ──────────────────────────────────────────────────────────────
def piper() -> None:
    python = vpy(ZIEL / "venv")
    if NUR_PRUEFEN:
        sag(f"2 Piper: Umgebung {'da' if python.exists() else 'fehlt'}, "
            f"Stimme {'da' if list(STIMMEN.glob('*.onnx')) else 'fehlt'}")
        return
    if not python.exists():
        lauf([sys.executable, "-m", "venv", str(ZIEL / "venv")])
    lauf([str(python), "-m", "pip", "install", "-q", "piper-tts"])
    STIMMEN.mkdir(parents=True, exist_ok=True)
    geholt = 0
    for pfad in PIPER_STIMMEN:
        name = pfad.rsplit("/", 1)[1]
        try:
            for endung in (".onnx.json", ".onnx"):
                ziel = STIMMEN / (name + endung)
                if not ziel.exists() or ziel.stat().st_size == 0:
                    urllib.request.urlretrieve(f"{PIPER_BASIS}/{pfad}{endung}", ziel)
            geholt += 1
        except OSError as fehler:
            sag(f"  Piper-Stimme {name} liess sich nicht holen ({fehler})")
    sag(f"2 Piper: Umgebung und {geholt} von {len(PIPER_STIMMEN)} Piper-Stimmen eingerichtet")


# ── 3 Befehl ─────────────────────────────────────────────────────────────
def befehl() -> None:
    if NUR_PRUEFEN:
        sag(f"3 Befehl: {BEFEHL} {'da' if BEFEHL.exists() else 'fehlt'}")
        return
    befehl_schreiben(BEFEHL, "venv", "vorlesen.py", "Vorlesen: lokale Sprachausgabe fuer Claude Code und opencode.")
    if WIN:
        sag("3 Befehl: " + str(BEFEHL))
        pfad_windows()
        return      # Windows spielt ueber winsound, das zu Python gehoert
    hinweis = "" if str(BEFEHL.parent) in os.environ.get("PATH", "") else \
        "  (Achtung: ~/.local/bin steht nicht im PATH)"
    sag("3 Befehl: " + str(BEFEHL) + hinweis)
    # macOS spielt ueber afplay, das zum System gehoert.
    if not any(shutil.which(p) for p in ("pw-play", "paplay", "aplay", "ffplay", "afplay")):
        sag("  Achtung: kein Abspieler gefunden (pw-play, paplay, aplay oder ffplay). "
            "macOS: brew install ffmpeg")


# ── 4 Qwen ───────────────────────────────────────────────────────────────
def python_fuer_qwen() -> str | None:
    """faster-qwen3-tts ist mit Python 3.10–3.12 geprueft, nicht mit 3.14."""
    for name in ("python3.11", "python3.12", "python3.10"):
        pfad = shutil.which(name) or str(HEIM / ".local" / "bin" / name)
        if Path(pfad).exists():
            return pfad
    return None


def qwen() -> None:
    if OHNE_QWEN:
        sag("4 Qwen: uebersprungen (--ohne-qwen)")
        return
    if WIN:
        sag("4 Qwen: die Grafikkarten-Stimmen gibt es unter Windows noch nicht — es bleibt bei den Piper-Stimmen")
        return
    if not shutil.which("nvidia-smi"):
        sag("4 Qwen: keine NVIDIA-Karte gefunden — es bleibt bei der Piper-Stimme")
        return
    python = ZIEL / "venv-qwen" / "bin" / "python"
    if NUR_PRUEFEN:
        sag(f"4 Qwen: Umgebung {'da' if python.exists() else 'fehlt'}")
        return
    if not python.exists():
        if shutil.which("uv"):
            lauf(["uv", "venv", "-q", "--python", "3.11", str(ZIEL / "venv-qwen")])
        else:
            basis = python_fuer_qwen()
            if basis is None:
                sag("4 Qwen: kein Python 3.10–3.12 gefunden und kein uv — bitte uv installieren "
                    "(https://docs.astral.sh/uv/) und den Installer noch einmal starten")
                return
            lauf([basis, "-m", "venv", str(ZIEL / "venv-qwen")])
    pakete = ["faster-qwen3-tts", "soundfile", "transformers==5.15.1"]
    if shutil.which("uv"):
        rc = lauf(["uv", "pip", "install", "-q", "--python", str(python), *pakete])
    else:
        rc = lauf([str(python), "-m", "pip", "install", "-q", *pakete])
    if rc != 0:
        sag("4 Qwen: Pakete liessen sich nicht installieren — es bleibt bei der Piper-Stimme")
        return
    umgebung = dict(os.environ, HF_HUB_DISABLE_XET="1", HF_HUB_DOWNLOAD_TIMEOUT="30")
    modelle = [SPRECHMODELL] + ([ENTWURFSMODELL] if MIT_ENTWURF else [])
    for modell in modelle:
        sag(f"  hole {modell} …")
        for _ in range(40):  # bricht die Leitung ab, wird fortgesetzt
            if lauf([str(ZIEL / "venv-qwen" / "bin" / "hf"), "download", modell],
                    env=umgebung, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL) == 0:
                break
            time.sleep(3)
        else:
            sag(f"  {modell} liess sich nicht holen")
    sag("4 Qwen: Umgebung und Sprechmodell eingerichtet")


# ── 5 Claude Code ────────────────────────────────────────────────────────
def claude() -> None:
    quelle = ZIEL / "claude"
    ziel = HEIM / ".claude" / "skills" / "vorlesen"
    if NUR_PRUEFEN:
        sag(f"5 Claude Code: Bedienfeld {'da' if ziel.exists() else 'fehlt'}")
        return
    if not quelle.is_dir():
        sag("5 Claude Code: Ordner claude/ fehlt im Projekt")
        return
    shutil.copytree(quelle, ziel, dirs_exist_ok=True)
    sag("5 Claude Code: Bedienfeld nach " + str(ziel) + " (Befehl /vorlesen)")


# ── 6 opencode ───────────────────────────────────────────────────────────
def opencode() -> None:
    ordner = HEIM / ".config" / "opencode"
    eintrag = str(ZIEL / "opencode")
    if not ordner.is_dir():
        sag("6 opencode: nicht eingerichtet auf diesem Rechner — uebersprungen")
        return
    # Fenster-Teil: cli.json ist reines JSON.
    cli = ordner / "cli.json"
    try:
        daten = json.loads(cli.read_text(encoding="utf-8")) if cli.exists() else {}
    except ValueError:
        daten = None
    if daten is None:
        sag("6 opencode: cli.json ist nicht lesbar — bitte von Hand eintragen: " + eintrag)
    elif eintrag in daten.get("plugins", []):
        sag("6 opencode: Fenster-Teil steht schon in cli.json")
    elif not NUR_PRUEFEN:
        sichern(cli)
        daten.setdefault("plugins", []).append(eintrag)
        cli.write_text(json.dumps(daten, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        sag("6 opencode: Fenster-Teil in cli.json eingetragen")
    # Server-Teil: opencode.jsonc darf Kommentare haben, deshalb wird der
    # Eintrag als Text in die Liste "plugin" gesetzt, nicht neu geschrieben.
    haupt = ordner / "opencode.jsonc"
    if not haupt.exists() and (ordner / "opencode.json").exists():
        haupt = ordner / "opencode.json"
    if not haupt.exists():
        sag("  opencode.jsonc fehlt — Server-Teil (Vorlesen ohne Fenster) nicht eingetragen")
        return
    text = haupt.read_text(encoding="utf-8")
    if eintrag in text:
        sag("  Server-Teil steht schon in opencode.jsonc")
        return
    if NUR_PRUEFEN:
        sag("  Server-Teil fehlt in opencode.jsonc")
        return
    import re  # noqa: PLC0415
    treffer = re.search(r'"plugin"\s*:\s*\[', text)
    sichern(haupt)
    if treffer:
        stelle = treffer.end()
        leer = text[stelle:].lstrip().startswith("]")
        neu = text[:stelle] + f'\n    "{eintrag}"' + ("\n  " if leer else ",") + text[stelle:]
    else:
        stelle = text.index("{") + 1
        neu = text[:stelle] + f'\n  "plugin": [\n    "{eintrag}"\n  ],' + text[stelle:]
    haupt.write_text(neu, encoding="utf-8")
    sag("  Server-Teil in opencode.jsonc eingetragen (liest auch ohne Fenster vor)")


# ── 7 Lauschen ───────────────────────────────────────────────────────────
def lauschen() -> None:
    quelle = ZIEL / "lauschen" / "lausch.py"
    ziel = HEIM / ".local" / "share" / "lauschen" / "lausch.py"
    kurz = HEIM / ".local" / "bin" / "lausch"
    if platform.system() != "Linux":
        sag("7 Lauschen: nur unter Linux (braucht pactl und parec) — uebersprungen")
        return
    if NUR_PRUEFEN:
        sag(f"7 Lauschen: {kurz} {'da' if kurz.exists() else 'fehlt'}")
        return
    if not quelle.exists():
        sag("7 Lauschen: Ordner lauschen/ fehlt im Projekt")
        return
    ziel.parent.mkdir(parents=True, exist_ok=True)
    if ziel.exists() and ziel.read_bytes() != quelle.read_bytes():
        sichern(ziel)
    shutil.copy2(quelle, ziel)
    ziel.chmod(0o755)
    kurz.parent.mkdir(parents=True, exist_ok=True)
    kurz.write_text(
        "#!/bin/sh\n"
        "# Lauschen: Dauer-Mithoeren auf der Analogleitung (PCM2902) und am Digitalausgang.\n"
        'exec /usr/bin/python3 "$HOME/.local/share/lauschen/lausch.py" "$@"\n', encoding="utf-8")
    kurz.chmod(0o755)
    fehlt = [p for p in ("pactl", "parec") if not shutil.which(p)]
    sag("7 Lauschen: " + str(kurz) + (("  (Achtung: fehlt: " + ", ".join(fehlt) + ")") if fehlt else ""))


def haupt() -> int:
    system = platform.system()
    sag(f"vorlesen — Installer ({system})")
    if system == "Windows":
        sag("Windows: Piper-Stimmen, Ton ueber winsound, Diktat ueber sounddevice.")
    if system == "Darwin":
        sag("macOS: ungeprueft; ohne NVIDIA-Karte laeuft nur die Piper-Stimme.")
    programm()
    piper()
    befehl()
    diktat()
    qwen()
    claude()
    opencode()
    lauschen()
    sag("Fertig. Einschalten: vorlesen an   ·   Stimmen: vorlesen stimmen   ·   Probe: vorlesen probe")
    return 0


if __name__ == "__main__":
    sys.exit(haupt())
