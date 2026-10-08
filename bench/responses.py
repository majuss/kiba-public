#!/usr/bin/env python3
"""
Antworttexte aus den Benchmark-Rohdaten lesbar machen.

Die JSONL-Dateien enthalten jede Rohantwort vollstaendig -- aber eine Zeile je
Lauf mit 33 Feldern liest sich nicht. Dieses Skript holt die Texte heraus, in
der Form, in der man sie beurteilen kann.

    python3 responses.py results/hybrid_*.jsonl              alle Antworten
    python3 responses.py results/*.jsonl --unique            je Gruppe nur die
                                                             verschiedenen
    python3 responses.py results/*.jsonl --lang de --first   nur Deutsch, je
                                                             Gruppe die erste
    python3 responses.py results/*.jsonl --md antworten.md   Markdown-Export
    python3 responses.py results/*.jsonl --grep Pfannkuchen  Volltextsuche

Warmup-Laeufe bleiben aussen vor, sofern nicht --warmup gesetzt ist.
"""

from __future__ import annotations

import argparse
import json
import sys
from collections import defaultdict
from pathlib import Path


def load(paths: list[Path]) -> list[dict]:
    records = []
    for path in paths:
        with path.open(encoding="utf-8") as fh:
            for line in fh:
                line = line.strip()
                if line:
                    records.append(json.loads(line))
    return records


def wrap(text: str, width: int = 96, indent: str = "    ") -> str:
    """Zeilenumbruch an Wortgrenzen, damit lange Antworten lesbar bleiben."""
    words = text.split()
    lines, current = [], indent
    for word in words:
        if len(current) + len(word) + 1 > width and current != indent:
            lines.append(current)
            current = indent + word
        else:
            current += ("" if current == indent else " ") + word
    if current != indent:
        lines.append(current)
    return "\n".join(lines)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("files", nargs="+", type=Path)
    parser.add_argument("--lang", help="nur diese Promptsprache (de/en)")
    parser.add_argument("--arch", help="nur diese Architektur (cloud/edge/hybrid)")
    parser.add_argument("--image", help="nur Bilder, deren Name dies enthaelt")
    parser.add_argument("--grep", help="nur Antworten, die diesen Text enthalten")
    parser.add_argument("--unique", action="store_true",
                        help="je Gruppe nur verschiedene Antworten, mit Haeufigkeit")
    parser.add_argument("--first", action="store_true",
                        help="je Gruppe nur die erste Antwort")
    parser.add_argument("--raw", action="store_true",
                        help="response_text_raw statt response_text (mit Stop-Token)")
    parser.add_argument("--warmup", action="store_true", help="Warmup-Laeufe mitnehmen")
    parser.add_argument("--full", action="store_true",
                        help="ganze Antwort statt der ersten 400 Zeichen")
    parser.add_argument("--md", type=Path, help="zusaetzlich als Markdown schreiben")
    args = parser.parse_args()

    records = load(args.files)
    recs = [r for r in records if args.warmup or not r.get("warmup")]
    recs = [r for r in recs if r.get("status") == "ok"]

    if args.lang:
        recs = [r for r in recs if r.get("prompt_lang") == args.lang]
    if args.arch:
        recs = [r for r in recs if r.get("architecture") == args.arch]
    if args.image:
        recs = [r for r in recs if args.image in r.get("image", "")]

    field = "response_text_raw" if args.raw else "response_text"
    if args.grep:
        recs = [r for r in recs if args.grep.lower() in (r.get(field) or "").lower()]

    if not recs:
        print("Keine passenden Laeufe.", file=sys.stderr)
        return 1

    groups: dict[tuple, list[dict]] = defaultdict(list)
    for r in recs:
        groups[(r.get("architecture", "?"), r.get("image", "?"),
                r.get("prompt_lang", "?"))].append(r)

    out_lines: list[str] = []

    def emit(line: str = "") -> None:
        print(line)
        out_lines.append(line)

    for (arch, image, lang), runs in sorted(groups.items()):
        model = runs[0].get("model", "?")
        emit()
        emit("=" * 100)
        emit(f"{arch}  |  {model}  |  {image}  |  {lang}  |  {len(runs)} Lauf/Laeufe")
        emit("=" * 100)

        if args.first:
            shown = [(runs[0], 1)]
        elif args.unique:
            # Nach Antworttext gruppieren: zeigt auf einen Blick, ob das Modell
            # bei fester Seed reproduzierbar antwortet.
            by_text: dict[str, list[dict]] = defaultdict(list)
            for r in runs:
                by_text[r.get(field) or ""].append(r)
            shown = [(v[0], len(v)) for v in
                     sorted(by_text.values(), key=len, reverse=True)]
        else:
            shown = [(r, 1) for r in runs]

        for r, count in shown:
            text = r.get(field) or ""
            if not args.full and len(text) > 400:
                text = text[:400] + " […]"

            rep = r.get("repeat")
            label = "warmup" if r.get("warmup") else f"rep {rep}"
            if args.unique and count > 1:
                label = f"{count}x identisch"
            elif args.unique:
                label = f"1x (rep {rep})"

            meta = [f"{r.get('generated_tokens')} tok"]
            if r.get("inference_total_s") is not None:
                meta.append(f"{r['inference_total_s']:.2f}s")
            if r.get("time_to_first_audio_s") is not None:
                meta.append(f"Audio {r['time_to_first_audio_s']:.2f}s")
            if r.get("cost_usd") is not None:
                meta.append(f"${r['cost_usd']:.4f}")
            if r.get("hit_token_limit"):
                meta.append("TOKEN-LIMIT")

            emit()
            emit(f"  [{label}]  {'  ·  '.join(meta)}")
            emit(wrap(text) if text else "    (leer)")

    emit()
    emit(f"{len(recs)} Antworten aus {len(groups)} Gruppen.")

    if args.md:
        # Markdown fuer den Anhang: dieselbe Gliederung, aber zitierfaehig.
        md: list[str] = ["# Rohantworten der Benchmark-Laeufe", ""]
        for (arch, image, lang), runs in sorted(groups.items()):
            md.append(f"## {arch} · {image} · {lang}")
            md.append("")
            md.append(f"Modell: `{runs[0].get('model')}` · {len(runs)} Lauf/Laeufe")
            md.append("")
            seen: set[str] = set()
            for r in runs:
                text = (r.get(field) or "").strip()
                if args.unique and text in seen:
                    continue
                seen.add(text)
                md.append(f"**rep {r.get('repeat')}** — {r.get('generated_tokens')} tok, "
                          f"{r.get('inference_total_s', 0):.2f} s"
                          + (" — **Token-Limit**" if r.get("hit_token_limit") else ""))
                md.append("")
                md.append("> " + (text.replace("\n", "\n> ") if text else "(leer)"))
                md.append("")
        args.md.write_text("\n".join(md), encoding="utf-8")
        print(f"\nMarkdown: {args.md}", file=sys.stderr)

    return 0


if __name__ == "__main__":
    sys.exit(main())
