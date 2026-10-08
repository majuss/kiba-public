#!/usr/bin/env python3
"""Energiemessung des Edge-Pfads mit externem USB-Leistungsmesser.

Laeuft auf dem Mac, der Benchmark laeuft ueber SSH auf dem Pi. Das Messgeraet
(RDTech TC66C) haengt zwischen Netzteil und Pi und wird ueber die serielle
Schnittstelle mitgeschnitten.

Warum extern: Der PMIC des CM5 erfasst den HAT nicht. Waehrend einer
Hailo-Inferenz meldet er 1,8 W, im Leerlauf 2,3 W -- die NPU-Last ist darin
nicht enthalten. Der PMIC wird trotzdem parallel geloggt, um den CM5-Anteil
vom Rest zu trennen.

Aufruf:
    python3 messe_energie.py --ssh cm5 -- \
        python3 run_edge_benchmark.py --hef models/Qwen3-VL-2B-Instruct.hef \
            --repeats 1 --warmup 0 --langs de --max-tokens 512

Das Skript misst zuerst den Leerlauf, startet dann den Benchmark und schneidet
Spannung, Strom, Leistung und den kumulativen Wattstundenzaehler des Geraets
mit. Die Energie je Anfrage bildet es aus der Zaehlerdifferenz; abgelesen
werden muss nichts.

Ergebnis:
    results/energie_<stamp>.json    Kennzahlen
    results/energie_<stamp>.jsonl   Zeitreihe, eine Zeile je Abtastung
"""
from __future__ import annotations

import argparse
import json
import re
import shlex
import statistics
import subprocess
import sys
import threading
import time
from datetime import datetime, timezone
from pathlib import Path

HIER = Path(__file__).resolve().parent
TOOLKIT = HIER / "tools" / "tc66c-toolkit"
PORT = "/dev/cu.usbmodemTC661"
PMIC_RE = re.compile(r"(\S+)_([AV])\s+\w+\(\d+\)=([\d.]+)[AV]")


# ---------------------------------------------------------------- Messgeraet

class Messgeraet(threading.Thread):
    """Schneidet den TC66C mit, bis gestoppt wird."""

    def __init__(self, port: str, intervall: str, ziel: Path) -> None:
        super().__init__(daemon=True)
        self.port, self.intervall, self.ziel = port, intervall, ziel
        self.proben: list[dict] = []
        self.fehler: str | None = None
        self.phase = "leerlauf"
        self.abrisse = 0
        self._proc: subprocess.Popen | None = None
        self._stop = threading.Event()

    def run(self) -> None:
        """Pollt durchgehend. Das Werkzeug bricht gelegentlich mit einem
        Entschluesselungsfehler ab; dann wird neu verbunden, statt den Rest
        des Laufs ungemessen zu lassen."""
        befehl = [str(TOOLKIT), "poll", "-p", self.port, "-i", self.intervall, "--json"]
        with self.ziel.open("w", encoding="utf-8") as fh:
            while not self._stop.is_set():
                try:
                    self._proc = subprocess.Popen(
                        befehl, stdout=subprocess.PIPE,
                        stderr=subprocess.DEVNULL, text=True)
                except OSError as exc:
                    self.fehler = f"{type(exc).__name__}: {exc}"
                    return
                for zeile in self._proc.stdout:
                    if self._stop.is_set():
                        break
                    zeile = zeile.strip()
                    if not zeile.startswith("{"):
                        continue      # Verbindungsmeldungen des Werkzeugs
                    try:
                        d = json.loads(zeile)
                    except json.JSONDecodeError:
                        continue
                    d["t"] = time.time()
                    d["phase"] = self.phase
                    self.proben.append(d)
                    fh.write(json.dumps(d, ensure_ascii=False) + "\n")
                    fh.flush()
                self._beende_prozess()
                if self._stop.is_set():
                    break
                self.abrisse += 1
                # Die Schnittstelle braucht nach einem Abriss einen Moment.
                self._stop.wait(3.0)

    def _beende_prozess(self) -> None:
        if self._proc and self._proc.poll() is None:
            self._proc.terminate()
            try:
                self._proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                self._proc.kill()

    def markiere(self, phase: str) -> int:
        """Phasenwechsel im Mitschnitt. Gibt den Index der ersten Probe der
        neuen Phase zurueck."""
        self.phase = phase
        return len(self.proben)

    def stoppe(self) -> None:
        self._stop.set()
        self._beende_prozess()
        self.join(timeout=10)

    def kennzahlen(self, praefix: str, phase: str | None = None) -> dict:
        proben = ([x for x in self.proben if x.get("phase") == phase]
                  if phase else self.proben)
        if not proben:
            return {}
        p = [x["power"] for x in proben]
        v = [x["voltage"] for x in proben]
        d = {
            f"{praefix}_w_median": round(statistics.median(p), 3),
            f"{praefix}_w_min": round(min(p), 3),
            f"{praefix}_w_max": round(max(p), 3),
            f"{praefix}_v_median": round(statistics.median(v), 3),
            f"{praefix}_stichproben": len(p),
        }
        # Der Geraetezaehler ist die eigentliche Energiequelle: er integriert
        # in Hardware und haengt nicht am Abtastintervall.
        mwh = [x.get("group1_mwh") for x in proben if x.get("group1_mwh") is not None]
        if len(mwh) >= 2:
            d[f"{praefix}_zaehler_wh"] = round((mwh[-1] - mwh[0]) / 1000.0, 5)
            d[f"{praefix}_zaehler_von_mwh"] = mwh[0]
            d[f"{praefix}_zaehler_bis_mwh"] = mwh[-1]
        return d


