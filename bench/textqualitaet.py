#!/usr/bin/env python3
"""
Formale Verwertbarkeit der Modellantworten bestimmen.

Die Latenztabellen sagen nichts darueber, *ob* eine Antwort lesbar ist. Auf dem
Edge-Pfad ist genau das die entscheidende Frage: Qwen2-VL-2B liefert dort in
keinem Lauf verwertbaren Text, Qwen3-VL-2B beginnt brauchbar und kippt nach
wenigen Saetzen in eine Wiederholung. Ohne eine nachvollziehbare Einteilung
bliebe dieser Unterschied in der Auswertung unsichtbar.

Geprueft wird ausschliesslich *formale* Verwertbarkeit -- ob ueberhaupt lesbarer
Text entstanden ist. Ob der Inhalt stimmt, ist eine inhaltliche Bewertung und
bleibt dem Autor vorbehalten (Qualitaetsspalte im Anhang).

    python3 textqualitaet.py results/*.jsonl

Klassen:

    intakt        durchgehend lesbarer Text
    teilschleife  lesbarer Anfang, dann Wiederholungen
    schleife      ueberwiegend Wiederholung eines Satzes oder Wortes
    fremdzeichen  Code-Bezeichner, CJK-Zeichen, Ersetzungszeichen im Text
    leer          zu kurz fuer eine Aussage

Warnung aus der Praxis: Eine reine Wiederholungsheuristik hat den Qwen2-VL-Lauf
zunaechst zu einem Drittel als "intakt" ausgewiesen. Das waren in Wahrheit sehr
kurze Ausgaben wie "Das Bild ermutertTracey,output: ..." -- Gibberish, nur zu
kurz, um als Schleife aufzufallen. Deshalb wird der Fremdzeichenanteil *vor*
der Wiederholungsquote geprueft und auf kurze Ausgaben ein strengerer
Massstab angelegt.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from collections import Counter, defaultdict
from pathlib import Path

# Marken- und Eigennamen, die in Versalien geschrieben werden und sonst als
# Code-Bezeichner durchgingen. Claude nennt LEGO-Sets beim Namen -- das ist
# eine korrekte Antwort, keine Degeneration.
ERLAUBTE_VERSALIEN = {"LEGO", "NINJAGO", "DUPLO", "KIBA", "TIPTOI",
                      "DreamZzz", "reamZzz", "ZZZ"}

# Bezeichner, die in Antworten fuer Kinder nichts zu suchen haben und im
# degenerierten Zustand gehaeuft auftreten: Methodenaufrufe, Konstanten aus
# Programmbibliotheken, Auszeichnungsreste.
CODE_MUSTER = re.compile(
    r"""(?x)
    \b[a-z]+[A-Z][a-zA-Z]*\(          # camelCase mit Klammer: getValue(
    | \.[A-Za-z_]+\(                  # Methodenaufruf: .AddWithValue(
    | \b[A-Z]{5,}\b                   # Versalienblock: INTERRUPTION, CONDS
    | \*/|/\*|\*\*\*                  # Kommentarreste
    | ::|=>|->                        # Operatoren
    | \b(?:exports|import|json|null|void|struct|printf)\b
    | [a-zäöüß]{3,}[A-Z][a-z]{2,}     # verschmolzene Woerter: zuerstUCCESS,
                                      # einodelo, explainingItem
    """
)


def wortfolge(text: str) -> list[str]:
    return re.findall(r"\w+", text.lower())


def klassifiziere(text: str) -> str:
    """Formale Klasse einer Antwort. Siehe Modulkopf fuer die Bedeutung."""
    if not text:
        return "leer"
    woerter = wortfolge(text)
    if len(woerter) < 5:
        return "leer"

    # Fremdzeichen zuerst: sie sind das eindeutigste Signal und treten auch in
    # kurzen Ausgaben auf, wo die Wiederholungsquote noch unauffaellig ist.
    #
    # Typografische Zeichen (Apostroph, Gedankenstrich, Anfuehrungszeichen)
    # sind ausgenommen: sie stehen in jeder sauberen Antwort und haben eine
    # erste Fassung dieser Pruefung unbrauchbar gemacht -- 100 % der
    # englischen Hybrid-Antworten galten wegen "It’s" als degeneriert.
    typografisch = set("’‘“”„–—…  ")
    ausserhalb = sum(1 for c in text
                     if c not in typografisch and (ord(c) > 0x2000 or c == "�"))
    if ausserhalb / max(len(text), 1) > 0.003:
        return "fremdzeichen"
    treffer = [m for m in CODE_MUSTER.findall(text)
               if m.strip() not in ERLAUBTE_VERSALIEN]

    # Ein einzelner Code-Bezeichner genuegt bereits. Cloud und Hybrid erzeugen
    # ueber 600 Laeufe hinweg keinen einzigen, waehrend im Qwen2-VL-Lauf schon
    # ein Treffer den Zerfall anzeigt: "a reading and explainingItem for
    # children" liest sich auf den ersten Blick sauber, ist es aber nicht.
    if treffer:
        return "fremdzeichen"

    # Aufzaehlungsketten: "#[1] #2 #3 #4 ..." oder "1000, 1000, 1000, ...".
    # Formal lesbar, aber keine Antwort -- und wortweise unauffaellig, weil
    # Ziffern als eigene Woerter zaehlen.
    if len(re.findall(r"#\s*\[?\d+\]?", text)) >= 4:
        return "schleife"

    # Wiederholung: Anteil einzigartiger Woerter. Kurze Antworten haben
    # natuerlicherweise wenig Wiederholung, deshalb erst ab 15 Woertern.
    einzigartig = len(set(woerter)) / len(woerter)
    if len(woerter) >= 15:
        if einzigartig < 0.35:
            return "schleife"
        if einzigartig < 0.55:
            return "teilschleife"

    # Satzweise Wiederholung faengt Faelle, die wortweise unauffaellig sind:
    # dreizehnmal derselbe Satz hat eine hohe Wortvielfalt.
    saetze = [s.strip() for s in re.split(r"(?<=[.!?])\s+", text) if len(s.strip()) > 20]
    if len(saetze) >= 3:
        haeufigster = Counter(saetze).most_common(1)[0][1]
        if haeufigster / len(saetze) > 0.5:
            return "schleife"
        if haeufigster >= 2:
            return "teilschleife"

    return "intakt"


def auswerten(records: list[dict]) -> dict:
    """Verteilung je Modell und Sprache, nur gewertete Laeufe."""
    ok = [r for r in records
          if r.get("status") == "ok" and not r.get("warmup")]
    gruppen: dict[tuple[str, str], list[dict]] = defaultdict(list)
    for r in ok:
        gruppen[(r.get("model", "?"), r.get("prompt_lang", "?"))].append(r)
    return {
        schluessel: Counter(klassifiziere(r.get("response_text", "")) for r in runs)
        for schluessel, runs in gruppen.items()
    }


KLASSEN = ["intakt", "teilschleife", "schleife", "fremdzeichen", "leer"]

# Klassen, bei denen ueberhaupt lesbarer Text entstanden ist.
VERWERTBAR = {"intakt"}


def selbsttest() -> int:
    """Prueft die Einteilung an Faellen aus den echten Messreihen.

    Jeder Fall hat einmal zu einer Fehleinschaetzung gefuehrt; ohne diese
    Pruefung waere eine spaetere Anpassung der Muster ein Blindflug.
    """
    faelle = [
        # (Text, erwartet verwertbar?, Herkunft)
        ("Das ist ein schoenes Buch mit bunten Bildern. Ein Kind liest darin "
         "und freut sich sehr ueber die Geschichte.", True, "Normalfall"),
        ('Hier steht "LEGO DreamZzz" und darunter "Albtraum-Haischiff" - das '
         "ist ein riesiges Lego-Set fuer Kinder ab acht Jahren.",
         True, "Cloud: Produktname in Versalien, keine Degeneration"),
        ("It is warm. It’s made with love, probably in a kitchen where "
         "someone cared about the meal they prepared today.",
         True, "Hybrid en: typografisches Apostroph"),
        ("DuFETCH, einodelo.SDKjsonp; ein Kind *((.) und.ConnectionString.",
         False, "Qwen2-VL: Code-Bezeichner"),
        ("Das Bild zuerstUCCESS, dann #[1] #2 #3 #4 #5 #6 #7 #8 #9 #10",
         False, "Qwen2-VL: verschmolzenes Wort und Ziffernkette"),
        ("I'm K3, a reading and explainingItem for children. A 3-year old is "
         "holding me up to something andvider wants me to tell them about it. "
         "I can see the picture, but not what's inside.",
         False, "Qwen2-VL en: liest sich sauber, ist es nicht"),
        ("Die Figuren sind bunt. " * 8, False, "Qwen3-VL: Satzwiederholung"),
        ("kurz", False, "zu kurz"),
    ]
    fehler = 0
    for text, erwartet, herkunft in faelle:
        klasse = klassifiziere(text)
        ist = klasse in VERWERTBAR
        marke = "ok    " if ist == erwartet else "FEHLER"
        if ist != erwartet:
            fehler += 1
        print(f"  {marke} {klasse:13} {herkunft}")
    print(f"\n{len(faelle) - fehler} von {len(faelle)} korrekt")
    return 1 if fehler else 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("files", nargs="*", type=Path)
    parser.add_argument("--beispiele", type=int, default=0,
                        help="so viele Beispielantworten je Klasse zeigen")
    parser.add_argument("--selbsttest", action="store_true",
                        help="Einteilung an bekannten Faellen pruefen")
    args = parser.parse_args()

    if args.selbsttest:
        return selbsttest()
    if not args.files:
        parser.error("keine Dateien angegeben (oder --selbsttest verwenden)")

    records = []
    for pfad in args.files:
        if pfad.name.endswith("_env.json"):
            continue
        with pfad.open(encoding="utf-8") as fh:
            records.extend(json.loads(z) for z in fh if z.strip())
    if not records:
        print("FEHLER: keine Datensaetze gefunden.", file=sys.stderr)
        return 1

    verteilung = auswerten(records)
    kopf = f"{'Modell':<24} {'Spr':<4} {'n':>4}  " + "  ".join(f"{k:>13}" for k in KLASSEN)
    print(kopf)
    print("-" * len(kopf))
    for (modell, lang), zaehler in sorted(verteilung.items()):
        n = sum(zaehler.values())
        zellen = []
        for k in KLASSEN:
            v = zaehler.get(k, 0)
            zellen.append(f"{v:>4} ({100 * v / n:4.1f}%)" if v else f"{'-':>13}")
        print(f"{modell[:24]:<24} {lang:<4} {n:>4}  " + "  ".join(zellen))

    print("\nGeprueft wird nur, ob lesbarer Text entstanden ist --")
    print("nicht, ob der Inhalt zutrifft. Das bleibt der Qualitaetsspalte.")

    if args.beispiele:
        ok = [r for r in records if r.get("status") == "ok" and not r.get("warmup")]
        nach_klasse: dict[str, list[dict]] = defaultdict(list)
        for r in ok:
            nach_klasse[klassifiziere(r.get("response_text", ""))].append(r)
        for k in KLASSEN:
            for r in nach_klasse.get(k, [])[:args.beispiele]:
                text = " ".join((r.get("response_text") or "").split())
                print(f"\n[{k}] {r.get('model', '?')} / {r.get('prompt_lang')} / {r.get('image', '?')[:22]}")
                print(f"  {text[:200]}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
