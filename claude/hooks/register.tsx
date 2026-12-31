import { atom, read, update } from "claude-code";
import type { EngineInterface, Register } from "claude-code";

import type { Lage, LauschLage } from "../types";

// Bedienfeld und Anbindung fuer das Programm ~/.local/bin/vorlesen.
// Gerechnet wird die Stimme dort, lokal mit Piper. Dieses Modul schaltet
// nur, zeigt den Zustand und reicht die fertige Antwort weiter.

const FELD = "vorlesen";
const lage = atom({ plugin: "vorlesen", key: "lage" } as const, null, {
  shape: "lage-1",
});

// Lauschen: Dauer-Mithoeren auf der Analogleitung (Behringer/PCM2902) und
// am Digitalausgang.
const lauschLage = atom({ plugin: "vorlesen", key: "lausch" } as const, null, {
  shape: "lausch-1",
});

// Was /vorlesen an das Programm durchreichen darf.
const ERLAUBT = [
  "an",
  "aus",
  "um",
  "stopp",
  "nochmal",
  "stimme",
  "tempo",
  "laut",
  "hoehe",
  "laenge",
  "sag",
  "gruss",
];

// Windows: dort gibt es kein sh; cmd loest %USERPROFILE% auf und startet vorlesen.cmd.
const WINDOWS = typeof process !== "undefined" && process.platform === "win32";
// Lauschen gibt es nur unter Linux (pactl, parec); woanders bleibt der Abschnitt weg.
const LINUX = typeof process !== "undefined" && process.platform === "linux";

// Ueber sh, weil das Modul den Heimordner nicht kennt und der Befehl
// nicht in jedem PATH steht.
function ruf($: EngineInterface, teile: readonly string[], stdin?: string) {
  return $.process.run(
    WINDOWS
      ? ["cmd", "/c", "%USERPROFILE%\\.local\\bin\\vorlesen.cmd", ...teile]
      : ["sh", "-c", 'exec "$HOME/.local/bin/vorlesen" "$@"', "vorlesen", ...teile],
    stdin === undefined ? { timeoutMs: 10000 } : { timeoutMs: 10000, stdin },
  );
}

async function frisch($: EngineInterface) {
  const lauf = await ruf($, ["status"]);
  let neu: Lage | null = null;
  try {
    neu = JSON.parse(lauf.stdout) as Lage;
  } catch {
    neu = null;
  }
  await update($, lage, () => neu);

  return neu;
}

async function stell($: EngineInterface, teile: readonly string[]) {
  const lauf = await ruf($, teile);
  await frisch($);

  return lauf.stdout.trim();
}

function rufLausch($: EngineInterface, teile: readonly string[]) {
  return $.process.run(
    ["sh", "-c", 'exec "$HOME/.local/bin/lausch" "$@"', "lausch", ...teile],
    { timeoutMs: 10000 },
  );
}

async function frischLausch($: EngineInterface) {
  if (!LINUX) return null;
  const lauf = await rufLausch($, ["status"]);
  let neu: LauschLage | null = null;
  try {
    neu = JSON.parse(lauf.stdout) as LauschLage;
  } catch {
    neu = null;
  }
  await update($, lauschLage, () => neu);

  return neu;
}

async function stellLausch($: EngineInterface, teile: readonly string[]) {
  const lauf = await rufLausch($, teile);
  await frischLausch($);

  return lauf.stdout.trim();
}