# --------------------------------------------------------------------- PMIC

def pmic_watt(ssh: str) -> float | None:
    """Leistung des CM5 laut eigenem PMIC. Der HAT ist darin nicht enthalten."""
    try:
        out = subprocess.run(["ssh", ssh, "vcgencmd pmic_read_adc"],
                             capture_output=True, text=True, timeout=15).stdout
    except (OSError, subprocess.SubprocessError):
        return None
    a, v = {}, {}
    for m in PMIC_RE.finditer(out):
        (a if m.group(2) == "A" else v)[m.group(1)] = float(m.group(3))
    return sum(a[k] * v[k] for k in a if k in v) if a else None


class PmicLogger(threading.Thread):
    def __init__(self, ssh: str, intervall: float = 5.0) -> None:
        super().__init__(daemon=True)
        self.ssh, self.intervall = ssh, intervall
        self.werte: list[float] = []
        self._stop = threading.Event()

    def run(self) -> None:
        while not self._stop.is_set():
            w = pmic_watt(self.ssh)
            if w is not None:
                self.werte.append(w)
            self._stop.wait(self.intervall)

    def stoppe(self) -> None:
        self._stop.set()
        self.join(timeout=20)


# ----------------------------------------------------------------- Benchmark

def zaehle_laeufe(ssh: str, out_dir: str, vorher: set[str]) -> tuple[int, str | None]:
    """Gewertete Laeufe in der neu entstandenen JSONL-Datei auf dem Pi."""
    # Glob und Tilde muss die entfernte Shell sehen, daher nicht quoten.
    liste = subprocess.run(["ssh", ssh, f"ls {out_dir}/*.jsonl 2>/dev/null"],
                           capture_output=True, text=True).stdout.split()
    neu = [p for p in liste if p not in vorher]
    if not neu:
        return 0, None
    datei = neu[-1]
    roh = subprocess.run(["ssh", ssh, f"cat {shlex.quote(datei)}"],
                         capture_output=True, text=True).stdout
    n = 0
    for zeile in roh.splitlines():
        if not zeile.strip():
            continue
        try:
            r = json.loads(zeile)
        except json.JSONDecodeError:
            continue
        if r.get("status") == "ok" and not r.get("warmup"):
            n += 1
    return n, datei


