#!/usr/bin/env python3
"""
Prueft, dass alle Quellen denselben Studienprompt verwenden.

Die drei Architekturvarianten sind nur vergleichbar, solange sie wortgleich
dieselbe Anweisung erhalten. Der Prompt liegt aus historischen Gruenden an
mehreren Stellen; dieses Skript vergleicht ihre SHA-256-Summen und bricht bei
Abweichung ab, damit eine stille Divergenz nicht erst in Kapitel 6 auffaellt.

Aufruf (auf dem jeweiligen Messrechner, vor dem Lauf):
    python3 check_prompts.py                       nur die lokal vorhandenen
    python3 check_prompts.py --server ../server/server.py
"""

from __future__ import annotations

import argparse
import hashlib
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from kiba_common import ANALYSIS_PROMPT, CONTROL_PROMPT_EN  # noqa: E402


def extract(path: Path, name: str) -> str | None:
    """Den mit ``name`` bezeichneten Triple-Quoted-String aus einer Datei holen."""
    if not path.exists():
        return None
    src = path.read_text(encoding="utf-8")
    match = re.search(rf'{name}\s*=\s*"""(.*?)"""', src, re.S)
    return match.group(1) if match else None


def sha(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()


def main() -> int:
    here = Path(__file__).resolve().parent
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--server", type=Path, default=here.parent / "server" / "server.py",
                       help="server.py des Cloudpfads")
    parser.add_argument("--edge", type=Path, default=here / "run_edge_benchmark.py",
                       help="Edge-Benchmark mit eigener Promptkopie")
    args = parser.parse_args()

    # (Beschriftung, Datei, Variablenname, Referenztext aus kiba_common)
    checks = [
        ("kiba_common.ANALYSIS_PROMPT", None, None, ANALYSIS_PROMPT),
        ("kiba_common.CONTROL_PROMPT_EN", None, None, CONTROL_PROMPT_EN),
        ("server.py::ANALYSIS_PROMPT", args.server, "ANALYSIS_PROMPT", ANALYSIS_PROMPT),
        ("run_edge_benchmark.py::ANALYSIS_PROMPT", args.edge, "ANALYSIS_PROMPT",
         ANALYSIS_PROMPT),
        ("run_edge_benchmark.py::CONTROL_PROMPT_EN", args.edge, "CONTROL_PROMPT_EN",
         CONTROL_PROMPT_EN),
    ]

    missing: list[str] = []
    mismatched: list[str] = []

    for label, path, varname, reference in checks:
        if path is None:
            print(f"  {sha(reference)[:16]}  {label}")
            continue
        text = extract(path, varname)
        if text is None:
            # Fehlende Datei ist kein Fehler: auf dem Pi liegt kein server.py,
            # auf dem Server kein Edge-Benchmark. Nur melden.
            missing.append(f"{label} ({path})")
            continue
        digest = sha(text)
        flag = "" if digest == sha(reference) else "   << WEICHT AB"
        if flag:
            mismatched.append(label)
        print(f"  {digest[:16]}  {label}{flag}")

    if missing:
        print("\nNicht vorhanden (auf diesem Rechner erwartbar):")
        for entry in missing:
            print(f"  {entry}")

    if mismatched:
        print("\nFEHLER: Prompt weicht ab in:", file=sys.stderr)
        for label in mismatched:
            print(f"  {label}", file=sys.stderr)
        print("Der Vergleich der Architekturen waere damit ungueltig.", file=sys.stderr)
        return 1

    print("\nAlle vorhandenen Quellen stimmen ueberein.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
