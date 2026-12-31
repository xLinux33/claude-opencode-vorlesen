# vorlesen

Liest Antworten von **Claude Code** und **opencode** laut vor — rein lokal.
Kein Text verlässt den Rechner: keine Cloud-Stimme, kein edge-tts.

Standard ist **aus**. Gesprochen wird nur, wenn eingeschaltet wurde.

## Stimmen

Acht Stimmen: **karl, jonas, max, gerri, süsse, resi, sarah, tina**. Mit NVIDIA-Karte spricht
Qwen3-TTS sie mit Betonung und Gefühl; ohne Grafikkarte springt unter demselben Namen eine
Piper-Stimme auf dem Prozessor ein. Eigene Stimmen: ein Ordner mit `vorlage.wav` und
`vorlage.txt` in `qwen-stimmen/`.

## Installieren

| System | Start | Stand |
|---|---|---|
| Linux | `./installieren.sh` | geprüft (Arch, RTX 4060 Ti, 28.12.2026) |
| macOS | Doppelklick auf `installieren.command` | geprüft (MacBook Air M2, 31.12.2026); Piper-Stimmen, Ton über afplay, Diktat über sounddevice |
| Windows | `installieren.bat` | nur über WSL; nativ läuft das Programm nicht |

```
git clone <dieses Repo> ~/.local/share/vorlesen
cd ~/.local/share/vorlesen
./installieren.sh                # alles, was der Rechner kann
./installieren.sh --ohne-qwen    # nur die Piper-Stimmen (ohne Grafikkarte)
./installieren.sh --mit-entwurf  # dazu das Modell zum Entwerfen neuer Stimmen (4,3 GB)
./installieren.sh --pruefen      # nichts ändern, nur zeigen, was da ist
```

Der Installer richtet ein: die Umgebung für Piper samt sechs Piper-Modellen, den Befehl
`~/.local/bin/vorlesen`, mit NVIDIA-Karte die Umgebung `venv-qwen` und das
Sprechmodell, das Bedienfeld für Claude Code (`~/.claude/skills/vorlesen`) und die
Einträge für opencode (`cli.json` und `opencode.jsonc`, jeweils mit Sicherung).

Platzbedarf mit Grafikkarte: etwa 6,3 GB Umgebung, 2,4 GB Sprechmodell, wahlweise
4,3 GB Entwurfsmodell. Ohne Grafikkarte: etwa 0,3 GB.

## Bedienen

| Wo | Wie |
|---|---|
| Terminal | `vorlesen an` · `aus` · `stopp` · `nochmal` · `stimmen` · `stimme karl` · `probe` |
| Claude Code | `/vorlesen` öffnet das Bedienfeld; `/vorlesen an`, `/vorlesen nochmal` … |
| opencode | Abschnitt „Vorlesen“ in der Seitenleiste (Klick), `/vorlesen`, `/vorlesen-stimme`, `/vorlesen-um`, `/vorlesen-nochmal`, `/vorlesen-stopp` |

Weitere Einstellungen: `vorlesen tempo 1.1`, `vorlesen laut 0.8`, `vorlesen hoehe 1.1`,
`vorlesen laenge 3000`, `vorlesen gruss Guten Tag` (Gruß beim Stimmwechsel, `aus` = keiner).

Vorgelesen wird die fertige Antwort. Code, Tabellen und Pfade werden übersprungen;
nach `laenge` Zeichen (Vorgabe 1500) heißt es „Der Rest steht am Bildschirm“. Eine
neue Eingabe in Claude Code bricht die laufende Ansage ab. opencode liest auch ohne
offenes Fenster vor (Server-Teil).

## Aufbau

```
vorlesen.py        das Programm: Schalter, Text säubern, Sprecher starten
qwen_dienst.py     hält das Sprechmodell geladen (Unix-Socket, endet nach 10 min Ruhe)
qwen_entwurf.py    neue Stimmen aus einer Beschreibung entwerfen
qwen-stimmen/      je Stimme: vorlage.wav, vorlage.txt, beschreibung.txt
claude/            Bedienfeld für Claude Code (Mod)
opencode/          tui.tsx (Fenster, Seitenleiste) und server.ts (Hintergrund)
```

Zwei Motoren: **Qwen3-TTS** auf der Grafikkarte (über `faster-qwen3-tts`; gemessen:
erster Ton nach 0,3–0,6 s, 9,7 s Ton in 3,8 s, 2,6 GB Grafikspeicher) und **Piper**
auf der CPU als Ersatz, wenn die Grafikkarte nicht frei ist.

Einstellung: `~/.config/vorlesen/einstellung.json`. Piper-Stimmen:
`~/.local/share/piper-voices`.

## Neue Stimme entwerfen

Braucht das Entwurfsmodell (`--mit-entwurf`) und etwa 4,3 GB freien Grafikspeicher.
Die Beschreibung steht auf Englisch:

```
cd ~/.local/share/vorlesen
venv-qwen/bin/python qwen_entwurf.py neu name "Adult woman in her thirties, clear and friendly voice …"
```

Die Stimme erscheint danach von selbst in allen Listen. Ein Entwurf ist nicht
wiederholbar — derselbe Text ergibt beim nächsten Mal eine andere Stimme. Deshalb
liegen die Vorlagen (`qwen-stimmen/`) mit im Repo.

## Was man wissen muss

- `transformers` ist in `venv-qwen` auf 5.15.1 festgesetzt; mit 5.24.1 lädt das
  Modell nicht. Nicht von Hand aktualisieren.
- Die Piper-Umgebung hängt am System-Python. Nach einem Sprung der Python-Fassung
  den Ordner `venv` in den Papierkorb legen und den Installer noch einmal starten.
- Ändern opencode oder Claude Code ihre Plugin-Schnittstelle, muss `opencode/` bzw.
  `claude/` nachgezogen werden. Der Befehl `vorlesen` läuft davon unabhängig.
- Nach Änderungen an `claude/` den Ordner nach `~/.claude/skills/vorlesen` kopieren
  (das erledigt auch `./installieren.sh`).

## Diktat (seit 29.12.2026)

Das Gegenstück zum Vorlesen: Sprechen statt Tippen, ebenfalls rein lokal.
`diktat.py` nimmt über PipeWire auf (`pw-record`) und rechnet den Text mit
Whisper (faster-whisper, Umgebung `venv-diktat`, Modell `small` auf dem
Prozessor, 4 Kerne, mit `nice`). Nur das Modell wird einmal heruntergeladen.

    diktat um          Aufnahme starten — noch einmal: beenden, Text auf stdout
    diktat status      Zustand als JSON
    diktat sprache de  de, en, bs … oder auto
    diktat mikro NAME  Mikrofon („standard“ = Systemvorgabe)
    diktat modell small

Einstellung: `~/.config/vorlesen/diktat.json` (dort auch `woerter`: Namen, die
Whisper sonst verhört). In opencode: Zeile „Diktat“ in der Seitenleiste
(Klick = sprechen, noch ein Klick = fertig, Text landet in der Eingabezeile),
die Leertaste bei leerer Eingabezeile (sprechen; noch einmal = umwandeln und abschicken, wie `/voice tap` in Claude Code),
`/diktat` und `/diktat-menue`. Gemessen bei laufender MT5-Optimierung auf allen
Kernen: rund 4–5 s für einen Satz. Einrichten von Hand:
`python3 -m venv venv-diktat && venv-diktat/bin/pip install faster-whisper`,
dazu `~/.local/bin/diktat` wie `~/.local/bin/vorlesen`.
