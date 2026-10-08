#!/usr/bin/env python3
"""Zeit bis zur Sprachausgabe am Gerät aus den Protokollen der Erprobung.

Die Firmware misst vom Tastendruck bis zum ersten I2S-Schreibvorgang der
Serverantwort (Füllphrase ausgenommen) und meldet den Wert an den Server
(first_audio_ms). Der Server protokolliert dazu die Zeit vom Modellaufruf bis
zum ersten Audiosegment (tts_first), also dieselbe Grenze wie t_audio im
Benchmark. Die Differenz ist der Zuschlag für Aufnahme, Upload,
Vorverarbeitung, Übertragung zum Stift und Pufferung. Addiert zu t_audio des
On-Premise-Pfads ergibt er die Abschätzung der Wartezeit in der Arbeit.

    python3 stift_latenz.py results/stift_protokoll_202608_202609.jsonl
"""
import json
import statistics as st
import sys


def quantil(werte, p):
    w = sorted(werte)
    k = (len(w) - 1) * p
    f = int(k)
    c = min(f + 1, len(w) - 1)
    return w[f] + (w[c] - w[f]) * (k - f)


def main() -> int:
    eintraege = [json.loads(z) for z in open(sys.argv[1], encoding="utf-8") if z.strip()]
    gesamt = [e["first_audio_ms"] / 1000 for e in eintraege]
    server = [e["server_ms"]["tts_first"] / 1000 for e in eintraege]
    rest = [g - s for g, s in zip(gesamt, server)]
    print(f"n = {len(gesamt)} Anfragen")
    print(f"Tastendruck bis Antwort im Stift: Median {st.median(gesamt):.2f} s, "
          f"P90 {quantil(gesamt, 0.9):.2f} s, über 5 s: "
          f"{sum(g > 5 for g in gesamt)} ({100 * sum(g > 5 for g in gesamt) / len(gesamt):.0f} %)")
    print(f"davon Server bis zum ersten Audiosegment: Median {st.median(server):.2f} s, "
          f"P90 {quantil(server, 0.9):.2f} s")
    print(f"Zuschlag für Gerät, WLAN und Vorverarbeitung: Median {st.median(rest):.2f} s, "
          f"P10 {quantil(rest, 0.1):.2f} s, P90 {quantil(rest, 0.9):.2f} s")
    return 0


if __name__ == "__main__":
    sys.exit(main())
