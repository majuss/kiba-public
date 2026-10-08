#!/usr/bin/env python3
"""Akkulaufzeit des Stifts in Nutzungsszenarien (Modellrechnung).

Eingang sind ausschließlich Messwerte:
  * Stromaufnahme je Betriebszustand   results/stift_strom_202609.json
  * Zeit bis zur Sprachausgabe         Cloud-Messreihe vom 10.09.2026
  * Wiedergabedauer jeder Antwort      results/audiodauer_*.json (audio_dauer.py)

Die Szenarien selbst (Sitzungen, Anfragen, Pausen) sind Annahmen und stehen
unten als Konstanten. Das Firmwareverhalten ist aus der Firmware des Stifts
übernommen: Deep Sleep nach IDLE_TIMEOUT_MS = 180 s ohne Aufnahme, gezählt ab
der letzten Aufnahme.

Ausgabe: LaTeX-Tabelle nach $KIBA_THESIS/tables/akku_szenarien.tex (ohne
KIBA_THESIS nach out/tables im Repository) und eine
Zusammenfassung auf stdout.
"""

from __future__ import annotations

import json
import os
import statistics
from pathlib import Path

HERE = Path(__file__).resolve().parent
RESULTS = HERE / "results"
THESIS = Path(os.environ.get("KIBA_THESIS", HERE.parent / "out"))
TABLE = THESIS / "tables" / "akku_szenarien.tex"

# --- Annahmen -------------------------------------------------------------
T_PAUSE_S = 30.0            # Pause zwischen Ende einer Antwort und nächster Aufnahme
T_IDLE_S = 180.0            # Firmware: IDLE_TIMEOUT_MS, ab letzter Aufnahme
I_SLEEP_MOSFET_A = 0.003    # Herstellerangabe Deep Sleep, Sense mit Erweiterungsboard
DAY_S = 86400.0

# (Bezeichnung, Sitzungen je Tag, Anfragen je Sitzung)
SCENARIOS = [
    ("Lagerung (nur Deep Sleep)", 0, 0),
    ("Geringe Nutzung", 2, 5),
    ("Typische Nutzung", 4, 10),
    ("Intensive Nutzung", 6, 20),
]


def load():
    strom = json.loads((RESULTS / "stift_strom_202609.json").read_text(encoding="utf-8"))
    z = strom["zustaende"]
    cur = {k: z[k]["strom_a"] for k in ("deep_sleep", "wach_leerlauf", "anfrage")}
    cap_ah = strom["akku"]["nennkapazitaet_mah"] / 1000
    return strom["spannung_v"], cur, cap_ah


def request_seconds(path: Path, lang: str = "de") -> dict:
    d = json.loads(path.read_text(encoding="utf-8"))
    runs = [r for r in d["runs"] if r["prompt_lang"] == lang]
    t = [r["time_to_first_audio_s"] + r["answer_audio_s"] for r in runs]
    return {"n": len(t), "median": statistics.median(t),
            "audio_median": statistics.median(r["answer_audio_s"] for r in runs),
            "ttfa_median": statistics.median(r["time_to_first_audio_s"] for r in runs)}


def mean_current(sessions, per_session, t_req, i_sleep, i_awake, i_act):
    n = sessions * per_session
    if n == 0:
        return i_sleep
    t_session = (per_session - 1) * (t_req + T_PAUSE_S) + max(T_IDLE_S, t_req)
    t_awake = sessions * t_session
    t_active = n * t_req
    charge = t_active * i_act + (t_awake - t_active) * i_awake + (DAY_S - t_awake) * i_sleep
    return charge / DAY_S


def fmt(x, nd=1):
    return f"{x:.{nd}f}".replace(".", "{,}")


def main() -> None:
    u, cur, cap = load()
    cloud = request_seconds(RESULTS / "audiodauer_cloud_sonnet_20260910_161145.json")
    hybrid = request_seconds(RESULTS / "audiodauer_hybrid_qwen3vl_20260910_161146.json")
    t_req = cloud["median"]

    rows = []
    for name, s, k in SCENARIOS:
        out = [name, str(s * k)]
        for i_sleep in (cur["deep_sleep"], I_SLEEP_MOSFET_A):
            i = mean_current(s, k, t_req, i_sleep, cur["wach_leerlauf"], cur["anfrage"])
            days = cap / i / 24
            out += [fmt(i * 1000), fmt(days), "--" if s == 0 else f"{round(s * k * days)}"]
        rows.append(out)

    burst = cap / (cur["anfrage"] * t_req / 3600)

    lines = [
        r"\begin{table}[!htbp]",
        r"\centering",
        r"\footnotesize",
        r"\rowcolors{3}{tabzeile}{white}",  # zwei Kopfzeilen, Schattierung ab Zeile 3
        r"\caption{Modellrechnung der Akkulaufzeit des Stifts (18650, 3500\,mAh Nennkapazität)}",
        r"\label{tab:akku_szenarien}",
        r"\begin{tabularx}{\textwidth}{@{}Yrrrrrrr@{}}",
        r"\toprule",
        r" & & \multicolumn{3}{c}{\textbf{heutiger Aufbau}} & \multicolumn{3}{c}{\textbf{mit Lastschaltern}} \\",
        r"\cmidrule(lr){3-5}\cmidrule(l){6-8}",
        r"\textbf{Szenario} & \textbf{Anfr./Tag} & \textbf{mA} & \textbf{Tage} & \textbf{Anfr./Ladung}"
        r" & \textbf{mA} & \textbf{Tage} & \textbf{Anfr./Ladung} \\",
        r"\midrule",
    ]
    lines += [" & ".join(r) + r" \\" for r in rows]
    lines += [
        r"\bottomrule",
        r"\end{tabularx}",
        r"\vspace{0.4em}",
        "{\\footnotesize mA: mittlerer Strom über 24\\,h. Anfrage "
        f"{fmt(t_req)}\\,s bei {fmt(cur['anfrage'] * 1000, 0)}\\,mA (Median Cloudpfad, deutsch: "
        "Zeit bis zur Sprachausgabe plus Wiedergabedauer), "
        f"{fmt(T_PAUSE_S, 0)}\\,s Pause zwischen Anfragen und {fmt(T_IDLE_S, 0)}\\,s Nachlauf nach der letzten "
        f"Aufnahme bei {fmt(cur['wach_leerlauf'] * 1000, 0)}\\,mA, übrige Zeit Deep Sleep mit "
        f"{fmt(cur['deep_sleep'] * 1000, 0)}\\,mA (gemessen) bzw. {fmt(I_SLEEP_MOSFET_A * 1000, 0)}\\,mA "
        "(Herstellerangabe, Annahme).}",
        r"\end{table}",
    ]
    TABLE.parent.mkdir(parents=True, exist_ok=True)
    TABLE.write_text("\n".join(lines) + "\n", encoding="utf-8")

    print(json.dumps({
        "t_req_cloud_s": cloud, "t_req_hybrid_s": hybrid,
        "E_req_cloud_J": u * cur["anfrage"] * cloud["median"],
        "E_req_hybrid_J": u * cur["anfrage"] * hybrid["median"],
        "E_single_session_cloud_J": u * (cur["anfrage"] * t_req + cur["wach_leerlauf"] * (T_IDLE_S - t_req)),
        "burst_requests_per_charge": burst,
        "always_awake_h": cap / cur["wach_leerlauf"],
        "sleep_only_h": cap / cur["deep_sleep"],
        "rows": rows,
    }, indent=1, ensure_ascii=False))


if __name__ == "__main__":
    main()
