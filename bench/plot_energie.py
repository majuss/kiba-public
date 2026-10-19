#!/usr/bin/env python3
"""Erzeugt die Abbildung zum Leistungsverlauf der Energiemessung.

Liest den Mitschnitt des USB-Leistungsmessers und schreibt zwei Dateien:

    $KIBA_THESIS/figures/energie_verlauf.dat   ausgeduennte Zeitreihe
    $KIBA_THESIS/tables/energie_verlauf.tex    pgfplots-Abbildung

Ohne KIBA_THESIS landen beide Dateien unter out/ im Repository.

Die Zeitreihe wird auf einen Punkt je Sekunde gemittelt. Bei 3193 Rohpunkten
im 500-ms-Takt braucht pgfplots sonst unangemessen lange, und der Unterschied
ist im Druck nicht sichtbar. Minimum und Maximum je Sekunde bleiben als
Spannweitenband erhalten, es geht also keine Spitze verloren.
"""
from __future__ import annotations

import json
import os
import statistics as st
from pathlib import Path

HIER = Path(__file__).resolve().parent
QUELLE = HIER / "results" / "energie_20260915_103203.jsonl"
BENCH = HIER / "results" / "edge_qwen3vl_20260915_energie.jsonl"
THESIS = Path(os.environ.get("KIBA_THESIS", HIER.parent / "out"))
FIGURES = THESIS / "figures"
TABLES = THESIS / "tables"


def lade() -> list[dict]:
    return [json.loads(z) for z in QUELLE.read_text(encoding="utf-8").splitlines()
            if z.strip()]


def buendeln(proben: list[dict], t0: float, fenster: float = 1.0) -> list[tuple]:
    """Auf ein Fenster je Sekunde mitteln, Spannweite behalten."""
    aus, puffer, grenze = [], [], fenster
    for r in proben:
        rel = r["t"] - t0
        if rel > grenze:
            if puffer:
                aus.append((round(grenze - fenster / 2, 2),
                            round(st.median(puffer), 3),
                            round(min(puffer), 3), round(max(puffer), 3)))
                puffer = []
            # Luecken ueberspringen, ohne leere Fenster zu erzeugen
            while rel > grenze:
                grenze += fenster
        puffer.append(r["power"])
    if puffer:
        aus.append((round(grenze - fenster / 2, 2), round(st.median(puffer), 3),
                    round(min(puffer), 3), round(max(puffer), 3)))
    return aus


def de(x: float, n: int = 2) -> str:
    """Dezimalkomma wie im uebrigen Text (siunitx locale=DE)."""
    return f"{x:.{n}f}".replace(".", ",")


def main() -> int:
    proben = lade()
    t0 = proben[0]["t"]
    last = [r for r in proben if r["phase"] == "last"]
    leer = [r for r in proben if r["phase"] == "leerlauf"]

    leer_med = st.median([r["power"] for r in leer])
    last_med = st.median([r["power"] for r in last])
    t_start = last[0]["t"] - t0          # Beginn des Benchmarks
    t_ende = last[-1]["t"] - t0

    reihe = buendeln(proben, t0)
    FIGURES.mkdir(parents=True, exist_ok=True)
    TABLES.mkdir(parents=True, exist_ok=True)

    dat = FIGURES / "energie_verlauf.dat"
    with dat.open("w", encoding="utf-8") as fh:
        fh.write("t p pmin pmax\n")
        for t, p, lo, hi in reihe:
            fh.write(f"{t/60:.4f} {p} {lo} {hi}\n")

    # Bildgrenzen: alle 15 Laeufe dauern praktisch gleich lang, die Grenzen
    # ergeben sich aus den protokollierten Laufzeiten.
    laeufe = [json.loads(z) for z in BENCH.read_text(encoding="utf-8").splitlines()
              if z.strip()]
    dauern = [r["inference_total_s"] for r in laeufe]

    tex = TABLES / "energie_verlauf.tex"
    tex.write_text(rf"""% erzeugt von bench/plot_energie.py, nicht von Hand aendern
\begin{{figure}}[htbp]
\centering
\begin{{tikzpicture}}
\begin{{axis}}[
    width=0.95\textwidth, height=6.2cm,
    xlabel={{Zeit seit Messbeginn (min)}},
    ylabel={{Leistung (W)}},
    xmin=0, xmax={t_ende/60:.2f},
    ymin=3, ymax=7.2,
    grid=major, grid style={{gray!25}},
    tick align=outside,
    legend style={{at={{(0.5,-0.24)}}, anchor=north, legend columns=3,
                  draw=none, font=\footnotesize, column sep=1.2em}},
    label style={{font=\small}}, tick label style={{font=\footnotesize}},
]
% Spannweite je Sekunde
\addplot[draw=none, name path=oben, forget plot] table[x=t, y=pmax] {{figures/energie_verlauf.dat}};
\addplot[draw=none, name path=unten, forget plot] table[x=t, y=pmin] {{figures/energie_verlauf.dat}};
\addplot[blue!12, area legend] fill between[of=oben and unten];
\addlegendentry{{Spannweite je Sekunde}}

% Median je Sekunde
\addplot[blue!70!black, line width=0.5pt] table[x=t, y=p] {{figures/energie_verlauf.dat}};
\addlegendentry{{Leistung}}

% Referenzlinien
\addplot[red!70!black, dashed, line width=0.7pt, forget plot]
    coordinates {{(0,{leer_med:.3f}) ({t_ende/60:.2f},{leer_med:.3f})}};
\addlegendimage{{red!70!black, dashed, line width=0.7pt}}
\addlegendentry{{Leerlauf {de(leer_med)}\,W}}

% Beschriftung unterhalb der Kurve, dort liegen keine Messpunkte
\node[anchor=north, font=\footnotesize, text=blue!70!black]
    at (axis cs:{t_ende/60*0.55:.2f},{last_med-0.45:.2f}) {{Median unter Last {de(last_med)}\,W}};

% Beginn des Benchmarks
\draw[gray, dotted, line width=0.7pt]
    (axis cs:{t_start/60:.3f},3) -- (axis cs:{t_start/60:.3f},7.2);
\node[anchor=north west, font=\footnotesize, text=gray!60!black, fill=white, inner sep=1pt]
    at (axis cs:{t_start/60+0.15:.3f},7.1) {{Start des Benchmarks}};
\end{{axis}}
\end{{tikzpicture}}
\caption[Leistungsaufnahme des Edge-Pfads]{{Leistungsaufnahme des Edge-Aufbaus
    während der Messreihe vom 15.09.2026. Aufgetragen ist der Median je
    Sekunde, das Band zeigt Minimum und Maximum der zwei Messpunkte je
    Sekunde. Nach {leer[-1]['t']-t0:.0f}\,s Leerlauf startet der Benchmark über
    15 Bilder. Gemessen extern zwischen Netzteil und Trägerrechner.}}
\label{{fig:energie_verlauf}}
\end{{figure}}
""", encoding="utf-8")

    print(f"{dat}  ({len(reihe)} Punkte aus {len(proben)} Rohproben)")
    print(f"{tex}")
    print(f"  Leerlauf {leer_med:.2f} W, Last {last_med:.2f} W, "
          f"Laufdauer je Bild {st.median(dauern):.1f} s")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