export const register: Register = (on) => {
  on("session.start", async ($, e, next) => {
    await $.command.register({
      name: "vorlesen",
      description:
        "Vorlesen: Bedienfeld öffnen oder schalten (an, aus, stopp, stimme …)",
      argumentHint:
        "[an|aus|stopp|nochmal|stimme NAME|tempo 1.1|hoehe 1.15|laut 0.8]",
    });
    if (LINUX) await $.command.register({
      name: "lausch",
      description:
        "Lauschen: Dauer-Mithoeren auf der Leitung an/aus und Bedienfeld öffnen",
      argumentHint: "[an|aus|um]",
    });
    await frisch($);
    await frischLausch($);
    // Das Feld steht von Anfang an seitlich, wie die Leiste in opencode
    // (Wunsch vom 28.12.2026). Schliessen geht jederzeit, /vorlesen holt es zurueck.
    // Ohne Fenster (claude -p) gibt es nichts zu oeffnen — das ist kein Fehler.
    void $.ui.open({ id: FELD, title: "Vorlesen" }).catch(() => undefined);

    return next(e);
  });

  on("command.run", { command: "vorlesen" }, async ($, e) => {
    const teile = e.args.trim().split(/\s+/).filter(Boolean);
    let meldung = "";
    const erstes = teile[0];
    if (erstes !== undefined) {
      if (!ERLAUBT.includes(erstes)) {
        return { text: `Unbekannt: ${erstes}. Möglich: ${ERLAUBT.join(", ")}` };
      }
      meldung = await stell($, teile);
    } else {
      await frisch($);
    }
    await $.ui.open({ id: FELD, title: "Vorlesen" });

    return { text: meldung || "Bedienfeld Vorlesen geöffnet." };
  });

  on("command.run", { command: "lausch" }, async ($, e) => {
    const teile = e.args.trim().split(/\s+/).filter(Boolean);
    let meldung = "";
    const erstes = teile[0];
    if (erstes !== undefined) {
      if (!["an", "aus", "um"].includes(erstes)) {
        return { text: `Unbekannt: ${erstes}. Möglich: an, aus, um` };
      }
      meldung = await stellLausch($, [erstes]);
    } else {
      await frischLausch($);
    }
    await $.ui.open({ id: FELD, title: "Vorlesen" });

    return { text: meldung || "Lauschen steht im Bedienfeld Vorlesen." };
  });

  // Neue Eingabe: die laufende Ansage ist ueberholt und verstummt.
  on("prompt.submit", async ($, e, next) => {
    await ruf($, ["stopp"]);

    return next(e);
  });

  // Antwort fertig: an das Programm reichen. Ob gesprochen wird,
  // entscheidet es selbst (Schalter an/aus). Antworten von Unteragenten
  // und abgebrochene Laeufe werden nicht vorgelesen.
  on("turn.complete", async ($, e, next) => {
    if (!e.agentId && !e.isAborted && e.answer.trim()) {
      await ruf($, ["text"], e.answer);
      await frisch($);
    }

    return next(e);
  });

  on("ui.render", { component: "Pane", requestId: FELD }, async ($, e) => {
    const { Box, Button, Text } = $.ui.resolve(e);
    const l = await read($, lage);
    const horch = await read($, lauschLage);
    // MCP-Server der Sitzung, wie /mcp sie fuehrt (Wunsch vom 31.12.2026: ein
    // Feld wie in opencode). Als Abschnitt hier und nicht als eigenes Feld:
    // ein zweites Feld legt sich als Reiter vor dieses und verdeckt die Stimmen.
    const { value: server } = await $.state.get({
      plugin: "engine",
      key: "servers",
    } as const);
    const rang = { failed: 0, "needs-auth": 1, pending: 2, connected: 3, disabled: 4 };
    const zeichen = { failed: "✕", "needs-auth": "!", pending: "…", connected: "●", disabled: "–" };
    const mcp = [...(server ?? [])].sort(
      (x, y) => rang[x.state] - rang[y.state] || x.name.localeCompare(y.name),
    );
    const mcpAn = mcp.filter((x) => x.state === "connected").length;

    if (l === null) {
      return (
        <Box flexDirection="column" gap="sm">
          <Text>Das Programm „vorlesen“ antwortet nicht.</Text>
          <Text dimColor>Erwartet unter ~/.local/bin/vorlesen</Text>
          <Button key="neu" label="Neu prüfen" onPress={() => frisch($)} />
        </Box>
      );
    }

    const schritt = (
      name: string,
      wert: number,
      weite: number,
      von: number,
      bis: number,
    ) => {
      const auf = Math.min(bis, Math.round((wert + weite) * 100) / 100);
      const ab = Math.max(von, Math.round((wert - weite) * 100) / 100);

      return (
        <Box gap="sm">
          <Button
            key={`${name}-ab`}
            label="−"
            onPress={() => stell($, [name, String(ab)])}
          />
          <Text>{wert.toFixed(2)}</Text>
          <Button
            key={`${name}-auf`}
            label="+"
            onPress={() => stell($, [name, String(auf)])}
          />
        </Box>
      );
    };

    return (
      <Box flexDirection="column" gap="sm">
        <Box gap="sm">
          <Text bold>{l.an ? "● AN" : "○ AUS"}</Text>
          <Button
            key="schalter"
            label={l.an ? "Ausschalten" : "Einschalten"}
            variant="primary"
            onPress={() => stell($, [l.an ? "aus" : "an"])}
          />
          <Button
            key="stopp"
            label="Stopp"
            onPress={() => stell($, ["stopp"])}
          />
          <Button
            key="nochmal"
            label="Nochmal"
            onPress={() => stell($, ["nochmal"])}
          />
        </Box>

        <Text dimColor>Stimme</Text>
        <Box gap="sm" flexWrap="wrap">
          {l.stimmen.map((name) => (
            <Button
              key={`stimme-${name}`}
              label={name === l.stimme ? `[${name}]` : name}
              dimColor={name !== l.stimme}
              onPress={() => stell($, ["stimme", name])}
            />
          ))}
        </Box>

        <Text dimColor>Stimmlage (höher = heller)</Text>
        {schritt("hoehe", l.hoehe, 0.05, 0.7, 1.5)}
        <Text dimColor>Tempo</Text>
        {schritt("tempo", l.tempo, 0.05, 0.5, 2)}
        <Text dimColor>Lautstärke</Text>
        {schritt("laut", l.laut, 0.1, 0, 1)}

        <Button
          key="probe"
          label="Probe hören"
          onPress={() =>
            stell($, [
              "sag",
              "So klinge ich, wenn ich dir eine Antwort vorlese.",
            ])
          }
        />

        {LINUX && (
          <Text dimColor>
            Lauschen (Mithören auf der Leitung)
            {horch === null ? "" : ` · ${horch.treffer ?? 0} Treffer`}
          </Text>
        )}
        {!LINUX ? null : horch === null ? (
          <Box gap="sm">
            <Text dimColor>„lausch“ antwortet nicht</Text>
            <Button
              key="lausch-neu"
              label="Neu prüfen"
              onPress={() => frischLausch($)}
            />
          </Box>
        ) : (
          <Box gap="sm">
            <Text bold>{horch.an ? "● AN" : "○ AUS"}</Text>
            <Button
              key="lausch-schalter"
              label={horch.an ? "Ausschalten" : "Einschalten"}
              onPress={() => stellLausch($, [horch.an ? "aus" : "an"])}
            />
            <Button
              key="lausch-neu"
              label="Neu prüfen"
              onPress={() => frischLausch($)}
            />
          </Box>
        )}

        <Text dimColor>
          MCP · {mcpAn} von {mcp.length} verbunden
        </Text>
        <Box flexDirection="column">
          {mcp.map((x) => (
            <Text key={`mcp-${x.name}`} dimColor={x.state === "connected"}>
              {zeichen[x.state]} {x.name}
              {x.state === "failed"
                ? " — gestört"
                : x.state === "needs-auth"
                  ? " — Anmeldung fehlt"
                  : x.state === "pending"
                    ? " — verbindet"
                    : x.state === "disabled"
                      ? " — aus"
                      : ""}
            </Text>
          ))}
        </Box>

        <Text dimColor>So geht es:</Text>
        <Text dimColor>/vorlesen an · aus · stopp · nochmal</Text>
        {LINUX && <Text dimColor>/lausch an · aus · um</Text>}
        <Text dimColor>/vorlesen stimme ramona · /vorlesen hoehe 1.15</Text>
        <Text dimColor>
          Im Terminal dasselbe ohne Schrägstrich: vorlesen an
        </Text>
        <Text dimColor>Eine neue Eingabe bricht die laufende Ansage ab.</Text>
        <Text dimColor>Code, Tabellen und Pfade werden übersprungen.</Text>
        <Text dimColor>Rein lokal (Piper) — kein Text geht ins Netz.</Text>
      </Box>
    );
  });
};