def main() -> int:
    p = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--ssh", default="cm5", help="SSH-Ziel des Edge-Geraets")
    p.add_argument("--port", default=PORT, help="serielle Schnittstelle des Messgeraets")
    p.add_argument("--intervall", default="500ms", help="Abtastintervall des Messgeraets")
    p.add_argument("--leerlauf", type=int, default=60,
                   help="Sekunden Leerlaufmessung vorab (0 = ueberspringen)")
    p.add_argument("--cwd", default="~/kiba-bench", help="Arbeitsverzeichnis auf dem Pi")
    p.add_argument("--results", default="~/kiba-bench/results",
                   help="Ergebnisordner auf dem Pi (fuer die Laufzaehlung)")
    p.add_argument("--out", type=Path, default=HIER / "results",
                   help="Ablage der Messdateien auf diesem Rechner")
    p.add_argument("befehl", nargs=argparse.REMAINDER,
                   help="nach -- : Benchmarkbefehl, wird auf dem Pi ausgefuehrt")
    args = p.parse_args()

    if not TOOLKIT.exists():
        print(f"FEHLER: {TOOLKIT} fehlt.\n"
              f"  git clone https://github.com/skgsergio/tc66c-toolkit && "
              f"cd tc66c-toolkit && go build -o tc66c-toolkit ./cmd/toolkit",
              file=sys.stderr)
        return 1

    befehl = [a for a in args.befehl if a != "--"]
    if not befehl:
        print("FEHLER: kein Benchmarkbefehl (nach -- anhaengen)", file=sys.stderr)
        return 1

    # Messgeraet vorab pruefen: ein spaeterer Ausfall kostet den ganzen Lauf.
    # Einzelne Lesefehler sind normal (Entschluesselung schlaegt gelegentlich
    # fehl), deshalb mehrere Versuche.
    zeile = None
    for versuch in range(6):
        probe = subprocess.run([str(TOOLKIT), "get", "-p", args.port, "--json"],
                               capture_output=True, text=True, timeout=30)
        zeile = next((z for z in probe.stdout.splitlines() if z.startswith("{")), None)
        if zeile is not None:
            break
        time.sleep(3)
    if zeile is None:
        print(f"FEHLER: Messgeraet auf {args.port} antwortet nach 6 Versuchen "
              f"nicht.\n{probe.stdout}{probe.stderr}", file=sys.stderr)
        return 1
    gerät = json.loads(zeile)
    print(f"Messgeraet: {gerät['product']} v{gerät['version']} "
          f"(Serie {gerät['serial_number']}) auf {args.port}")
    print(f"  aktuell {gerät['voltage']:.3f} V / {gerät['current']:.3f} A "
          f"/ {gerät['power']:.3f} W")

    args.out.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    daten: dict = {
        "zweck": "Energiebedarf des Edge-Pfads je Anfrage",
        "messgeraet": f"{gerät['product']} v{gerät['version']}",
        "messgeraet_serie": gerät["serial_number"],
        "abtastintervall": args.intervall,
        "ssh_ziel": args.ssh,
        "befehl": befehl,
    }

    # Ein durchgehender Mitschnitt ueber Leerlauf und Lauf. Ein zweiter
    # Verbindungsaufbau mitten in der Messung ist die haeufigste Fehlerquelle
    # des Werkzeugs, deshalb nur einer.
    reihe_pfad = args.out / f"energie_{stamp}.jsonl"
    mess = Messgeraet(args.port, args.intervall, reihe_pfad)
    mess.start()
    pmic = PmicLogger(args.ssh)
    pmic.start()
    # Auf die erste Probe warten statt fest zu schlafen: nach dem Freigeben
    # der Schnittstelle braucht das Geraet gelegentlich einen Neuversuch.
    frist = time.monotonic() + 45
    while not mess.proben and time.monotonic() < frist:
        time.sleep(0.5)
    if not mess.proben:
        mess.stoppe()
        pmic.stoppe()
        print(f"FEHLER: Messgeraet liefert auf {args.port} auch nach 45s keine "
              f"Daten", file=sys.stderr)
        return 1
    print(f"Mitschnitt laeuft ({len(mess.proben)} Proben)")

    # -------- Leerlauf: ohne ihn ist der Lastanteil nicht abtrennbar
    if args.leerlauf:
        print(f"\nLeerlauf wird {args.leerlauf}s gemessen. Bitte nichts auf dem "
              f"Geraet starten ...")
        time.sleep(args.leerlauf)
        daten.update(mess.kennzahlen("leerlauf_extern", phase="leerlauf"))
        idle_pmic = list(pmic.werte)
        if idle_pmic:
            daten["leerlauf_cm5_w_median"] = round(statistics.median(idle_pmic), 3)
        if "leerlauf_extern_w_median" in daten:
            print(f"  extern {daten['leerlauf_extern_w_median']:.2f} W"
                  + (f", davon CM5 {daten['leerlauf_cm5_w_median']:.2f} W"
                     if "leerlauf_cm5_w_median" in daten else ""))
        else:
            print("  WARNUNG: keine Leerlaufproben erfasst")
    else:
        idle_pmic = []

    # -------- Lauf
    vorher = set(subprocess.run(
        ["ssh", args.ssh, f"ls {args.results}/*.jsonl 2>/dev/null"],
        capture_output=True, text=True).stdout.split())

    mess.markiere("last")
    pmic_ab = len(pmic.werte)

    # Tilde muss die entfernte Shell aufloesen, shlex.quote wuerde sie
    # zu einem Literalpfad machen.
    cwd_fern = args.cwd if args.cwd.startswith("~") else shlex.quote(args.cwd)
    fern = f"cd {cwd_fern} && {' '.join(shlex.quote(a) for a in befehl)}"

    t0, start = time.monotonic(), datetime.now(timezone.utc).astimezone()
    print(f"\nBenchmark startet: {start:%H:%M:%S}\n" + "-" * 62)
    rc = subprocess.call(["ssh", args.ssh, fern])
    dauer = time.monotonic() - t0
    print("-" * 62)

    time.sleep(3)                      # Nachlauf, damit der Zaehler austaktet
    pmic.stoppe()
    mess.stoppe()

    n, quelle = zaehle_laeufe(args.ssh, args.results, vorher)
    daten.update({
        "start": start.isoformat(timespec="seconds"),
        "dauer_s": round(dauer, 1),
        "exitcode": rc,
        "gewertete_laeufe": n,
        "rohdaten_auf_geraet": quelle,
        "zeitreihe": reihe_pfad.name,
    })
    daten.update(mess.kennzahlen("last_extern", phase="last"))
    if mess.abrisse:
        # Ein Abriss kostet einige Sekunden Mitschnitt. Der Geraetezaehler
        # zaehlt weiter, die Zeitreihe hat dann eine Luecke.
        daten["mitschnitt_abrisse"] = mess.abrisse
    last_pmic = pmic.werte[pmic_ab:]
    if last_pmic:
        daten["last_cm5_w_median"] = round(statistics.median(last_pmic), 3)
        daten["last_cm5_stichproben"] = len(last_pmic)

    # -------- Auswertung
    wh = daten.get("last_extern_zaehler_wh")
    if wh is not None and "last_extern_w_median" in daten:
        # Gegenprobe: Zaehlerdifferenz gegen Median mal Dauer. Weichen beide
        # stark ab, hat der Mitschnitt Luecken.
        daten["kontrolle_median_mal_dauer_wh"] = round(
            daten["last_extern_w_median"] * dauer / 3600, 5)
    if wh and n:
        daten["energie_je_anfrage_wh"] = round(wh / n, 5)
        daten["energie_je_anfrage_j"] = round(wh * 3600 / n, 2)
    if wh is not None and not n:
        print("WARNUNG: keine gewerteten Laeufe gefunden, Energie je Anfrage "
              "bleibt offen", file=sys.stderr)

    leer = daten.get("leerlauf_extern_w_median")
    if leer is not None and "last_extern_w_median" in daten:
        daten["mehrleistung_unter_last_w"] = round(
            daten["last_extern_w_median"] - leer, 3)
    if "last_cm5_w_median" in daten and "last_extern_w_median" in daten:
        # Rest = HAT plus Wandlerverluste plus Peripherie. Nicht als reine
        # NPU-Leistung ausweisen.
        daten["rest_hat_und_verluste_w"] = round(
            daten["last_extern_w_median"] - daten["last_cm5_w_median"], 3)

    pfad = args.out / f"energie_{stamp}.json"
    pfad.write_text(json.dumps(daten, indent=2, ensure_ascii=False) + "\n",
                    encoding="utf-8")

    print(f"\n{'=' * 62}")
    print(f"  Dauer            {dauer / 60:.1f} min, {n} gewertete Laeufe")
    if "last_extern_w_median" in daten:
        print(f"  Leistung extern  {daten['last_extern_w_median']:.2f} W "
              f"({daten['last_extern_w_min']:.2f}-{daten['last_extern_w_max']:.2f})")
    if leer is not None:
        print(f"  Leerlauf         {leer:.2f} W  "
              f"-> Mehrleistung {daten.get('mehrleistung_unter_last_w', 0):.2f} W")
    if "last_cm5_w_median" in daten:
        print(f"  davon CM5        {daten['last_cm5_w_median']:.2f} W")
        print(f"  HAT + Verluste   {daten.get('rest_hat_und_verluste_w', 0):.2f} W")
    if wh:
        print(f"  Energie gesamt   {wh:.3f} Wh (Geraetezaehler)")
        if "kontrolle_median_mal_dauer_wh" in daten:
            print(f"  Kontrollrechnung {daten['kontrolle_median_mal_dauer_wh']:.3f} Wh")
    if "energie_je_anfrage_wh" in daten:
        print(f"\n  ENERGIE JE ANFRAGE  {daten['energie_je_anfrage_wh']:.4f} Wh "
              f"({daten['energie_je_anfrage_j']:.0f} J)")
    print("=" * 62)
    print(f"\n  {pfad}\n  {reihe_pfad}\n")
    return rc


if __name__ == "__main__":
    raise SystemExit(main())
