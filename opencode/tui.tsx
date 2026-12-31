/** @jsxImportSource @opentui/solid */
// Vorlesen fuer opencode (V2, TUI-Teil).
//
// Reicht die fertige Antwort an das Programm ~/.local/bin/vorlesen und
// bietet ein Auswahlfenster zum Schalten. Die Stimme rechnet das Programm
// lokal mit Piper; ob gesprochen wird, entscheidet sein Schalter an/aus.
// Derselbe Schalter gilt fuer Claude Code.

import { spawn, spawnSync } from "node:child_process";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { Plugin } from "@opencode/plugin/tui";
import { createSignal, For, onCleanup } from "solid-js";

// Windows: eine .cmd laesst sich nicht direkt starten — dort das Python der Umgebung mit dem Programm.
const WINDOWS = process.platform === "win32";
const WIN_BASIS = path.join(os.homedir(), ".local", "share", "vorlesen");
const PROGRAMM = WINDOWS ? path.join(WIN_BASIS, "venv", "Scripts", "python.exe") : path.join(os.homedir(), ".local", "bin", "vorlesen");
const PROGRAMM_VOR: string[] = WINDOWS ? [path.join(WIN_BASIS, "vorlesen.py")] : [];
const EINSTELLUNG = path.join(os.homedir(), ".config", "vorlesen", "einstellung.json");

// Diktat: Sprechen statt Tippen. Das Programm ~/.local/bin/diktat nimmt auf
// und rechnet den Text lokal mit Whisper (seit 29.12.2026).
const DIKTAT = WINDOWS ? path.join(WIN_BASIS, "venv-diktat", "Scripts", "python.exe") : path.join(os.homedir(), ".local", "bin", "diktat");
const DIKTAT_VOR: string[] = WINDOWS ? [path.join(WIN_BASIS, "diktat.py")] : [];
const DIKTAT_PID = path.join(process.env.XDG_RUNTIME_DIR || os.tmpdir(), "vorlesen", "diktat.pid");
const DIKTAT_EINSTELLUNG = path.join(os.homedir(), ".config", "vorlesen", "diktat.json");

// Lauschen: Dauer-Mithoeren auf der Analogleitung (PCM2902) und am Digitalausgang.
const LAUSCH = path.join(os.homedir(), ".local", "bin", "lausch");
const LAUSCH_LAUF = path.join(
  process.env.XDG_RUNTIME_DIR || os.tmpdir(),
  "lauschen",
);

// Nur da, wo der Befehl eingerichtet ist (Linux).
const LAUSCH_DA = fs.existsSync(LAUSCH);

interface LauschLage {
  an: boolean;
  treffer: number;
  pegel: string;
}

function lauschRuf(teile: string[]): string {
  const lauf = spawnSync(LAUSCH, teile, { encoding: "utf-8", timeout: 10000 });
  return (lauf.stdout || "").trim();
}

// Fuer die Seitenleiste ohne Programmstart: PID und Status direkt lesen.
function lauschKurz(): LauschLage {
  try {
    const pid = Number(
      fs.readFileSync(path.join(LAUSCH_LAUF, "lausch.pid"), "utf-8").trim(),
    );
    process.kill(pid, 0);
    const roh = JSON.parse(
      fs.readFileSync(path.join(LAUSCH_LAUF, "status.json"), "utf-8"),
    ) as {
      an?: boolean;
      treffer?: number;
      pegel?: Record<string, Array<number | null>>;
    };
    const p = roh.pegel || {};
    const e = p["eingang"] || p["ausgang"] || [];
    const pegel =
      e.length >= 2 && e[0] !== null && e[1] !== null
        ? `L ${Math.round(e[0])} · R ${Math.round(e[1])} dB`
        : "";
    return { an: roh.an !== false, treffer: Number(roh.treffer || 0), pegel };
  } catch {
    return { an: false, treffer: 0, pegel: "" };
  }
}

interface DiktatLage {
  nimmt_auf: boolean;
  sprache: string;
  mikro: string;
  modell: string;
  mikros: Array<{ name: string; titel: string }>;
  modelle: string[];
}

function diktatRuf(teile: string[]): string {
  const lauf = spawnSync(DIKTAT, [...DIKTAT_VOR, ...teile], { encoding: "utf-8", timeout: 10000 });
  return (lauf.stdout || "").trim();
}

