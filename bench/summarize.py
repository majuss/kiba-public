#!/usr/bin/env python3
"""
Auswertung der Benchmark-Rohdaten aller drei Architekturvarianten.

Aggregiert die JSONL-Laeufe zu Median und Spannweite je Bild und Promptsprache.
Warmup-Laeufe und Fehlerlaeufe gehen nicht in die Statistik ein, werden aber
gezaehlt und ausgewiesen.

    python3 summarize.py results/edge_qwen2vl_20260901_120000.jsonl
    python3 summarize.py results/*.jsonl --csv auswertung.csv

Liegen Laeufe mehrerer Architekturen vor, wird zusaetzlich eine Gegenueber-
stellung je Architektur und Sprache gedruckt -- die Tabelle, die Kapitel 6
braucht:

    python3 summarize.py results/*.jsonl --compare
"""

from __future__ import annotations

import argparse
import csv
import json
import statistics
import sys
from collections import defaultdict
from pathlib import Path

METRICS = [
    ("inference_total_s", "Gesamt s"),
    ("time_to_first_token_s", "TTFT s"),
    ("decode_tokens_per_s", "tok/s"),
    ("generated_tokens", "Tokens"),
    # Nur belegt, wenn mit --tts gemessen wurde und ein Satzende auftrat.
    ("time_to_first_sentence_text_s", "Satz 1 Text s"),
    ("first_sentence_tts_s", "Synthese s"),
    ("time_to_first_audio_s", "bis Audio s"),
]

# Kennzahlen der Architektur-Gegenueberstellung. Kosten stehen nur im
# Cloudpfad zur Verfuegung; wo das Feld fehlt, bleibt die Spalte leer statt
# einen Ersatzwert zu zeigen.
COMPARE_METRICS = [
    ("time_to_first_token_s", "TTFT s"),
    ("time_to_first_audio_s", "bis Audio s"),
    ("inference_total_s", "Gesamt s"),
    ("decode_tokens_per_s", "tok/s"),
    ("generated_tokens", "Tokens"),
    ("cost_usd", "USD/Lauf"),
]


def load(paths: list[Path]) -> list[dict]:
    records = []
    for path in paths:
        with path.open(encoding="utf-8") as fh:
            for line in fh:
                line = line.strip()
                if line:
                    records.append(json.loads(line))
    return records


def describe(values: list[float]) -> dict:
    """Median und Spannweite. Bei n < 2 wird keine Streuung ausgewiesen."""
    if not values:
        return {}
    return {
        "n": len(values),
        "median": statistics.median(values),
        "min": min(values),
        "max": max(values),
        # Stichprobenstandardabweichung ist erst ab zwei Werten definiert.
        "stdev": statistics.stdev(values) if len(values) > 1 else None,
    }


