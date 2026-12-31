"""Zahlen so umschreiben, dass eine deutsche Stimme sie richtig liest (31.12.2026).

Der Grund: die Stimmen kleben Zahlen zusammen. „152,37 Euro“ klang wie
„15237 Euro“, „1.7“ wie „17“, Punkt und Komma fielen weg. Hier wird der
Text vor dem Sprechen umgeschrieben:

  152,37 Euro   -> 152 Euro und 37 Cent        (Betrag immer mit Untereinheit)
  -34,31 EUR    -> minus 34 Euro und 31 Cent
  1.234,50 €    -> 1234 Euro und 50 Cent
  12,50 KM      -> 12 Mark und 50 Fening
  2650,35       -> 2650 Komma 35               (bis zwei Stellen als Zahl)
  1,0854        -> 1 Komma 0 8 5 4             (ab drei Stellen einzeln, wie bei Kursen ueblich)
  v1.7          -> Version 1 Punkt 7
  18.154.138    -> 18154138
  31.12.2026    -> 31. Dezember 2026
  14:09         -> 14 Uhr 9
  1:400         -> 1 zu 400
  2,5 %         -> 2 Komma 5 Prozent

Vorsicht ist die Regel: umgeschrieben wird nur, was eindeutig eine Zahl ist.
Steht ein Buchstabe direkt davor oder dahinter (Dateinamen, Kennungen wie
„EAv1.7“ oder „N_S_I_1.0_Optimiert“), bleibt der Text, wie er ist — ein
erster Wurf machte aus „EAv1.7. Dein“ ein „1. Juli“.

Nur Standardbibliothek. Dieselbe Datei liegt als Kopie in
`Zugaben/vorlesen/sprechtext.py` (vorlesen fuer Claude Code und opencode) —
beide muessen gleich bleiben.
"""

from __future__ import annotations

import re

# Waehrung -> (Haupteinheit, Untereinheit). None = keine Untereinheit im Gebrauch.
_EURO = ("Euro", "Cent")
_DOLLAR = ("Dollar", "Cent")
_PFUND = ("Pfund", "Pence")
_FRANKEN = ("Franken", "Rappen")
_MARK = ("Mark", "Fening")
_YEN = ("Yen", None)
WAEHRUNGEN = {
    "€": _EURO, "eur": _EURO, "euro": _EURO, "euros": _EURO,
    "$": _DOLLAR, "usd": _DOLLAR, "dollar": _DOLLAR, "us-dollar": _DOLLAR,
    "£": _PFUND, "gbp": _PFUND, "pfund": _PFUND,
    "chf": _FRANKEN, "franken": _FRANKEN,
    "km": _MARK, "bam": _MARK, "mark": _MARK,
    "¥": _YEN, "jpy": _YEN, "yen": _YEN,
}
MONATE = ("Januar", "Februar", "März", "April", "Mai", "Juni", "Juli", "August",
          "September", "Oktober", "November", "Dezember")

_ZAHL = r"\d{1,3}(?:\.\d{3})+(?:,\d+)?|\d+(?:[.,]\d+)?"
_VZ = r"[+\-−–]"
# „KM“ nur gross (sonst waeren Kilometer gemeint), die anderen Woerter in jeder Schreibweise.
_WORT = r"KM|(?i:us-dollar|euros?|eur|usd|dollar|gbp|pfund|chf|franken|bam|mark|jpy|yen)"
_BETRAG_NACH = re.compile(
    rf"(?<![\w.,])(?P<vz>{_VZ}?)\s?(?P<z>{_ZAHL})\s?(?P<w>[€$£¥]|(?:{_WORT})(?![A-Za-zÄÖÜäöüß]))")
_BETRAG_VOR = re.compile(rf"(?<![\w.,])(?P<vz>{_VZ}?)(?P<w>[€$£¥])\s?(?P<z>{_ZAHL})(?![\d.,]*\d)")


def _teile(zahl: str) -> tuple[str, str]:
    """„1.234,50“ -> („1234“, „50“); „152.37“ -> („152“, „37“); „12“ -> („12“, „“)."""
    if re.fullmatch(r"\d{1,3}(?:\.\d{3})+(?:,\d+)?", zahl):
        ganz, _, nach = zahl.partition(",")
        return ganz.replace(".", ""), nach
    trenner = "," if "," in zahl else "."
    ganz, _, nach = zahl.partition(trenner)
    return ganz, nach


def _vorzeichen(vz: str) -> str:
    return "" if not vz else ("plus " if vz == "+" else "minus ")


def _einzeln(ziffern: str) -> str:
    return " ".join(ziffern)