function diktatLage(): DiktatLage | null {
  try {
    return JSON.parse(diktatRuf(["status"])) as DiktatLage;
  } catch {
    return null;
  }
}

// Fuer die Seitenleiste ohne Programmstart: laeuft eine Aufnahme, welche Sprache.
function diktatKurz(): { nimmt: boolean; sprache: string } {
  let sprache = "de";
  try {
    sprache = (JSON.parse(fs.readFileSync(DIKTAT_EINSTELLUNG, "utf-8")) as { sprache?: string }).sprache || "de";
  } catch {
    // Vorgabe.
  }
  return { nimmt: fs.existsSync(DIKTAT_PID), sprache };
}

// Fuer die Seitenleiste: die Einstellung direkt lesen, ohne jedes Mal das
// Programm zu starten. Fehlt die Datei, gilt die Vorgabe (aus).
function kurzlage(): { an: boolean; stimme: string } {
  try {
    const wert = JSON.parse(fs.readFileSync(EINSTELLUNG, "utf-8")) as { an?: boolean; stimme?: string };
    return { an: wert.an === true, stimme: wert.stimme || "?" };
  } catch {
    return { an: false, stimme: "?" };
  }
}

interface Lage {
  an: boolean;
  stimme: string;
  tempo: number;
  laut: number;
  hoehe: number;
  stimmen: string[];
}

// opencode 2.6.7 liefert „type“ und „content“ (gemessen am 28.12.2026),
// aeltere Fassungen „role“ und „parts“. Beides wird gelesen.
interface Nachricht {
  id: string;
  role?: string;
  type?: string;
  parts?: Array<{ type?: string; text?: string }>;
  content?: Array<{ type?: string; text?: string }>;
}

function ruf(teile: string[]): string {
  const lauf = spawnSync(PROGRAMM, [...PROGRAMM_VOR, ...teile], { encoding: "utf-8", timeout: 10000 });
  return (lauf.stdout || "").trim();
}

function lage(): Lage | null {
  try {
    return JSON.parse(ruf(["status"])) as Lage;
  } catch {
    return null;
  }
}

// „text“ spricht nur bei eingeschaltetem Schalter, „sag“ immer.
function reiche(befehl: "text" | "sag-stdin", text: string): void {
  const teile = befehl === "text" ? ["text"] : ["sag", text.slice(0, 20000)];
  const kind = spawn(PROGRAMM, [...PROGRAMM_VOR, ...teile], { stdio: ["pipe", "ignore", "ignore"] });
  kind.on("error", () => {});
  if (befehl === "text") kind.stdin?.write(text);
  kind.stdin?.end();
}

function sitzungAus(ereignis: unknown): string | null {
  const e = ereignis as {
    data?: { sessionID?: string };
    sessionID?: string;
    properties?: { sessionID?: string };
  };
  return e?.data?.sessionID ?? e?.sessionID ?? e?.properties?.sessionID ?? null;
}

function runde(wert: number): string {
  return String(Math.round(wert * 100) / 100);
}

