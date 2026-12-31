// Vorlesen fuer opencode (V2, Server-Teil).
//
// Laeuft im Hintergrunddienst von opencode und liest deshalb auch dann vor,
// wenn kein Fenster offen ist (opencode run, Hintergrund-Sitzungen).
// Der Fenster-Teil (tui.tsx) reicht dieselbe Antwort ebenfalls weiter;
// das Programm „vorlesen“ erkennt die Doppelung und spricht nur einmal.

import { spawn } from "node:child_process";
import os from "node:os";
import path from "node:path";
import { Plugin } from "@opencode/plugin";

// Windows: eine .cmd laesst sich nicht direkt starten — dort das Python der Umgebung mit dem Programm.
const WINDOWS = process.platform === "win32";
const WIN_BASIS = path.join(os.homedir(), ".local", "share", "vorlesen");
const PROGRAMM = WINDOWS ? path.join(WIN_BASIS, "venv", "Scripts", "python.exe") : path.join(os.homedir(), ".local", "bin", "vorlesen");
const PROGRAMM_VOR: string[] = WINDOWS ? [path.join(WIN_BASIS, "vorlesen.py")] : [];

interface Ereignis {
  type: string;
  data?: { sessionID?: string; text?: string };
}

export default Plugin.define({
  id: "vorlesen",
  setup(ctx) {
    // Je Sitzung die Textstuecke des laufenden Zugs. opencode meldet jedes
    // fertige Textstueck mit „session.text.ended“ (gemessen am 28.12.2026).
    const stuecke = new Map<string, string[]>();
    const schluss = new AbortController();

    void (async () => {
      try {
        for await (const roh of ctx.event.subscribe({
          types: ["session.execution.started", "session.text.ended", "session.execution.succeeded"],
          signal: schluss.signal,
        })) {
          const ereignis = roh as unknown as Ereignis;
          const sitzung = ereignis.data?.sessionID;
          if (!sitzung) continue;
          if (ereignis.type === "session.execution.started") {
            stuecke.set(sitzung, []);
          } else if (ereignis.type === "session.text.ended") {
            const text = (ereignis.data?.text || "").trim();
            if (text) stuecke.set(sitzung, [...(stuecke.get(sitzung) || []), text]);
          } else if (ereignis.type === "session.execution.succeeded") {
            const text = (stuecke.get(sitzung) || []).join("\n\n");
            stuecke.delete(sitzung);
            if (!text) continue;
            // „text“ spricht nur, wenn der Schalter an ist.
            const kind = spawn(PROGRAMM, [...PROGRAMM_VOR, "text"], { stdio: ["pipe", "ignore", "ignore"] });
            kind.on("error", () => {});
            kind.stdin?.write(text);
            kind.stdin?.end();
          }
        }
      } catch {
        // Strom beendet (Dienst faehrt herunter) — nichts zu tun.
      }
    })();

    return () => schluss.abort();
  },
});
