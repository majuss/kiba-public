#!/usr/bin/env python3
"""
Wartezeit am Gerät: kontrollierte Messreihe mit dem Stift, Cloud gegen On-Premise.

Der Benchmark misst bis zum ersten Audiosegment auf dem Rechner. Wie lange ein
Kind am Stift wartet, war bisher nur für die Cloud aus der Erprobung bekannt
und für den On-Premise-Pfad geschätzt. Diese Messreihe misst beide Pfade unter
gleichen Bedingungen am Gerät selbst.

Aufbau:
  - Der Stift steht fest vor dem Bildschirm dieses Rechners.
  - Das Skript zeigt die 15 Bilder des Bildsatzes nacheinander im Browser an
    (kleiner HTTP-Server auf 127.0.0.1, Seite im Vollbild).
  - Es schaltet das Modell-Backend des Servers um (POST /api/backend) und löst
    den Stift über seine Weboberfläche aus (POST /api/capture). Ausgelöst wird
    damit derselbe Ablauf wie beim Loslassen des Tasters.
  - Die Zeit vom Auslösen bis zum ersten Audiosample der Antwort misst die
    Firmware (first_audio_ms, Füllphrase ausgenommen) und meldet sie dem
    Server. Das Skript liest sie mit allen Serverzeiten aus /api/log.

Cloud und On-Premise wechseln sich je Bild ab, die Reihenfolge wechselt mit
jeder Wiederholung. So treffen Tageszeit und Akkustand beide Pfade gleich.

    python3 stift_messreihe.py --pen 192.168.1.169 --server http://192.168.1.216:5001 \\
        --bilder ../images --wdh 2
    python3 stift_messreihe.py --probe        # nur ein Bild zeigen und einmal auslösen

Ergebnis: results/stift_messreihe_<Datum>.jsonl, eine Zeile je Lauf.
"""

from __future__ import annotations

import argparse
import http.server
import json
import statistics as st
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import webbrowser
from datetime import datetime
from pathlib import Path

HERE = Path(__file__).resolve().parent

PAGE = b"""<!DOCTYPE html><html><head><meta charset="utf-8"><title>KIBA</title>
<style>html,body{margin:0;height:100%;background:#000;overflow:hidden}
img{width:100vw;height:100vh;object-fit:contain;display:block}</style></head>
<body><img id="i" alt="">
<script>
let cur="";
async function tick(){
  try{const r=await fetch("/state",{cache:"no-store"});const s=await r.text();
      if(s!==cur){cur=s;document.getElementById("i").src=s?("/img/"+encodeURIComponent(s)+"?t="+Date.now()):"";}}
  catch(e){}
  setTimeout(tick,250);
}
tick();
</script></body></html>"""