def _betrag(m: re.Match) -> str:
    ganz, nach = _teile(m.group("z"))
    haupt, klein = WAEHRUNGEN[m.group("w").lower()]
    vz = _vorzeichen(m.group("vz"))
    if not nach or not nach.strip("0"):
        return f"{vz}{int(ganz)} {haupt}"
    if klein is None or len(nach) > 2:
        # Yen, oder mehr als zwei Nachkommastellen (0,0034 Euro): als Kommazahl.
        return f"{vz}{int(ganz)} Komma {_einzeln(nach)} {haupt}"
    kleine = int((nach + "0")[:2])
    return f"{vz}{int(ganz)} {haupt} und {kleine} {klein}"


def _datum(m: re.Match) -> str:
    tag, monat, jahr = int(m.group(1)), int(m.group(2)), m.group(3)
    if not (1 <= tag <= 31 and 1 <= monat <= 12):
        return m.group(0)
    return f"{tag}. {MONATE[monat - 1]}" + (f" {jahr}" if jahr else "")


def _uhrzeit(m: re.Match) -> str:
    stunde, minute = int(m.group(1)), int(m.group(2))
    if stunde > 23 or minute > 59:
        return m.group(0)
    return f"{stunde} Uhr" + (f" {minute}" if minute else "")


# Davor und dahinter darf kein Buchstabe, keine Ziffer und kein Zahlzeichen kleben.
_FREI_VOR = r"(?<![\w.,:/\\\-])"
_FREI_NACH = r"(?![\w]|[.,:/\-]\w)"


def _nachkomma(stellen: str) -> str:
    """„35“ -> „35“, „05“ -> „0 5“, „0854“ -> „0 8 5 4“."""
    if len(stellen) <= 2 and not stellen.startswith("0"):
        return stellen
    return _einzeln(stellen)


def sprechbar(text: str) -> str:
    """Den Text fuer die Stimme umschreiben. Aendert nur eindeutige Zahlen und ihre Zeichen."""
    if not text or not re.search(r"\d", text):
        return text
    anfang_leer = text.startswith(" ")
    # 1 Betraege: mit Waehrung und Untereinheit.
    text = _BETRAG_NACH.sub(_betrag, text)
    text = _BETRAG_VOR.sub(_betrag, text)
    # 2 Fassungen zuerst (sonst hielte die Datumsregel „1.7.“ fuer den 1. Juli).
    text = re.sub(r"(?<![a-z\d._\-])[vV](\d+(?:\.\d+)+)" + _FREI_NACH,
                  lambda m: " Version " + " Punkt ".join(m.group(1).split(".")), text)
    text = re.sub(r"\b(Fassung|Version)\s(\d+(?:\.\d+)+)" + _FREI_NACH,
                  lambda m: m.group(1) + " " + " Punkt ".join(m.group(2).split(".")), text)
    # 3 Datum: nur mit Jahr, oder nach einem Wort, das ein Datum ankuendigt.
    text = re.sub(_FREI_VOR + r"(\d{1,2})\.(\d{1,2})\.(\d{4})(?![\w])", _datum, text)
    text = re.sub(r"\b((?:am|vom|bis|seit|ab|zum|den|dem)\s)(\d{1,2})\.(\d{1,2})\.()(?![\w])",
                  lambda m: m.group(1) + _datum(re.match(r"(\d+)\.(\d+)\.()", m.group(0)[len(m.group(1)):])), text)
    # 4 Uhrzeit und Verhaeltnis (Hebel 1:400).
    text = re.sub(_FREI_VOR + r"(\d{1,2}):(\d{2})(?::\d{2})?(?![\w:])(?:\s?Uhr\b)?", _uhrzeit, text)
    text = re.sub(_FREI_VOR + r"(\d+):(\d+)(?![\w:.])", r"\1 zu \2", text)
    # Vorzeichen vor einer freistehenden Zahl (vor den Kommazahlen, die kein Zeichen davor dulden).
    text = re.sub(rf"(?<![\w.,\-–]){_VZ}(?=\d[\d.,]*(?![\w]))", lambda m: "plus " if m.group(0) == "+" else "minus ", text)
    # 5 Tausenderpunkte (mindestens zwei Gruppen, oder mit Komma dahinter): Punkte weg.
    text = re.sub(_FREI_VOR + r"(\d{1,3}(?:\.\d{3}){2,})" + _FREI_NACH, lambda m: m.group(1).replace(".", ""), text)
    text = re.sub(_FREI_VOR + r"(\d{1,3}(?:\.\d{3})+),(\d+)" + _FREI_NACH,
                  lambda m: m.group(1).replace(".", "") + "," + m.group(2), text)
    # 6 Kommazahlen: „Komma“; bis zwei Stellen als Zahl, laengere einzeln.
    text = re.sub(_FREI_VOR + r"(\d+)[.,](\d+)" + _FREI_NACH,
                  lambda m: f"{int(m.group(1))} Komma {_nachkomma(m.group(2))}", text)
    # 7 Prozent.
    text = re.sub(r"(\d)\s?%", r"\1 Prozent", text)
    text = re.sub(r"[ \t]{2,}", " ", text)
    return text if anfang_leer else text.lstrip(" ")
