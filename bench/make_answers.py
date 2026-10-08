#!/usr/bin/env python3
"""
Lesbare Antwortdatei aus einer vorhandenen JSONL nachbilden.

Seit 2026-09-06 legt jeder Benchmarklauf neben der JSONL automatisch eine
``*_antworten.txt`` an. Fuer Laeufe von davor holt dieses Skript das nach --
aus derselben JSONL, ohne etwas neu zu messen.

    python3 make_answers.py results/cloud_sonnet_20260906_144531.jsonl
    python3 make_answers.py results/*.jsonl
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from kiba_common import JsonlWriter  # noqa: E402


def main() -> int:
    if len(sys.argv) < 2:
        print(__doc__, file=sys.stderr)
        return 1

    for arg in sys.argv[1:]:
        src = Path(arg)
        if not src.exists():
            print(f"uebersprungen (fehlt): {src}", file=sys.stderr)
            continue
        if src.name.endswith("_env.json"):
            continue

        target = src.with_name(src.stem + "_antworten.txt")
        if target.exists():
            print(f"uebersprungen (vorhanden): {target.name}")
            continue

        # JsonlWriter auf eine Wegwerf-JSONL zeigen lassen, damit die
        # Originaldatei nicht angefasst wird -- geschrieben werden soll nur
        # die Textansicht. source_name sorgt dafuer, dass im Kopf trotzdem
        # der echte Dateiname steht.
        scratch = src.with_name(src.stem + ".__rebuild__.jsonl")
        writer = JsonlWriter(scratch)
        writer.text_path = target
        writer.source_name = src.name

        count = 0
        with src.open(encoding="utf-8") as fh:
            for line in fh:
                line = line.strip()
                if not line:
                    continue
                record = json.loads(line)
                writer._write_text(record)
                count += 1

        scratch.unlink(missing_ok=True)
        print(f"{target.name}: {count} Laeufe")

    return 0


if __name__ == "__main__":
    sys.exit(main())