class Anzeige:
    """Zeigt das aktuelle Bild im Browser. Keine Schrift auf der Seite, sonst
    läse der Stift sie mit vor."""

    def __init__(self, bilder: Path, port: int):
        self.bilder = bilder
        self.aktuell = ""
        anzeige = self

        class Handler(http.server.BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def do_GET(self):
                if self.path == "/":
                    self._send(200, "text/html", PAGE)
                elif self.path == "/state":
                    self._send(200, "text/plain", anzeige.aktuell.encode())
                elif self.path.startswith("/img/"):
                    name = urllib.parse.unquote(self.path[5:].split("?")[0])
                    pfad = (anzeige.bilder / name).resolve()
                    if pfad.parent != anzeige.bilder.resolve() or not pfad.is_file():
                        self._send(404, "text/plain", b"")
                    else:
                        self._send(200, "image/jpeg", pfad.read_bytes())
                else:
                    self._send(404, "text/plain", b"")

            def _send(self, code, typ, body):
                self.send_response(code)
                self.send_header("Content-Type", typ)
                self.send_header("Cache-Control", "no-store")
                self.end_headers()
                self.wfile.write(body)

        self.httpd = http.server.ThreadingHTTPServer(("127.0.0.1", port), Handler)
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()
        self.url = f"http://127.0.0.1:{port}/"

    def zeige(self, name: str):
        self.aktuell = name


def http_json(url: str, data: dict | None = None, timeout: float = 10):
    body = json.dumps(data).encode() if data is not None else None
    req = urllib.request.Request(url, data=body, method="POST" if data is not None else "GET",
                                 headers={"Content-Type": "application/json"} if body else {})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        text = r.read().decode()
    return json.loads(text) if text.strip().startswith(("{", "[")) else text


def ausloesen(pen: str, frist: float = 90) -> None:
    ende = time.monotonic() + frist
    while True:
        try:
            req = urllib.request.Request(f"http://{pen}/api/capture", data=b"", method="POST")
            with urllib.request.urlopen(req, timeout=5) as r:
                if r.status == 200:
                    return
        except urllib.error.HTTPError as e:
            if e.code != 409:  # 409 = Stift noch beschäftigt
                raise
        except (urllib.error.URLError, TimeoutError):
            pass
        if time.monotonic() > ende:
            raise TimeoutError("Stift nimmt keine Aufnahme an")
        time.sleep(1)


def warte_bis_frei(pen: str, frist: float = 120) -> None:
    ende = time.monotonic() + frist
    while time.monotonic() < ende:
        try:
            if not http_json(f"http://{pen}/api/status", timeout=5).get("busy"):
                return
        except Exception:
            pass
        time.sleep(0.5)
    raise TimeoutError("Stift bleibt beschäftigt")


def warte_auf_eintrag(server: str, bekannt: set, frist: float = 150) -> dict | None:
    """Neuer Eintrag im Serverlog, fertig und mit der Messung des Stifts."""
    ende = time.monotonic() + frist
    neu = None
    while time.monotonic() < ende:
        log = http_json(f"{server}/api/log", timeout=10)
        kandidaten = [e for e in log if e["id"] not in bekannt]
        if kandidaten:
            neu = kandidaten[-1]
            fertig = neu.get("status") in ("done", "error")
            gemeldet = (neu.get("timings") or {}).get("first_audio_ms") is not None
            if neu.get("status") == "error" or (fertig and gemeldet):
                return neu
        time.sleep(0.5)
    return neu


def helligkeit(server: str, eintrag: dict | None) -> float | None:
    """Mittlere Helligkeit (0-255) des Rohbilds. Ein Bild unter 35 heißt: Der
    Stift ist umgefallen oder verdeckt, der Lauf misst dann kein echtes Motiv."""
    if not eintrag or not eintrag.get("raw_file"):
        return None
    try:
        from PIL import Image, ImageStat
        import io
        with urllib.request.urlopen(f"{server}/images/{eintrag['raw_file']}", timeout=10) as r:
            im = Image.open(io.BytesIO(r.read())).convert("L")
        return round(ImageStat.Stat(im).mean[0], 1)
    except Exception:
        return None


def quantil(werte, p):
    w = sorted(werte)
    k = (len(w) - 1) * p
    f = int(k)
    c = min(f + 1, len(w) - 1)
    return w[f] + (w[c] - w[f]) * (k - f)


def zusammenfassung(pfad: Path) -> None:
    zeilen = [json.loads(z) for z in pfad.read_text(encoding="utf-8").splitlines() if z.strip()]
    print(f"\n{pfad.name}: {len(zeilen)} Läufe, davon "
          f"{sum(1 for z in zeilen if z.get('verworfen'))} verworfen (Bild dunkel)")
    for backend in ("cloud", "onprem"):
        ok = [z for z in zeilen if z["backend"] == backend and z.get("first_audio_ms")
              and not z.get("verworfen")]
        if not ok:
            continue
        g = [z["first_audio_ms"] / 1000 for z in ok]
        s = [z["tts_first_ms"] / 1000 for z in ok if z.get("tts_first_ms")]
        rest = [z["first_audio_ms"] / 1000 - z["tts_first_ms"] / 1000
                for z in ok if z.get("tts_first_ms")]
        ueber = sum(x > 5 for x in g)
        print(f"  {backend:7} n={len(g):3}  Gerät Median {st.median(g):.2f} s, "
              f"P90 {quantil(g, 0.9):.2f} s, Max {max(g):.2f} s, über 5 s: {ueber} "
              f"({100 * ueber / len(g):.0f} %) | Server bis 1. Segment Median {st.median(s):.2f} s, "
              f"P90 {quantil(s, 0.9):.2f} s | Zuschlag Median {st.median(rest):.2f} s, "
              f"P90 {quantil(rest, 0.9):.2f} s, Spanne {min(rest):.2f}-{max(rest):.2f} s")

    # Paarweise: dasselbe Bild in derselben Wiederholung, einmal je Pfad.
    gueltig = [z for z in zeilen if z.get("first_audio_ms") and not z.get("verworfen")]
    paare = {}
    for z in gueltig:
        paare.setdefault((z["bild"], z["wdh"]), {})[z["backend"]] = z
    diff = [p["cloud"]["first_audio_ms"] / 1000 - p["onprem"]["first_audio_ms"] / 1000
            for p in paare.values() if "cloud" in p and "onprem" in p]
    if diff:
        print(f"  paarweise ({len(diff)}): Cloud minus On-Premise Median {st.median(diff):.2f} s, "
              f"On-Premise schneller in {sum(d > 0 for d in diff)} von {len(diff)}")
    # Ohne Warten auf die Füllphrase: Serverzeit On-Premise plus Zuschlag der Cloud,
    # deren Antwort erst nach dem Ende der Füllphrase bereitsteht.
    c = [z for z in gueltig if z["backend"] == "cloud" and z.get("tts_first_ms")]
    o = [z for z in gueltig if z["backend"] == "onprem" and z.get("tts_first_ms")]
    if c and o:
        zc = st.median(z["first_audio_ms"] / 1000 - z["tts_first_ms"] / 1000 for z in c)
        print(f"  On-Premise ohne Füllphrase (abgeschätzt): Median "
              f"{st.median(z['tts_first_ms'] / 1000 + zc for z in o):.2f} s")


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--pen", default="192.168.1.169")
    ap.add_argument("--server", default="http://192.168.1.216:5001")
    ap.add_argument("--bilder", type=Path, default=HERE.parent / "images")
    ap.add_argument("--wdh", type=int, default=2, help="Wiederholungen je Bild und Backend")
    ap.add_argument("--port", type=int, default=8771)
    ap.add_argument("--settle", type=float, default=2.5,
                    help="Sekunden zwischen Bildwechsel und Auslösen (Belichtung)")
    ap.add_argument("--probe", action="store_true", help="ein Bild zeigen, einmal auslösen")
    ap.add_argument("--zeigen", type=float, metavar="SEK",
                    help="nur ein Bild zum Ausrichten zeigen, so viele Sekunden lang")
    ap.add_argument("--auswerten", type=Path, help="nur eine vorhandene Messreihe zusammenfassen")
    ap.add_argument("--kein-browser", action="store_true")
    args = ap.parse_args()

    if args.auswerten:
        zusammenfassung(args.auswerten)
        return 0

    bilder = sorted(p.name for p in args.bilder.glob("*.jpg"))
    if len(bilder) != 15:
        print(f"Erwartet 15 Bilder in {args.bilder}, gefunden {len(bilder)}")
        return 1

    anzeige = Anzeige(args.bilder, args.port)
    if not args.kein_browser:
        webbrowser.open(anzeige.url)
    print(f"Anzeige: {anzeige.url}  (Browserfenster in den Vollbildmodus schalten)")

    if args.zeigen:
        anzeige.zeige(bilder[12])
        time.sleep(args.zeigen)
        return 0

    backend_vorher = http_json(f"{args.server}/api/backend")["backend"]
    print(f"Server-Backend vorher: {backend_vorher}")

    if args.probe:
        anzeige.zeige(bilder[12])
        time.sleep(args.settle + 3)
        bekannt = {e["id"] for e in http_json(f"{args.server}/api/log")}
        warte_bis_frei(args.pen)
        ausloesen(args.pen)
        e = warte_auf_eintrag(args.server, bekannt)
        print(json.dumps({k: e.get(k) for k in ("id", "backend", "proc_file", "result", "timings")},
                         ensure_ascii=False, indent=1) if e else "kein Eintrag")
        return 0

    plan = []
    for wdh in range(1, args.wdh + 1):
        for i, bild in enumerate(bilder):
            folge = ["cloud", "onprem"] if (i + wdh) % 2 == 0 else ["onprem", "cloud"]
            for backend in folge:
                plan.append((wdh, i + 1, bild, backend))

    stempel = datetime.now().strftime("%Y%m%d_%H%M%S")
    aus = HERE / "results" / f"stift_messreihe_{stempel}.jsonl"
    status = http_json(f"http://{args.pen}/api/status")
    env = {
        "beginn": datetime.now().astimezone().isoformat(timespec="seconds"),
        "pen_build": status.get("build"), "pen_ip": status.get("ip"),
        "server": args.server, "backend_info": http_json(f"{args.server}/api/backend"),
        "bilder": bilder, "wdh": args.wdh, "settle_s": args.settle,
        "ausloesung": "POST /api/capture (wie Loslassen des Tasters)",
    }
    (HERE / "results" / f"stift_messreihe_{stempel}_env.json").write_text(
        json.dumps(env, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"{len(plan)} Läufe -> {aus.name}")

    try:
        n = 0
        offen = list(plan)
        while offen:
            wdh, nr, bild, backend = offen[0]
            n += 1
            warte_bis_frei(args.pen)
            http_json(f"{args.server}/api/backend", {"backend": backend})
            anzeige.zeige(bild)
            time.sleep(args.settle)
            bekannt = {e["id"] for e in http_json(f"{args.server}/api/log")}
            t0 = time.time()
            ausloesen(args.pen)
            e = warte_auf_eintrag(args.server, bekannt)
            t = (e or {}).get("timings") or {}
            zeile = {
                "lauf": n, "wdh": wdh, "bild": f"img{nr:02d}", "bilddatei": bild,
                "backend": backend, "ausgeloest": datetime.fromtimestamp(t0).isoformat(timespec="seconds"),
                "entry_id": (e or {}).get("id"), "model": (e or {}).get("model"),
                "raw_file": (e or {}).get("raw_file"),
                "status": (e or {}).get("status", "kein Eintrag"),
                "first_audio_ms": t.get("first_audio_ms"), "capture_ms": t.get("capture_ms"),
                "upload_ms": t.get("upload_ms"), "preprocess_ms": t.get("preprocess_ms"),
                "ttft_ms": t.get("ttft_ms"), "ai_ms": t.get("ai_ms"),
                "tts_first_ms": t.get("tts_first_ms"), "tts_ms": t.get("tts_ms"),
                "total_server_ms": t.get("total_server_ms"),
                "audio_bytes": (e or {}).get("audio_bytes"),
                "playback": (e or {}).get("playback"), "antwort": (e or {}).get("result"),
            }
            zeile["helligkeit"] = helligkeit(args.server, e)
            zeile["verworfen"] = zeile["helligkeit"] is not None and zeile["helligkeit"] < 35
            with aus.open("a", encoding="utf-8") as f:
                f.write(json.dumps(zeile, ensure_ascii=False) + "\n")
            fa = zeile["first_audio_ms"]
            fertig = len(plan) - len(offen) + (0 if zeile["verworfen"] else 1)
            print(f"[{fertig:3}/{len(plan)}] {zeile['bild']} {backend:6} "
                  f"Gerät {fa / 1000 if fa else float('nan'):.2f} s  "
                  f"Server 1. Segment {(zeile['tts_first_ms'] or 0) / 1000:.2f} s  "
                  f"Helligkeit {zeile['helligkeit']}  {zeile['status']}"
                  + ("  VERWORFEN, Bild dunkel - Stift ausrichten" if zeile["verworfen"] else ""),
                  flush=True)
            if zeile["verworfen"]:
                time.sleep(20)  # Zeit zum Aufstellen, dann denselben Lauf wiederholen
            else:
                offen.pop(0)
    finally:
        anzeige.zeige("")
        try:
            http_json(f"{args.server}/api/backend", {"backend": backend_vorher})
            print(f"Server-Backend zurück auf {backend_vorher}")
        except Exception as ex:
            print(f"WARNUNG: Backend nicht zurückgesetzt: {ex}")

    zusammenfassung(aus)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