export default Plugin.define({
  id: "vorlesen",
  setup(ctx) {
    const melde = (message: string, variant: "info" | "success" | "warning" = "info") =>
      ctx.ui.toast.show({ message, variant, duration: 3000 });

    const aktiveSitzung = (): string | null => {
      try {
        const ort = ctx.ui.router.current() as { type?: string; sessionID?: string } | undefined;
        if (ort?.type === "session" && ort.sessionID) return ort.sessionID;
      } catch {
        // Router noch nicht da.
      }
      return null;
    };

    // Text der letzten Antwort: alle Assistenten-Nachrichten seit der
    // letzten Eingabe des Nutzers.
    const letzteAntwort = async (
      sitzung: string | null,
    ): Promise<{ id: string; text: string } | null> => {
      if (!sitzung) return null;
      try {
        await ctx.data.session.message.sync(sitzung).catch(() => {});
        const alle = ctx.data.session.message.list(sitzung) as unknown as Nachricht[] | undefined;
        if (!alle || alle.length === 0) return null;
        const stuecke: string[] = [];
        let id = "";
        for (let i = alle.length - 1; i >= 0; i--) {
          const rolle = alle[i].role ?? alle[i].type;
          if (rolle === "user") break;
          if (rolle !== "assistant") continue;
          if (!id) id = alle[i].id;
          const text = (alle[i].parts || alle[i].content || [])
            .filter((teil) => teil.type === "text")
            .map((teil) => teil.text || "")
            .join("\n\n")
            .trim();
          if (text) stuecke.unshift(text);
        }
        return stuecke.length > 0 ? { id, text: stuecke.join("\n\n") } : null;
      } catch {
        return null;
      }
    };

    let zuletztGesprochen = "";

    // Fehlersuche: VORLESEN_PROTOKOLL=/pfad/datei schreibt mit, was ankam.
    const protokoll = process.env.VORLESEN_PROTOKOLL;
    const notiere = (zeile: string) => {
      if (protokoll) fs.appendFileSync(protokoll, zeile + "\n");
    };

    const stopp = ctx.data.on("session.execution.succeeded", (ereignis: unknown) => {
      void (async () => {
        const antwort = await letzteAntwort(sitzungAus(ereignis));
        notiere(`fertig sitzung=${sitzungAus(ereignis)} zeichen=${antwort?.text.length ?? -1}`);
        if (!antwort || antwort.id === zuletztGesprochen) return;
        zuletztGesprochen = antwort.id;
        reiche("text", antwort.text);
      })();
    });

    const stimmeWaehlen = async (): Promise<void> => {
      const jetzt = lage();
      if (!jetzt) return;
      const wahl = await ctx.ui.dialog.select({
        title: "Stimme wählen",
        current: jetzt.stimme,
        options: jetzt.stimmen.map((name) => ({ title: name, value: name })),
      });
      if (wahl === undefined) return;
      ruf(["stimme", wahl]); // das Programm laesst die Stimme selbst gruessen
    };

    // Das Auswahlfenster bleibt offen, bis „Schließen“ oder Escape kommt —
    // so laesst sich die Stimmlage in mehreren Schritten einstellen.
    const bedienfeld = async (): Promise<void> => {
      for (;;) {
        const jetzt = lage();
        if (!jetzt) {
          melde("Das Programm „vorlesen“ antwortet nicht (~/.local/bin/vorlesen)", "warning");
          return;
        }
        const wahl = await ctx.ui.dialog.select({
          title: `Vorlesen ist ${jetzt.an ? "AN" : "AUS"} · Stimme ${jetzt.stimme}`,
          options: [
            { title: jetzt.an ? "Ausschalten" : "Einschalten", value: "schalter" },
            { title: "Stopp — laufende Ansage abbrechen", value: "stopp" },
            { title: "Nochmal — letzte Antwort wiederholen", value: "letzte" },
            { title: `Stimme wählen (jetzt ${jetzt.stimme})`, value: "stimme" },
            { title: `Stimmlage heller (jetzt ${runde(jetzt.hoehe)})`, value: "hoehe+" },
            { title: "Stimmlage tiefer", value: "hoehe-" },
            { title: `Schneller (jetzt ${runde(jetzt.tempo)})`, value: "tempo+" },
            { title: "Langsamer", value: "tempo-" },
            { title: `Lauter (jetzt ${runde(jetzt.laut)})`, value: "laut+" },
            { title: "Leiser", value: "laut-" },
            { title: "Probe hören", value: "probe" },
            { title: "Schließen", value: "zu" },
          ],
        });
        if (wahl === undefined || wahl === "zu") return;
        if (wahl === "schalter") {
          melde(ruf([jetzt.an ? "aus" : "an"]), "success");
        } else if (wahl === "stopp") {
          ruf(["stopp"]);
        } else if (wahl === "letzte") {
          nochmal();
          return;
        } else if (wahl === "stimme") {
          await stimmeWaehlen();
        } else if (wahl === "probe") {
          ruf(["sag", "So klinge ich, wenn ich dir eine Antwort vorlese."]);
        } else {
          const name = wahl.slice(0, -1) as "hoehe" | "tempo" | "laut";
          const weite = name === "laut" ? 0.1 : 0.05;
          const neu = jetzt[name] + (wahl.endsWith("+") ? weite : -weite);
          ruf([name, runde(neu)]);
        }
      }
    };

    // Erst das, was zuletzt an das Programm ging; gibt es das nicht (frisch
    // gestartet), die letzte Antwort der offenen Sitzung.
    const nochmal = (): void => {
      void (async () => {
        if (ruf(["nochmal"]).startsWith("lese")) return;
        const antwort = await letzteAntwort(aktiveSitzung());
        if (antwort) reiche("sag-stdin", antwort.text);
        else melde("Noch keine Antwort zum Vorlesen", "warning");
      })();
    };

    // --- Diktat -----------------------------------------------------------
    const [rechnet, setzeRechnet] = createSignal(false);

    // Der Text kommt in das Feld, das gerade den Fokus hat — im Normalfall die
    // Eingabezeile. Hat nichts den Fokus, zeigt eine Meldung den Text.
    type Feld = { insertText?: (t: string) => void; submit?: () => void; plainText?: string } | null;
    const feld = (): Feld => ctx.renderer.currentFocusedRenderable as unknown as Feld;

    const setzeEin = (text: string, senden: boolean): void => {
      const ziel = feld();
      if (ziel && typeof ziel.insertText === "function") {
        ziel.insertText(senden ? text : text + " ");
        if (senden && typeof ziel.submit === "function") ziel.submit();
      } else {
        ctx.ui.toast.show({ message: `Diktat: ${text}`, variant: "info", duration: 15000 });
      }
    };

    // senden=true: der Text geht nach dem Umwandeln gleich ab (Leertaste, wie /voice tap
    // in Claude Code). Ohne: er steht in der Eingabezeile zum Nachsehen (Klick, /diktat).
    const diktatUm = (senden = false): void => {
      if (rechnet()) return;
      if (!fs.existsSync(DIKTAT_PID)) {
        const antwort = diktatRuf(["start"]);
        melde(antwort.startsWith("nimmt") ? "Diktat: sprich jetzt — noch einmal auslösen = fertig" : `Diktat: ${antwort || "startet nicht"}`,
          antwort.startsWith("nimmt") ? "info" : "warning");
        return;
      }
      setzeRechnet(true);
      let text = "";
      const kind = spawn(DIKTAT, [...DIKTAT_VOR, "ende"], { stdio: ["ignore", "pipe", "ignore"] });
      kind.stdout?.on("data", (stueck: Buffer) => {
        text += stueck.toString("utf-8");
      });
      kind.on("error", () => setzeRechnet(false));
      kind.on("close", () => {
        setzeRechnet(false);
        const fertig = text.trim();
        if (fertig) setzeEin(fertig, senden);
        else melde("Diktat: nichts verstanden", "warning");
      });
    };

    const diktatFeld = async (): Promise<void> => {
      for (;;) {
        const jetzt = diktatLage();
        if (!jetzt) {
          melde("Das Programm „diktat“ antwortet nicht (~/.local/bin/diktat)", "warning");
          return;
        }
        const mikroTitel = jetzt.mikros.find((m) => m.name === jetzt.mikro)?.titel ?? "Systemvorgabe";
        const wahl = await ctx.ui.dialog.select({
          title: `Diktat · Sprache ${jetzt.sprache} · Modell ${jetzt.modell}`,
          options: [
            { title: jetzt.nimmt_auf ? "Aufnahme beenden und Text einsetzen" : "Aufnahme starten", value: "um" },
            { title: "Aufnahme verwerfen", value: "abbruch" },
            { title: `Sprache (jetzt ${jetzt.sprache})`, value: "sprache" },
            { title: `Mikrofon (jetzt ${mikroTitel})`, value: "mikro" },
            { title: `Modell (jetzt ${jetzt.modell}) — größer = genauer, langsamer`, value: "modell" },
            { title: "Schließen", value: "zu" },
          ],
        });
        if (wahl === undefined || wahl === "zu") return;
        if (wahl === "um") {
          diktatUm();
          return;
        }
        if (wahl === "abbruch") {
          diktatRuf(["abbruch"]);
        } else if (wahl === "sprache") {
          const neu = await ctx.ui.dialog.select({
            title: "Diktat: Sprache",
            current: jetzt.sprache,
            options: [
              { title: "Deutsch", value: "de" },
              { title: "Englisch", value: "en" },
              { title: "Bosnisch", value: "bs" },
              { title: "Selbst erkennen", value: "auto" },
            ],
          });
          if (neu !== undefined) diktatRuf(["sprache", neu]);
        } else if (wahl === "mikro") {
          const neu = await ctx.ui.dialog.select({
            title: "Diktat: Mikrofon",
            current: jetzt.mikro,
            options: [{ title: "Systemvorgabe", value: "standard" }, ...jetzt.mikros.map((m) => ({ title: m.titel, value: m.name }))],
          });
          if (neu !== undefined) diktatRuf(["mikro", neu]);
        } else if (wahl === "modell") {
          const neu = await ctx.ui.dialog.select({
            title: "Diktat: Modell",
            current: jetzt.modell,
            options: jetzt.modelle.map((name) => ({ title: name, value: name })),
          });
          if (neu !== undefined) diktatRuf(["modell", neu]);
        }
      }
    };

    const befehle = [
      {
        // Leertaste bei leerer Eingabezeile: Aufnahme an. Noch einmal: fertig und abschicken.
        // Steht schon Text in der Zeile, bleibt die Leertaste ein Leerzeichen (false = weiterreichen).
        id: "diktat.leertaste",
        title: "Diktat: Leertaste (leere Eingabe) = sprechen / senden",
        group: "Vorlesen",
        bind: "space",
        run() {
          if (rechnet()) return;
          if (fs.existsSync(DIKTAT_PID)) {
            diktatUm(true);
            return;
          }
          const ziel = feld();
          if (!ziel || typeof ziel.insertText !== "function" || (ziel.plainText ?? "") !== "") return false;
          diktatUm(true);
        },
      },
      {
        id: "diktat.um",
        title: "Diktat: sprechen / fertig",
        group: "Vorlesen",
        description: "Aufnahme starten; noch einmal = beenden und Text in die Eingabezeile",
        palette: true,
        slash: { name: "diktat" },
        run() {
          diktatUm();
        },
      },
      {
        id: "diktat.feld",
        title: "Diktat: Einstellungen",
        group: "Vorlesen",
        description: "Sprache, Mikrofon, Modell",
        palette: true,
        slash: { name: "diktat-menue" },
        run() {
          void diktatFeld();
        },
      },
      {
        id: "vorlesen.nochmal",
        title: "Vorlesen: Nochmal",
        group: "Vorlesen",
        description: "Letzte Antwort noch einmal vorlesen",
        palette: true,
        slash: { name: "vorlesen-nochmal" },
        run() {
          nochmal();
        },
      },
      {
        id: "vorlesen.feld",
        title: "Vorlesen: Bedienfeld",
        group: "Vorlesen",
        description: "Auswahlfenster: an/aus, Stimme, Stimmlage, Tempo, Lautstärke",
        palette: true,
        slash: { name: "vorlesen" },
        run() {
          void bedienfeld();
        },
      },
      {
        id: "vorlesen.stimme",
        title: "Vorlesen: Stimme wählen",
        group: "Vorlesen",
        description: "Stimme auswählen (Karl, Gerri, Jonas …)",
        palette: true,
        slash: { name: "vorlesen-stimme" },
        run() {
          void stimmeWaehlen();
        },
      },
      {
        id: "vorlesen.um",
        title: "Vorlesen: an/aus",
        group: "Vorlesen",
        description: "Vorlesen ein- oder ausschalten",
        palette: true,
        slash: { name: "vorlesen-um" },
        run() {
          melde(ruf(["um"]), "success");
        },
      },
      {
        id: "vorlesen.stopp",
        title: "Vorlesen: Stopp",
        group: "Vorlesen",
        description: "Laufende Ansage abbrechen",
        palette: true,
        slash: { name: "vorlesen-stopp" },
        run() {
          ruf(["stopp"]);
        },
      },
      ...(LAUSCH_DA
        ? [
            {
              id: "lausch.um",
              title: "Lauschen: an/aus",
              group: "Vorlesen",
              description: "Dauer-Mithoeren auf der Analogleitung (PCM2902) und am Digitalausgang",
              palette: true,
              slash: { name: "lausch" },
              run() {
                melde(lauschRuf(["um"]), "success");
              },
            },
          ]
        : []),
    ];

    // Abschnitt in der Seitenleiste: Zustand und Stimme, ein Klick schaltet um.
    // Alle zwei Sekunden neu gelesen, weil der Schalter auch von Claude Code
    // oder aus dem Terminal umgelegt werden kann.
    // Ganz oben in der Leiste (prepend): unter der langen MCP-Liste rutschte
    // der Abschnitt aus dem Bild, sobald die Leiste rollte.
    ctx.ui.slot({
      prepend: "sidebar.content",
      render: () => {
        const [stand, setzeStand] = createSignal(kurzlage());
        // Die Stimmenliste kostet einen Programmstart; sie wird beim Aufbau
        // und nach jedem Klick geholt, nicht im Zwei-Sekunden-Takt.
        const [namen, setzeNamen] = createSignal<string[]>(lage()?.stimmen ?? []);
        const [dik, setzeDik] = createSignal(diktatKurz());
        const [lausch, setzeLausch] = createSignal(lauschKurz());
        const takt = setInterval(() => {
          setzeStand(kurzlage());
          setzeDik(diktatKurz());
          if (LAUSCH_DA) setzeLausch(lauschKurz());
        }, 1000);
        onCleanup(() => clearInterval(takt));
        const frisch = () => {
          setzeStand(kurzlage());
          setzeNamen(lage()?.stimmen ?? []);
        };
        const schalte = () => {
          ruf(["um"]);
          frisch();
        };
        const waehle = (name: string) => {
          ruf(["stimme", name]);
          frisch();
        };
        // Vier Namen je Zeile, ohne Abstand: 4 x 9 Zeichen passen in die Leiste,
        // und 17 Stimmen brauchen so nur fuenf Zeilen.
        const zeilen = () => {
          const alle = namen();
          const fertig: string[][] = [];
          for (let i = 0; i < alle.length; i += 4) fertig.push(alle.slice(i, i + 4));
          return fertig;
        };
        const gedimmt = ctx.theme.text.muted ?? ctx.theme.text.base;
        return (
          <box flexDirection="column">
            <box onMouseDown={schalte}>
              <text fg={ctx.theme.text.base}>
                <b>Vorlesen</b> {stand().an ? "● AN" : "○ AUS"} <span fg={gedimmt}>(Klick)</span>
              </text>
            </box>
            <For each={zeilen()}>
              {(zeile) => (
                <box flexDirection="row">
                  <For each={zeile}>
                    {(name) => (
                      <box onMouseDown={() => waehle(name)}>
                        <text fg={name === stand().stimme ? ctx.theme.text.base : gedimmt}>
                          {name === stand().stimme ? "●" : "·"}
                          {name.padEnd(8)}
                        </text>
                      </box>
                    )}
                  </For>
                </box>
              )}
            </For>
            <box onMouseDown={() => ruf(["nochmal"])}>
              <text fg={gedimmt}>↻ Nochmal · /vorlesen = Menü</text>
            </box>
            <box
              onMouseDown={() => {
                diktatUm();
                setzeDik(diktatKurz());
              }}
            >
              <text fg={ctx.theme.text.base}>
                <b>Diktat</b> {rechnet() ? "… rechnet" : dik().nimmt ? "● NIMMT AUF" : "○ bereit"}{" "}
                <span fg={gedimmt}>{dik().nimmt ? "(Leertaste = senden)" : "(Leertaste = sprechen)"}</span>
              </text>
            </box>
            <box onMouseDown={() => void diktatFeld()}>
              <text fg={gedimmt}>⚙ Sprache {dik().sprache} · Mikrofon · /diktat</text>
            </box>
            {LAUSCH_DA && (
              <box
                onMouseDown={() => {
                  lauschRuf(["um"]);
                  setzeLausch(lauschKurz());
                }}
              >
                <text fg={ctx.theme.text.base}>
                  <b>Lauschen</b> {lausch().an ? "● AN" : "○ AUS"}{" "}
                  <span fg={gedimmt}>
                    {lausch().an ? `${lausch().treffer} Treffer · ${lausch().pegel}` : "(Klick) · /lausch"}
                  </span>
                </text>
              </box>
            )}
          </box>
        );
      },
    });

    // Die Befehle muessen in einer Komponente angemeldet werden: ein
    // nackter Aufruf von ctx.keymap.layer in setup wirft „Keymap.Provider
    // is missing“.
    ctx.ui.slot({
      append: "app",
      render: () => {
        ctx.keymap.layer(() => ({
          mode: "global",
          priority: 10,
          commands: befehle,
          bindings: befehle.map((befehl) => befehl.id),
        }));
        return null;
      },
    });

    return () => stopp();
  },
});