def arch_key(r: dict) -> str:
    """Architektur, bei mehreren Edge-Artefakten um die Modellgeneration ergaenzt.

    Qwen2-VL und Qwen3-VL laufen beide als "edge" auf demselben Hailo-10H.
    Ohne diese Unterscheidung mittelte die Auswertung zwei Messreihen zusammen,
    die inhaltlich nichts miteinander zu tun haben.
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


def compare_architectures(ok: list[dict], force: bool = False) -> None:
    """Gegenueberstellung je Architektur und Sprache.

    Der Median laeuft ueber alle Bilder einer Architektur -- das ist die
    Zusammenfassung fuer Kapitel 6, die Detailtabelle oben bleibt massgeblich,
    wenn sich die Bilder stark unterscheiden.

    Ohne ``force`` nur gedruckt, wenn Laeufe mehrerer Architekturen vorliegen;
    bei einer einzigen waere die Tabelle eine Wiederholung.
    """
    # Nach Architektur *und* Modell gruppieren: auf dem Edge-Pfad wurden zwei
    # Artefakte gemessen (Qwen2-VL und Qwen3-VL), die sonst zusammenfielen.
    groups: dict[tuple[str, str], list[dict]] = defaultdict(list)
    for r in ok:
        groups[(arch_key(r), r.get("prompt_lang", "?"))].append(r)

    if not force and len({arch for arch, _ in groups}) < 2:
        return

    print("\n\nGegenueberstellung der Architekturen (Median ueber alle Bilder)")
    header = (f"{'Architektur':<12} {'Modell':<26} {'Spr':<4} {'n':>3}  "
              + "  ".join(f"{label:>13}" for _, label in COMPARE_METRICS))
    print(header)
    print("-" * len(header))

    for (arch, lang), runs in sorted(groups.items()):
        model = runs[0].get("model", "?")
        cells = []
        for key, _ in COMPARE_METRICS:
            vals = [r[key] for r in runs if r.get(key) is not None]
            if not vals:
                cells.append(f"{'-':>13}")
                continue
            med = statistics.median(vals)
            # Kosten brauchen mehr Nachkommastellen als Sekunden.
            fmt = f"{med:>13.4f}" if key == "cost_usd" else f"{med:>13.2f}"
            cells.append(fmt)
        print(f"{arch:<12} {model[:26]:<26} {lang:<4} {len(runs):>3}  "
              + "  ".join(cells))

    print("\nHinweis: Der Median ueber alle Bilder verdeckt Unterschiede zwischen")
    print("den Inhaltstypen. Fuer inhaltliche Aussagen die Tabelle je Bild oben")
    print("heranziehen.")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("files", nargs="+", type=Path)
    parser.add_argument("--csv", type=Path, help="Aggregat zusaetzlich als CSV schreiben")
    parser.add_argument("--compare", action="store_true",
                        help="Gegenueberstellung der Architekturen erzwingen")
    args = parser.parse_args()

    records = load(args.files)
    scored = [r for r in records if not r.get("warmup")]
    ok = [r for r in scored if r.get("status") == "ok"]
    failed = [r for r in scored if r.get("status") != "ok"]
    warmups = [r for r in records if r.get("warmup")]

    print(f"Datensaetze gesamt : {len(records)}")
    print(f"  davon Warmup     : {len(warmups)} (nicht gewertet)")
    print(f"  gewertet gueltig : {len(ok)}")
    print(f"  gewertet Fehler  : {len(failed)}")
    if not ok:
        print("\nKeine gueltigen Laeufe - keine Kennzahlen berechenbar.")
        return 1

    groups: dict[tuple[str, str, str], list[dict]] = defaultdict(list)
    for r in ok:
        groups[(arch_key(r), r["image"], r.get("prompt_lang", "?"))].append(r)

    rows = []
    print()
    header = f"{'Arch':<8} {'Bild':<24} {'Spr':<4} {'n':>3}  " + "  ".join(
        f"{label:>22}" for _, label in METRICS
    )
    print(header)
    print("-" * len(header))

    for (arch, image, lang), runs in sorted(groups.items()):
        cells = []
        row = {"architecture": arch, "image": image, "prompt_lang": lang,
               "model": runs[0].get("model"), "n": len(runs)}
        for key, _ in METRICS:
            vals = [r[key] for r in runs if r.get(key) is not None]
            stats = describe(vals)
            if not stats:
                cells.append(f"{'-':>22}")
                continue
            med = stats["median"]
            cells.append(f"{med:>10.2f} [{stats['min']:.2f}-{stats['max']:.2f}]"[:22].rjust(22))
            row[f"{key}_median"] = round(med, 4)
            row[f"{key}_min"] = round(stats["min"], 4)
            row[f"{key}_max"] = round(stats["max"], 4)
            row[f"{key}_stdev"] = round(stats["stdev"], 4) if stats["stdev"] is not None else None
        rows.append(row)
        print(f"{arch[:8]:<8} {image[:24]:<24} {lang:<4} {len(runs):>3}  " + "  ".join(cells))

    # Token-Limit-Treffer melden: dort ist die Antwort abgeschnitten und die
    # Gesamtzeit nach oben durch max_generated_tokens begrenzt.
    truncated = [r for r in ok if r.get("hit_token_limit")]
    if truncated:
        print(f"\nHinweis: {len(truncated)} Lauf/Laeufe ohne Stop-Token beendet "
              f"(Token-Limit erreicht, Antwort abgeschnitten).")

    # Laeufe mit aktiver TTS-Stufe, in denen nie ein Satzende auftrat: dort
    # haette der Stift bis zum Tokenlimit geschwiegen. Das ist ein Ergebnis,
    # kein fehlender Messwert - deshalb wird es ausgewiesen statt weggelassen.
    tts_runs = [r for r in ok if r.get("tts_enabled")]
    silent = [r for r in tts_runs if r.get("time_to_first_audio_s") is None]
    if silent:
        print(f"\nHinweis: {len(silent)} von {len(tts_runs)} Laeufen mit TTS-Stufe "
              f"erreichten kein Satzende - keine Sprachausgabe moeglich.")
        for r in silent:
            print(f"  {r['image']} [{r.get('prompt_lang')}] rep {r.get('repeat')}")

    if failed:
        print("\nFehlerlaeufe:")
        for r in failed:
            print(f"  {r['image']} [{r.get('prompt_lang')}] "
                  f"{r.get('error_type')}: {str(r.get('error_message'))[:100]}")

    if args.csv:
        fieldnames = sorted({k for row in rows for k in row})
        # Identifizierende Spalten nach vorne.
        for key in ("n", "prompt_lang", "image", "model", "architecture"):
            if key in fieldnames:
                fieldnames.remove(key)
                fieldnames.insert(0, key)
        with args.csv.open("w", newline="", encoding="utf-8") as fh:
            writer = csv.DictWriter(fh, fieldnames=fieldnames)
            writer.writeheader()
            writer.writerows(rows)
        print(f"\nCSV: {args.csv}")

    # Ohne --compare nur, wenn tatsaechlich mehrere Architekturen vorliegen.
    compare_architectures(ok, force=args.compare)

    return 0


if __name__ == "__main__":
    sys.exit(main())
