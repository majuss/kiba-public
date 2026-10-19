#!/usr/bin/env python3
"""
LaTeX-Tabellen fuer den Anhang der Masterarbeit erzeugen.

Liest die Benchmark-Rohdaten und schreibt fertige ``.tex``-Dateien, die im
Anhang per ``\\input`` eingebunden werden. Damit bleiben Arbeit und Messdaten
gekoppelt: ein neuer Lauf, ein erneuter Aufruf, aktuelle Tabellen -- kein
Abtippen, keine Zahlendrift zwischen JSONL und Dokument.

    python3 make_appendix.py results/*.jsonl

Erzeugt im Tabellenverzeichnis der Arbeit ($KIBA_THESIS/tables, ohne
KIBA_THESIS in out/tables im Repository):

    antworten_cloud.tex     Rohantworten je Architektur, gruppiert nach Bild
    antworten_edge.tex      und Sprache, mit leerer Qualitaetsspalte
    antworten_hybrid.tex
    latenzen.tex            alle Zeitmessungen, ein Eintrag je Bild/Sprache/
                            Architektur, mit Median und Spannweite
    messreihen.tex          Umfang und Reproduktionsangaben je Lauf

Die Qualitaetsspalte bleibt bewusst leer: sie wird vom Autor ausgefuellt.
Ein Skript, das Qualitaet selbst einträgt, wuerde eine Bewertung erfinden.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import statistics
import sys
from collections import defaultdict
from pathlib import Path

# Reihenfolge der Architekturen in allen Tabellen. Cloud zuerst, weil sie im
# Geraet laeuft; danach die beiden Messgegenstaende.
ARCH_ORDER = ["cloud", "edge-qwen2", "edge-qwen3", "hybrid"]

ARCH_LABEL = {
    "cloud": "Cloud (Claude Sonnet 4.6)",
    "edge-qwen2": "Edge (Qwen2-VL-2B INT4, Hailo-10H)",
    "edge-qwen3": "Edge (Qwen3-VL-2B, Hailo-10H)",
    "hybrid": "On-Premise (Qwen3-VL-8B, llama.cpp)",
}


# Kurzname in den Latenztabellen. Die Rohdaten fuehren die Variante C intern
# weiter als "hybrid"; in der Arbeit heisst sie On-Premise.
ARCH_SHORT = {"hybrid": "on-premise"}


def arch_key(r: dict) -> str:
    """Architektur, auf dem Edge-Pfad um die Modellgeneration ergaenzt.

    Qwen2-VL und Qwen3-VL laufen beide als "edge" auf demselben Hailo-10H;
    ohne diese Unterscheidung fielen zwei Messreihen in einer Tabelle zusammen.
    """
    arch = r.get("architecture", "?")
    if arch != "edge":
        return arch
    modell = r.get("model", "")
    if "Qwen3" in modell:
        return "edge-qwen3"
    if "Qwen2" in modell:
        return "edge-qwen2"
    return arch


LANG_LABEL = {"de": "de", "en": "en"}


def tex_escape(text: str) -> str:
    """Sonderzeichen fuer LaTeX maskieren.

    Die Rohantworten enthalten Anfuehrungszeichen, Prozentzeichen und
    gelegentlich Backslashes aus degenerierten Ausgaben des Edge-Modells --
    unmaskiert bricht der Build ab oder verschluckt den Rest der Zeile.

    Ausserdem antworten die Modelle gelegentlich mit typografischen
    Anfuehrungszeichen und sogar mit chinesischen Schriftzeichen (Claude
    benennt bei Bild 5 das Zeichen 龙). Das Dokument setzt mit pdflatex und
    ``inputenc``; dort brechen CJK-Zeichen den Lauf mit "Unicode character
    not set up for use with LaTeX" ab. Sie werden deshalb ersetzt statt
    weitergereicht -- und der Ersatz benennt, was dort stand, damit die
    Antwort nachvollziehbar bleibt.
    """
    if text is None:
        return ""

    # Umbruchpunkte VOR dem Maskieren einfuegen.
    #
    # Die degenerierte Edge-Ausgabe erzeugt Ketten wie "1.1.1.1.1..." ueber
    # hunderte Zeichen. LaTeX findet darin keine Trennstelle und schiebt die
    # Zeile bis zu 84 cm ueber den Satzspiegel -- die Tabelle waere unlesbar.
    #
    # Der Platzhalter \x00 wird erst nach dem Maskieren durch \allowbreak
    # ersetzt. Wuerde man den Befehl hier schon einsetzen, zerlegte ihn die
    # Maskierung anschliessend in seine Einzelzeichen.
    text = " ".join(text.split())
    text = re.sub(r"\S{40,}", lambda m: "\x00".join(m.group(0)), text)

    # Reihenfolge ist wichtig: Der Backslash zuerst, sonst wuerden die
    # Backslashes der spaeter eingesetzten Befehle mitmaskiert. Er wird
    # deshalb auf einen Platzhalter abgebildet und ganz am Ende aufgeloest.
    replacements = [
        ("\\", "\x01"),
        ("&", r"\&"),
        ("%", r"\%"),
        ("$", r"\$"),
        ("#", r"\#"),
        ("_", r"\_"),
        ("{", r"\{"),
        ("}", r"\}"),
        ("~", r"\textasciitilde{}"),
        ("^", r"\textasciicircum{}"),
        ("<", r"\textless{}"),
        (">", r"\textgreater{}"),
        # Typografische Zeichen aus den Modellantworten auf das abbilden,
        # was das Dokument ohnehin setzt. Anfuehrungszeichen werden einzeln
        # ersetzt, nicht paarweise zu \enquote{...}: kommt ein oeffnendes
        # ohne schliessendes vor -- bei abgeschnittenen Antworten der
        # Normalfall --, bliebe sonst eine offene Klammer stehen und der
        # Build braeche ab.
        ("’", "'"),
        ("‘", "'"),
        # Doppelte Anfuehrungszeichen als Befehle setzen, nie als '"':
        # Mit babel/ngerman ist '"' ein Kurzbefehl, und '"L' oder '"Z'
        # erscheinen dann als "LL" bzw. "SZ" im Satz.
        ("\"", r"\textquotedbl{}"),
        ("„", r"\glqq{}"),
        ("“", r"\textquotedblleft{}"),
        ("”", r"\textquotedblright{}"),
        ("–", "--"),
        ("—", "---"),
        ("…", r"\dots{}"),
    ]
    for old, new in replacements:
        text = text.replace(old, new)

    # Alles jenseits von Latin-1 und Latin Extended-A ersetzen. Genau diesen
    # Bereich deckt die T1-Kodierung ab; schon ein einzelnes Zeichen darueber
    # (etwa U+01F1 aus Extended-B oder ein CJK-Zeichen) bricht den gesamten
    # Build ab. Ausgewiesen bleibt es lesbar und der Codepunkt nachschlagbar.
    out = []
    for ch in text:
        if ch == "\x00":
            out.append(ch)          # Platzhalter unveraendert durchreichen
        elif ord(ch) > 0x17F:
            out.append(rf"\textit{{[Zeichen U+{ord(ch):04X}]}}")
        else:
            out.append(ch)
    text = "".join(out)

    # Jetzt erst die Platzhalter zu LaTeX-Befehlen machen -- sie koennen
    # nicht mehr Opfer der Maskierung werden.
    text = text.replace("\x00", r"\allowbreak{}")
    text = text.replace("\x01", r"\textbackslash{}")

    return text


def short_image(name: str) -> str:
    """``img03_20260905_183714_f6e3413b_proc_.jpg`` -> ``img03``.

    Der volle Dateiname sprengt jede Tabellenspalte; die laufende Nummer
    genuegt zur Identifikation, die Zuordnung steht in der Bildtabelle.
    """
    return name.split("_")[0] if "_" in name else name


def load(paths: list[Path]) -> list[dict]:
    records = []
    for path in paths:
        if path.name.endswith("_env.json"):
            continue
        with path.open(encoding="utf-8") as fh:
            for line in fh:
                line = line.strip()
                if line:
                    records.append(json.loads(line))
    return records


def fmt(value: float | None, digits: int = 2) -> str:
    """Zahl oder Gedankenstrich. Nie eine Null fuer einen fehlenden Wert."""
    if value is None:
        return "--"
    return f"{value:.{digits}f}".replace(".", ",")


def describe(values: list[float]) -> tuple[float | None, float | None, float | None]:
    if not values:
        return None, None, None
    return statistics.median(values), min(values), max(values)


# --------------------------------------------------------------------------
# Antworttabellen je Architektur
# --------------------------------------------------------------------------

def answer_head(caption: str, label: str) -> str:
    """Kopf der Antworttabelle.

    Bewusst zusammengesetzt statt als Formatvorlage: LaTeX-Kommentare beginnen
    mit ``%``, was jede prozentbasierte Formatierung sprengt, und ``{}`` sind
    in LaTeX allgegenwaertig, was ``str.format`` ausschliesst.
    """
    header = (r"\textbf{Bild} & \textbf{Spr} & \textbf{n} & "
              r"\textbf{Antwort} & \textbf{Qualität} \\")
    return "\n".join([
        r"% Automatisch erzeugt von bench/make_appendix.py -- nicht von Hand aendern.",
        r"\begin{longtable}{@{}p{0.055\textwidth}p{0.030\textwidth}"
        r"p{0.030\textwidth}p{0.60\textwidth}p{0.16\textwidth}@{}}",
        r"\caption{" + caption + "}",
        r"\label{tab:" + label + r"} \\",
        r"\toprule",
        header,
        r"\midrule",
        r"\endfirsthead",
        r"\multicolumn{5}{@{}l}{\small\itshape Fortsetzung von "
        r"Tabelle~\ref{tab:" + label + r"}} \\",
        r"\toprule",
        header,
        r"\midrule",
        r"\endhead",
        r"\midrule",
        r"\multicolumn{5}{r@{}}{\small\itshape Fortsetzung auf der nächsten Seite} \\",
        r"\endfoot",
        r"\bottomrule",
        r"\endlastfoot",
        "",
    ])


# Inhaltliche Bewertung (Spalte "Qualitaet"). Die Werte stammen aus der
# Annotation des Autors; nicht annotierte Zeilen tragen einen Vorschlag von
# Claude Code und werden im Satz mit * gekennzeichnet. Zuordnung ueber die
# SHA-256-Pruefsumme des Antworttexts, damit eine Neuerzeugung der Tabellen die
# Bewertungen nicht verliert.
REPO = Path(__file__).resolve().parent.parent
# Zielverzeichnis der Arbeit. Ohne KIBA_THESIS landen die Dateien in out/.
THESIS = Path(os.environ.get("KIBA_THESIS", REPO / "out"))
RATING_FILE = Path(__file__).resolve().parent / "results" / "bewertung_qualitaet.json"
RATING_LABEL = {"0": "nicht verwertbar", "s": "schlecht", "m": "mittel",
                "g": "gut", "e": "exzellent"}


def load_ratings() -> dict[tuple[str, str], tuple[str, str]]:
    if not RATING_FILE.is_file():
        return {}
    data = json.loads(RATING_FILE.read_text(encoding="utf-8"))
    return {(b["architektur"], b["antwort_sha256"]): (b["bewertung"], b["quelle"])
            for b in data.get("bewertungen", [])}


def rating_cell(ratings: dict, arch: str, text: str) -> tuple[str, bool]:
    """LaTeX-Zelle fuer die Qualitaetsspalte und ob es ein Vorschlag ist."""
    key = (arch, hashlib.sha256((text or "").encode("utf-8")).hexdigest())
    if key not in ratings:
        return "", False
    value, source = ratings[key]
    # Nur unbestätigte Vorschläge (quelle "claude-code") erhalten einen Stern.
    proposal = not source.startswith("autor")
    return RATING_LABEL.get(value, value) + ("*" if proposal else ""), proposal


# Laengere Antworten werden im Anhang gekuerzt abgedruckt. Grund: Eine
# Tabellenzeile kann in longtable nicht ueber eine Seite hinaus umbrechen.
# Degenerierte Edge-Ausgaben laufen bis zur Tokengrenze (bis ~29 000 Zeichen)
# und erzeugten sonst leere Zwischenseiten. Der volle Wortlaut steht in den
# Rohdaten; die gekuerzte Zeile nennt die volle Laenge.
MAX_ANSWER_CHARS = 1000


def shorten_answer(text: str) -> tuple[str, int | None]:
    """Gibt (Text, volle Laenge) zurueck; volle Laenge nur, wenn gekuerzt."""
    norm = " ".join((text or "").split())
    if len(norm) <= MAX_ANSWER_CHARS:
        return text, None
    head = norm[:MAX_ANSWER_CHARS]
    if " " in head[MAX_ANSWER_CHARS // 2:]:
        head = head.rsplit(" ", 1)[0]
    return head, len(norm)


def write_answer_table(records: list[dict], arch: str, out_dir: Path,
                       sample: int = 3) -> Path | None:
    """Eine Tabelle je Architektur, gruppiert nach Bild und Sprache.

    Gezeigt werden *verschiedene* Antworten mit ihrer Haeufigkeit, nicht alle
    Wiederholungen: bei einem deterministischen Modell waeren zehn identische
    Zeilen je Gruppe nur Papier. Die Haeufigkeit in der Spalte ``n`` ist
    zugleich ein Ergebnis -- sie zeigt, wie reproduzierbar geantwortet wurde.

    Antwortet ein Modell jedes Mal anders (die Cloud tut das: 95 von 100
    Antworten sind verschieden), waere die vollstaendige Liste zwanzig Seiten
    lang und muesste vom Autor zwanzig Seiten weit bewertet werden. Deshalb
    zeigt ``sample`` je Gruppe hoechstens so viele Antworten; die Kopfzeile
    weist die tatsaechliche Zahl aus, damit die Auswahl nicht als
    Vollstaendigkeit missverstanden wird.
    """
    runs = [r for r in records
            if arch_key(r) == arch
            and r.get("status") == "ok"
            and not r.get("warmup")]
    if not runs:
        return None

    groups: dict[tuple[str, str], list[dict]] = defaultdict(list)
    for r in runs:
        groups[(r["image"], r.get("prompt_lang", "?"))].append(r)

    # Wie viele verschiedene Antworten gibt es insgesamt?
    distinct_total = sum(len({r.get("response_text") for r in g})
                         for g in groups.values())
    truncated = distinct_total > sample * len(groups)
    all_distinct = distinct_total == len(runs)

    lines: list[str] = []
    any_cut = False
    ratings = load_ratings()
    any_proposal = False

    for (image, lang), items in sorted(groups.items()):
        by_text: dict[str, list[dict]] = defaultdict(list)
        for r in items:
            by_text[r.get("response_text") or ""].append(r)

        # Haeufigste Antwort zuerst -- sie ist die typische.
        ordered = sorted(by_text.items(), key=lambda kv: -len(kv[1]))
        shown = ordered[:sample]

        for text, same in shown:
            shown_text, full_len = shorten_answer(text)
            body = tex_escape(shown_text) or r"\textit{(leere Antwort)}"
            if full_len is not None:
                any_cut = True
                body += (rf" \textit{{[gekürzt, vollständig "
                         rf"{full_len} Zeichen]}}")
            if same[0].get("hit_token_limit"):
                body += r" \textbf{[Token-Limit]}"
            quality, proposal = rating_cell(ratings, arch, text)
            any_proposal = any_proposal or proposal
            lines.append(
                f"{short_image(image)} & {LANG_LABEL.get(lang, lang)} & "
                f"{len(same)} & {body} & {quality} \\\\"
            )

        # Weggelassene Antworten ausweisen statt stillschweigend kuerzen.
        rest = len(ordered) - len(shown)
        if rest > 0:
            covered = sum(len(v) for _, v in shown)
            lines.append(
                rf"& & & \textit{{\footnotesize {rest} weitere, jeweils "
                rf"abweichende Antwort(en). {covered} von {len(items)} Läufen "
                rf"sind oben abgedruckt.}} & \\"
            )
        lines.append(r"\addlinespace")

    caption = (f"Rohantworten {ARCH_LABEL.get(arch, arch)}. "
               f"{len(runs)} gewertete Läufe, {distinct_total} davon im Wortlaut "
               f"verschieden. Die Spalte n gibt an, wie oft die Antwort wortgleich "
               f"auftrat.")
    if truncated:
        caption += (f" Je Bild und Sprache sind höchstens {sample} Antworten "
                    f"abgedruckt. Der vollständige Wortlaut aller Läufe steht in "
                    f"den Rohdaten (Abschnitt~\\ref{{sec:primaerdaten}}).")
        if all_distinct:
            caption += (f" Da jede Antwort nur einmal auftrat, sind es die Läufe 1 "
                        f"bis {sample} in dieser Reihenfolge.")

    if any_cut:
        caption += (f" Antworten mit mehr als {MAX_ANSWER_CHARS} Zeichen sind "
                    f"gekürzt abgedruckt und mit ihrer vollen Länge vermerkt.")
        if not truncated:
            caption += (" Der vollständige Wortlaut steht in den Rohdaten "
                        "(Abschnitt~\\ref{sec:primaerdaten}).")
    if any_proposal:
        caption += (" Mit * markierte Bewertungen sind Vorschläge von Claude Code "
                    "(Abschnitt~\\ref{sec:anhang_antworten}).")
    lines = [answer_head(caption, f"antworten_{arch}")] + lines
    lines.append(r"\end{longtable}")
    lines.append("")

    path = out_dir / f"antworten_{arch}.tex"
    path.write_text("\n".join(lines), encoding="utf-8")
    note = f", davon {sample} je Gruppe abgedruckt" if truncated else ""
    print(f"  {path.name}: {len(runs)} Läufe, {len(groups)} Gruppen, "
          f"{distinct_total} verschiedene Antworten{note}")
    return path


# --------------------------------------------------------------------------
# Befunde der Kriterienpruefung
# --------------------------------------------------------------------------

CRITERIA_FILE = RATING_FILE.parent / "pruefung_kriterien.json"
CRITERIA_ARCH = ["cloud", "hybrid", "edge-qwen3", "edge-qwen2"]


def criteria_head(caption: str, label: str) -> str:
    header = (r"\textbf{Antwort} & \textbf{Art} & \textbf{Befund und Beleg} & "
              r"\textbf{Urteil} \\")
    return "\n".join([
        r"% Automatisch erzeugt von bench/make_appendix.py -- nicht von Hand aendern.",
        r"\begin{longtable}{@{}>{\raggedright\arraybackslash}p{0.17\textwidth}"
        r">{\raggedright\arraybackslash}p{0.09\textwidth}"
        r">{\raggedright\arraybackslash}p{0.45\textwidth}"
        r">{\raggedright\arraybackslash}p{0.165\textwidth}@{}}",
        r"\caption{" + caption + "}",
        r"\label{tab:" + label + r"} \\",
        r"\toprule", header, r"\midrule", r"\endfirsthead",
        r"\multicolumn{4}{@{}l}{\small\itshape Fortsetzung von "
        r"Tabelle~\ref{tab:" + label + r"}} \\",
        r"\toprule", header, r"\midrule", r"\endhead",
        r"\midrule",
        r"\multicolumn{4}{r@{}}{\small\itshape Fortsetzung auf der nächsten Seite} \\",
        r"\endfoot", r"\bottomrule", r"\endlastfoot", "",
    ])


def beleg_tex(beleg: str) -> str:
    """Beleg als Text, URLs als \\url, damit sie umbrechen."""
    parts = []
    for part in [b.strip() for b in (beleg or "").split(",") if b.strip()]:
        parts.append(r"\url{" + part + "}" if part.startswith("http")
                     else tex_escape(part))
    return ", ".join(parts)


def write_criteria_table(out_dir: Path) -> Path | None:
    """Alle Befunde und Hinweise der Kriterienpruefung, eine Zeile je Befund.

    Antworten ohne Befund und Antworten in Wiederholungsschleife oder
    Zeichenzerfall stehen nicht einzeln in der Tabelle. Die Beschriftung nennt
    ihre Zahl, damit die Liste nicht als vollstaendige Bewertung erscheint.
    """
    if not CRITERIA_FILE.is_file():
        return None
    data = json.loads(CRITERIA_FILE.read_text(encoding="utf-8"))
    ratings = json.loads(RATING_FILE.read_text(encoding="utf-8"))["bewertungen"]
    by_sha = {(b["architektur"], b["antwort_sha256"]): b for b in ratings}

    rows: list[str] = []
    listed = 0
    for arch in CRITERIA_ARCH:
        checks = sorted((p for p in data["pruefungen"] if p["architektur"] == arch
                         and (p["befunde"] or p["hinweise"])),
                        key=lambda p: (p["bild"], p["sprache"], p.get("lauf") or 0))
        for p in checks:
            listed += 1
            short = ARCH_SHORT_CRIT.get(arch, arch)
            first = rf"{short} {p['bild']} {p['sprache']}"
            if p.get("lauf"):
                first += rf"\newline Lauf {p['lauf']}"
            b = by_sha.get((arch, p["antwort_sha256"]), {})
            value = RATING_LABEL.get(b.get("bewertung", ""), "")
            if b.get("bewertung_autor") and b["bewertung_autor"] != b.get("bewertung"):
                # Abwertung nach der Kriterienprüfung. Unbestätigt mit Stern.
                star = "*" if b.get("quelle") == "claude-code" else ""
                verdict = (RATING_LABEL[b["bewertung_autor"]] + r" $\rightarrow$ "
                           + value + star)
            else:
                verdict = value
            items = ([("Befund", f) for f in p["befunde"]]
                     + [("Hinweis", f) for f in p["hinweise"]])
            for i, (art, f) in enumerate(items):
                cell = rf"\textit{{{f['kriterium']}:}} {tex_escape(f['detail'])}"
                if f.get("beleg"):
                    cell += rf"\newline{{\footnotesize Beleg: {beleg_tex(f['beleg'])}}}"
                rows.append(f"{first if i == 0 else ''} & {art} & {cell} & "
                            f"{verdict if i == 0 else ''} \\\\")
            rows.append(r"\addlinespace")

    total = len(data["pruefungen"])
    caption = (f"Befunde der Kriterienprüfung. Aufgeführt sind {listed} der {total} "
               r"bewerteten Antworten, die übrigen sind ohne Befund oder nicht "
               r"lesbar. \textit{Befund} heißt, die Antwort gilt als nicht "
               r"semantisch korrekt. \textit{Hinweis} heißt, die Stelle ist "
               r"ungenau, begründet nach der Regel aber keinen Befund. Vorbereitet von "
               r"Claude Code und vom Autor bestätigt. Ein Pfeil zeigt die Abwertung des "
               r"Gesamturteils nach der Prüfung.")
    lines = [criteria_head(caption, "kriterien_befunde")] + rows + [r"\end{longtable}", ""]
    path = out_dir / "kriterien_befunde.tex"
    path.write_text("\n".join(lines), encoding="utf-8")
    print(f"  {path.name}: {listed} Antworten mit Befund oder Hinweis")
    return path


ARCH_SHORT_CRIT = {"cloud": "Cloud", "hybrid": "On-Prem.",
                   "edge-qwen3": "Qwen3-2B", "edge-qwen2": "Qwen2-2B"}


# --------------------------------------------------------------------------
# Latenztabelle
# --------------------------------------------------------------------------

def latency_head() -> str:
    """Kopf der Latenztabelle.

    Neun Spalten mit Median *und* Spannweite passen bei 155 mm Satzspiegel
    nicht nebeneinander -- der erste Entwurf ragte 24 mm hinaus. Deshalb
    ``\\footnotesize`` und die Spannweite in einer zweiten Zeile unter dem
    Median statt in Klammern dahinter.
    """
    header = (r"\textbf{Arch.} & \textbf{Bild} & \textbf{Spr} & \textbf{n} & "
              r"\textbf{TTFT} & \textbf{Satz 1} & \textbf{Audio} & "
              r"\textbf{Gesamt} & \textbf{tok/s} \\")
    unit = r" & & & & \multicolumn{4}{c}{\scriptsize Sekunden} & \\"
    return "\n".join([
        r"% Automatisch erzeugt von bench/make_appendix.py -- nicht von Hand aendern.",
        r"{\footnotesize",
        r"\zebrafalse  % zweizeilige Zellen (Median/Spannweite)",
        r"\renewcommand{\arraystretch}{1.0}\setlength{\aboverulesep}{0.4ex}\setlength{\belowrulesep}{0.65ex}",
        r"\setlength{\tabcolsep}{4pt}",
        r"\begin{longtable}{@{}llcr rrrr r@{}}",
        r"\caption{Latenzen aller Architekturen je Bild und Promptsprache. "
        r"Angegeben ist der Median über $n$ Wiederholungen, darunter kursiv die "
        r"Spannweite. TTFT: Zeit bis zum ersten Token. Satz~1: Zeitpunkt, zu dem "
        r"der erste vollständige Satz als Text vorliegt. Audio: Zeitpunkt, ab dem "
        r"die Sprachausgabe beginnen könnte.}",
        r"\label{tab:latenzen} \\",
        r"\toprule",
        header,
        unit,
        r"\midrule",
        r"\endfirsthead",
        r"\multicolumn{9}{@{}l}{\itshape Fortsetzung von "
        r"Tabelle~\ref{tab:latenzen}} \\",
        r"\toprule",
        header,
        unit,
        r"\midrule",
        r"\endhead",
        r"\midrule",
        r"\multicolumn{9}{r@{}}{\itshape Fortsetzung auf der nächsten Seite} \\",
        r"\endfoot",
        r"\bottomrule",
        r"\endlastfoot",
        "",
    ])


LATENCY_METRICS = [
    "time_to_first_token_s",
    "time_to_first_sentence_text_s",
    "time_to_first_audio_s",
    "inference_total_s",
]


def write_latency_table(records: list[dict], out_dir: Path) -> Path:
    """Eine Zeile je Architektur, Bild und Sprache; darunter die Zusammenfassung."""
    runs = [r for r in records
            if r.get("status") == "ok" and not r.get("warmup")]

    groups: dict[tuple[str, str, str], list[dict]] = defaultdict(list)
    for r in runs:
        groups[(arch_key(r), r["image"], r.get("prompt_lang", "?"))].append(r)

    lines = [latency_head()]

    def cell(items: list[dict], key: str) -> str:
        """Median, darunter die Spannweite.

        ``\\makecell`` waere schoener, ist aber ein zusaetzliches Paket in
        einer Arbeit, die schon 30 laedt. ``\\shortstack`` gehoert zum Kern
        und leistet hier dasselbe.
        """
        vals = [r[key] for r in items if r.get(key) is not None]
        med, lo, hi = describe(vals)
        if med is None:
            return "--"
        # Bei verschwindender Streuung die Spannweite weglassen: "1,48"
        # ueber "1,48--1,48" sagt nichts und kostet eine Zeile.
        if hi - lo < 0.005:
            return fmt(med)
        return (rf"\shortstack[r]{{{fmt(med)}\\"
                rf"{{\scriptsize\itshape {fmt(lo)}--{fmt(hi)}}}}}")

    current_arch = None
    for (arch, image, lang), items in sorted(
            groups.items(), key=lambda kv: (ARCH_ORDER.index(kv[0][0])
                                            if kv[0][0] in ARCH_ORDER else 99,
                                            kv[0][1], kv[0][2])):
        if current_arch is not None and arch != current_arch:
            lines.append(r"\addlinespace")
        current_arch = arch

        decode = [r["decode_tokens_per_s"] for r in items
                  if r.get("decode_tokens_per_s") is not None]
        med_decode, _, _ = describe(decode)

        row = [
            ARCH_SHORT.get(arch, arch),
            short_image(image),
            LANG_LABEL.get(lang, lang),
            str(len(items)),
            cell(items, "time_to_first_token_s"),
            cell(items, "time_to_first_sentence_text_s"),
            cell(items, "time_to_first_audio_s"),
            cell(items, "inference_total_s"),
            fmt(med_decode, 1),
        ]
        lines.append(" & ".join(row) + r" \\")

    # Zusammenfassung ueber alle Bilder, je Architektur und Sprache.
    lines.append(r"\midrule")
    lines.append(r"\multicolumn{9}{@{}l}{\textbf{Median über alle Bilder}} \\")
    lines.append(r"\addlinespace")

    summary: dict[tuple[str, str], list[dict]] = defaultdict(list)
    for r in runs:
        summary[(arch_key(r), r.get("prompt_lang", "?"))].append(r)

    for (arch, lang), items in sorted(
            summary.items(), key=lambda kv: (ARCH_ORDER.index(kv[0][0])
                                             if kv[0][0] in ARCH_ORDER else 99,
                                             kv[0][1])):
        decode = [r["decode_tokens_per_s"] for r in items
                  if r.get("decode_tokens_per_s") is not None]
        med_decode, _, _ = describe(decode)
        row = [
            rf"\textbf{{{ARCH_SHORT.get(arch, arch)}}}",
            "alle",
            LANG_LABEL.get(lang, lang),
            str(len(items)),
        ]
        for key in LATENCY_METRICS:
            vals = [r[key] for r in items if r.get(key) is not None]
            med, _, _ = describe(vals)
            row.append(rf"\textbf{{{fmt(med)}}}")
        row.append(rf"\textbf{{{fmt(med_decode, 1)}}}")
        lines.append(" & ".join(row) + r" \\")

    lines.append(r"\end{longtable}")
    lines.append(r"}")   # schliesst {\footnotesize
    lines.append("")

    path = out_dir / "latenzen.tex"
    path.write_text("\n".join(lines), encoding="utf-8")
    print(f"  {path.name}: {len(groups)} Zeilen + {len(summary)} Zusammenfassungen")
    return path


# --------------------------------------------------------------------------
# Messreihenuebersicht
# --------------------------------------------------------------------------

def write_series_table(records: list[dict], paths: list[Path], out_dir: Path) -> Path:
    """Umfang, Fehler und Reproduktionsangaben je Messreihe.

    Ohne diese Tabelle waeren die Zahlen der anderen beiden nicht einzuordnen:
    sie nennt Modellartefakt, Prüfsumme und Laufzeitumgebung.
    """
    by_arch: dict[str, list[dict]] = defaultdict(list)
    for r in records:
        by_arch[arch_key(r)].append(r)

    # Umgebungsdateien einlesen, sofern vorhanden.
    envs: dict[str, dict] = {}
    for p in paths:
        env_path = p.with_name(p.stem + "_env.json")
        if env_path.exists():
            try:
                env = json.loads(env_path.read_text(encoding="utf-8"))
                # Die Umgebungsdatei kennt nur "edge"; welches der beiden
                # Edge-Artefakte gemessen wurde, steht im ersten Lauf.
                erster = next((json.loads(z) for z in
                               p.open(encoding="utf-8") if z.strip()), {})
                envs[arch_key({**env, "model": erster.get("model", "")})] = env
            except (OSError, json.JSONDecodeError):
                pass

    lines = [
        r"% Automatisch erzeugt von bench/make_appendix.py -- nicht von Hand aendern.",
        r"\begin{table}[!htbp]",
        r"\centering",
        r"\footnotesize",
        r"\caption{Umfang und Reproduktionskontext der Messreihen}",
        r"\label{tab:messreihen}",
        r"\begin{tabularx}{\textwidth}{@{}lYccc@{}}",
        r"\toprule",
        r"\textbf{Architektur} & \textbf{Modell und Laufzeit} & "
        r"\textbf{gewertet} & \textbf{Warmup} & \textbf{Fehler} \\",
        r"\midrule",
    ]

    for arch in ARCH_ORDER:
        items = by_arch.get(arch)
        if not items:
            continue
        scored = [r for r in items if not r.get("warmup")]
        ok = [r for r in scored if r.get("status") == "ok"]
        failed = [r for r in scored if r.get("status") != "ok"]
        warmups = [r for r in items if r.get("warmup")]

        env = envs.get(arch, {})
        model = tex_escape(items[0].get("model", "?"))
        runtime = tex_escape(str(env.get("runtime") or env.get("accelerator")
                                 or items[0].get("accelerator", "")))
        # Kein \\ in der Zelle -- das beendet die Tabellenzeile. Der
        # Zeilenumbruch innerhalb der X-Spalte entsteht durch den Umbruch
        # selbst, die Laufzeit haengt einfach hinten an.
        desc = rf"\texttt{{{model}}}"
        if runtime:
            desc += rf", {runtime}"

        lines.append(
            f"{ARCH_LABEL.get(arch, arch)} & {desc} & "
            f"{len(ok)} & {len(warmups)} & {len(failed)} \\\\"
        )

    lines += [
        r"\bottomrule",
        r"\end{tabularx}",
        r"\end{table}",
        "",
    ]

    path = out_dir / "messreihen.tex"
    path.write_text("\n".join(lines), encoding="utf-8")
    print(f"  {path.name}: {len([a for a in ARCH_ORDER if a in by_arch])} Architekturen")
    return path


def write_image_table(records: list[dict], out_dir: Path) -> Path:
    """Zuordnung der Kurzbezeichner zu Datei, Aufloesung und Pruefsumme.

    Ohne diese Tabelle sind ``img01`` bis ``img05`` in den anderen Tabellen
    bedeutungslos, und der Bildsatz waere nicht identifizierbar.
    """
    seen: dict[str, dict] = {}
    for r in records:
        name = r.get("image")
        if name and name not in seen:
            seen[name] = r

    lines = [
        r"% Automatisch erzeugt von bench/make_appendix.py -- nicht von Hand aendern.",
        r"\begin{table}[!htbp]",
        r"\centering",
        r"\footnotesize",
        r"\caption{Bildsatz der Messreihen. Alle drei Architekturen verarbeiten "
        r"dieselben Dateien. Die Prüfsumme belegt, dass sie identisch sind.}",
        r"\label{tab:bildsatz}",
        r"\begin{tabular}{@{}llrl@{}}",
        r"\toprule",
        r"\textbf{Kurz} & \textbf{Auflösung} & \textbf{Bytes} & "
        r"\textbf{SHA-256 (gekürzt)} \\",
        r"\midrule",
    ]

    for name in sorted(seen):
        r = seen[name]
        res = r.get("original_resolution") or {}
        dims = f"{res.get('width', '?')}$\\times${res.get('height', '?')}"
        sha = (r.get("file_sha256") or "")[:16]
        lines.append(
            f"{short_image(name)} & {dims} & {r.get('file_bytes', '--')} & "
            rf"\texttt{{{sha}\dots}} \\"
        )

    lines += [
        r"\bottomrule",
        r"\end{tabular}",
        r"\end{table}",
        "",
    ]

    path = out_dir / "bildsatz.tex"
    path.write_text("\n".join(lines), encoding="utf-8")
    print(f"  {path.name}: {len(seen)} Bilder")
    return path


def write_bildtafel(records: list[dict], out_dir: Path, source_dir: Path,
                    figures_dir: Path) -> Path | None:
    """Die Benchmarkbilder selbst als Tafel, drei je Zeile.

    Die Metadatentabelle belegt die Identitaet der Dateien, zeigt aber nicht,
    *was* auf ihnen zu sehen ist. Ohne die Bilder bleiben die Antworttabellen
    unbeurteilbar: Wer die Qualitaetsspalte ausfuellt, muss die Vorlage sehen.

    Die Zuordnung laeuft ueber den SHA-256 aus den Rohdaten, nicht ueber den
    Dateinamen. Ein umbenanntes Original faellt damit auf, statt still ein
    falsches Bild in den Anhang zu setzen.
    """
    seen: dict[str, dict] = {}
    for r in records:
        name = r.get("image")
        if name and name not in seen:
            seen[name] = r

    by_sha = {}
    for p in sorted(source_dir.glob("*")):
        if p.suffix.lower() in {".jpg", ".jpeg", ".png"} and p.is_file():
            by_sha[hashlib.sha256(p.read_bytes()).hexdigest()] = p

    figures_dir.mkdir(parents=True, exist_ok=True)
    entries, fehlend = [], []
    for name in sorted(seen):
        src = by_sha.get(seen[name].get("file_sha256") or "")
        if src is None:
            fehlend.append(name)
            continue
        # Unter dem Messnamen ablegen: der Anhang verweist damit auf denselben
        # Bezeichner wie die Latenz- und Antworttabellen.
        target = figures_dir / f"bench_{short_image(name)}{src.suffix.lower()}"
        target.write_bytes(src.read_bytes())
        entries.append((short_image(name), target.name, src.stem))

    if not entries:
        print("  bildtafel.tex: uebersprungen (keine Bilddatei zuordenbar)")
        return None

    lines = [
        r"% Automatisch erzeugt von bench/make_appendix.py -- nicht von Hand aendern.",
        r"\begin{figure}[htbp]",
        r"\centering",
    ]
    for i, (kurz, datei, motiv) in enumerate(entries):
        lines += [
            r"\begin{subfigure}[t]{0.31\textwidth}",
            r"    \centering",
            rf"    \includegraphics[width=\linewidth]{{figures/{datei}}}",
            rf"    \caption{{{tex_escape(kurz)}: {tex_escape(motiv)}}}",
            r"\end{subfigure}",
        ]
        # Zeilenumbruch nach je drei Bildern, sonst horizontaler Abstand.
        if i != len(entries) - 1:
            lines.append(r"\\[0.6em]" if i % 3 == 2 else r"\hfill")

    lines += [
        r"\caption{Der eingefrorene Bildsatz der Messreihen. Prüfsummen, "
        r"Auflösung und Dateigröße in Tabelle~\ref{tab:bildsatz}.}",
        r"\label{fig:bildtafel}",
        r"\end{figure}",
        "",
    ]

    path = out_dir / "bildtafel.tex"
    path.write_text("\n".join(lines), encoding="utf-8")
    hinweis = f", {len(fehlend)} ohne Quelldatei" if fehlend else ""
    print(f"  bildtafel.tex: {len(entries)} Bilder nach {figures_dir.name}/{hinweis}")
    return path


def validate(paths: list[Path]) -> list[str]:
    """Erzeugte Tabellen strukturell pruefen.

    Kein Ersatz fuer einen LaTeX-Lauf, aber es faengt die Fehler ab, die ein
    Generator typischerweise macht: unbalancierte Umgebungen, eine Zeile mit
    der falschen Spaltenzahl, ein unmaskierter Unterstrich aus einem
    Dateinamen. Solche Fehler brechen den Build erst Minuten spaeter ab, oft
    mit einer Meldung, die auf eine ganz andere Zeile zeigt.
    """
    import re

    problems: list[str] = []
    for path in paths:
        if path is None or not path.exists():
            continue
        text = path.read_text(encoding="utf-8")
        lines = text.split("\n")

        for env in ("longtable", "table", "tabular", "tabularx"):
            opened = len(re.findall(r"\\begin\{" + env + r"\}", text))
            closed = len(re.findall(r"\\end\{" + env + r"\}", text))
            if opened != closed:
                problems.append(f"{path.name}: {env} {opened}x begin, {closed}x end")

        # Spaltenzahl aus der Praeambel ableiten.
        match = re.search(
            r"\\begin\{(?:longtable|tabular|tabularx)\}(?:\{[^}]*\})?"
            r"\{([^}]*(?:\{[^}]*\}[^}]*)*)\}", text)
        ncol = None
        if match:
            spec = re.sub(r"@\{[^}]*\}", "", match.group(1))
            spec = re.sub(r"p\{[^}]*\}", "P", spec)
            ncol = len(re.findall(r"[lcrPYX]", spec))

        for i, line in enumerate(lines, 1):
            s = line.strip()
            if not s.endswith(r"\\") or s.startswith("%") or "multicolumn" in s:
                continue
            amps = len(re.findall(r"(?<!\\)&", s))
            if ncol and amps != ncol - 1:
                problems.append(f"{path.name}:{i}: {amps + 1} Spalten statt {ncol}")

        # Sonderzeichen im Fliesstext -- in \label/\ref/\texttt und in
        # Dateipfaden (\input, \includegraphics) sind sie erlaubt.
        for i, line in enumerate(lines, 1):
            if line.strip().startswith("%"):
                continue
            stripped = re.sub(
                r"\\(?:label|ref|input|texttt|includegraphics|url)"
                r"(?:\[[^\]]*\])?\{[^}]*\}", "", line)
            for ch in ("_", "#"):
                if re.search(r"(?<!\\)" + re.escape(ch), stripped):
                    problems.append(f"{path.name}:{i}: unmaskiertes '{ch}'")
                    break

    return problems


# --------------------------------------------------------------------------

def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("files", nargs="+", type=Path)
    parser.add_argument("--out", type=Path, default=THESIS / "tables")
    parser.add_argument("--sample", type=int, default=3,
                        help="hoechstens so viele Antworten je Bild und Sprache "
                             "abdrucken (0 = alle)")
    parser.add_argument("--bilder", type=Path,
                        default=REPO / "images",
                        help="Verzeichnis mit den Originalbildern fuer die Bildtafel")
    args = parser.parse_args()

    records = load(args.files)
    if not records:
        print("FEHLER: keine Datensaetze gefunden.", file=sys.stderr)
        return 1

    args.out.mkdir(parents=True, exist_ok=True)
    print(f"Quelle: {len(records)} Datensaetze aus {len(args.files)} Datei(en)")
    print(f"Ziel:   {args.out}")
    print()

    sample = args.sample if args.sample > 0 else 10 ** 6
    written: list[Path] = []
    for arch in ARCH_ORDER:
        path = write_answer_table(records, arch, args.out, sample=sample)
        if path is None:
            # Platzhalter schreiben, damit \input im Anhang nicht ins Leere
            # laeuft, solange eine Messreihe noch aussteht. Der Hinweis ist
            # sichtbar: eine fehlende Reihe soll auffallen, nicht verschwinden.
            path = args.out / f"antworten_{arch}.tex"
            path.write_text("\n".join([
                r"% Automatisch erzeugt von bench/make_appendix.py.",
                r"% Noch keine gewerteten Laeufe fuer diese Architektur vorhanden.",
                r"\par\medskip\noindent\textit{Für "
                + ARCH_LABEL.get(arch, arch)
                + r" liegen noch keine gewerteten Läufe vor.}",
                r"\par\medskip",
                "",
            ]), encoding="utf-8")
            print(f"  antworten_{arch}.tex: Platzhalter (keine Laeufe)")
        written.append(path)

    crit = write_criteria_table(args.out)
    if crit is not None:
        written.append(crit)
    written.append(write_latency_table(records, args.out))
    written.append(write_series_table(records, args.files, args.out))
    written.append(write_image_table(records, args.out))
    if args.bilder.is_dir():
        tafel = write_bildtafel(records, args.out, args.bilder,
                                args.out.parent / "figures")
        if tafel is not None:
            written.append(tafel)
    else:
        print(f"  bildtafel.tex: uebersprungen ({args.bilder} nicht gefunden)")

    print()
    problems = validate(written)
    if problems:
        print("STRUKTURPRUEFUNG FEHLGESCHLAGEN:", file=sys.stderr)
        for entry in problems[:20]:
            print(f"  {entry}", file=sys.stderr)
        if len(problems) > 20:
            print(f"  ... {len(problems) - 20} weitere", file=sys.stderr)
        return 1

    print("Strukturpruefung bestanden (Umgebungen balanciert, Spaltenzahl "
          "konsistent, Sonderzeichen maskiert).")
    print("Einbinden im Anhang mit \\input{tables/<name>}.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
