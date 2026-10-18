# KIBA – Benchmark und Rohdaten

Dieses Repository gehört zur Masterarbeit *Entwicklung und Evaluation eines
KI-basierten Vorlese- und Erklärstifts mit Kameramodul* (Wilhelm Büchner
Hochschule, Embedded Systems M.Eng., 2026). Es enthält alles, was nötig ist, um
die Ergebnisse der Arbeit nachzuprüfen: den Benchmark für die drei
Architekturen, die Rohdaten jedes Laufs, die inhaltliche Bewertung der
Antworten und die Skripte, die daraus die Tabellen und
Abbildungen der Arbeit erzeugen.

Verglichen werden drei Orte für die Bildanalyse eines kamerabasierten
Vorlesestifts für Kinder:

| Variante | Modell | Hardware |
|---|---|---|
| Cloud | Claude Sonnet 4.6 über die Anthropic-API | Server im lokalen Netz als Client |
| Edge | Qwen2-VL-2B-Instruct und Qwen3-VL-2B-Instruct (HEF) | Raspberry Pi Compute Module 5 mit Hailo-10H |
| On-Premise | Qwen3-VL-8B-Instruct (4-Bit GGUF, llama.cpp mit Vulkan) | Rechner mit Radeon RX 9070 XT |

Alle Varianten bekommen denselben Bildsatz, denselben Prompt und dieselbe
Sprachsynthese (Piper, Stimme `de_DE-thorsten-medium`). Je Variante gibt es 300
gewertete Läufe: 15 Bilder, zwei Promptsprachen, zehn Wiederholungen.

Firmware, Server und Gehäusedaten des Stifts sind nicht Teil dieses
Repositorys. Die 15 Bilder des Bildsatzes ebenfalls nicht, weil sie Seiten aus
Büchern und Katalogen zeigen. Die Bildtafel im Anhang der Arbeit bildet sie ab,
und jede Zeile der Rohdaten enthält die SHA-256 der verwendeten Bilddatei.

## Aufbau

| Pfad | Inhalt | In der Arbeit |
|---|---|---|
| `bench/run_*_benchmark.py` | Messprogramm je Architektur | Kapitel 5 und 6 |
| `bench/bench*.sh`, `bench/lib_bench.sh` | Treiber: kopieren Bilder und Code auf den Messrechner, starten den Lauf, holen die Rohdaten | Kapitel 5 |
| `bench/kiba_common.py` | Prompt, Satzzerlegung, Sprachsynthese und Datenformat, für alle Varianten gleich | Kapitel 5 |
| `bench/pronunciation.py` | Aussprachekorrekturen für Piper, Stand der Messung | Kapitel 5 |
| `bench/check_prompts.py` | prüft vor jedem Lauf, dass alle Quellen wortgleich denselben Prompt nutzen | Kapitel 4 |
| `bench/results/*_20260910_*`, `*_20260914_*` | die vier Messreihen der Arbeit, je Lauf eine JSON-Zeile, dazu `_env.json` mit Softwareständen und Prüfsummen und `_antworten.txt` zum Lesen | Kapitel 6, Anhang |
| `bench/results/bewertung_qualitaet.json` | Gesamturteil des Autors je Antwort, Abwertungsvorschläge von Claude Code mit `quelle: claude-code` und dem ursprünglichen Urteil in `bewertung_autor` | Abschnitt Inhaltliche Bewertung |
| `bench/results/pruefung_kriterien.json` | Einzelkriterien je bewerteter Antwort: formale Verwertbarkeit, Antwortsprache, Befunde und Hinweise mit Beleg, semantisch korrekt ja/nein. Vorbereitet von Claude Code, vom Autor zu bestätigen | Abschnitt Inhaltliche Bewertung, Anhang |
| `bench/results/stift_protokoll_202608_202609.jsonl` | Zeitmarken des Stifts aus der Erprobung: Zeit vom Tastendruck bis zur Sprachausgabe und Serveranteile je Anfrage | Abschnitt Wartezeit am Gerät |
| `bench/results/stift_messreihe_20261018_093155*` | Kontrollierte Messreihe der Wartezeit am Gerät: 60 Läufe, Cloud und On-Premise abwechselnd, je Lauf alle Zeiten von Stift und Server. Die beiden Dateien `_abgebrochen` sind Anläufe, in denen der Stift umgefallen war | Abschnitt Wartezeit am Gerät |
| `bench/results/energie_20260915_*`, `edge_qwen3vl_20260915_energie*` | Energiemessung am Edge-PoC mit vollständiger Zeitreihe | Abschnitt Energiebedarf |
| `bench/results/stift_strom_202609.json` | Stromaufnahme des Stifts je Betriebszustand | Abschnitt Energiebedarf |
| `bench/results/audiodauer_*.json` | Wiedergabedauer jeder Antwort | Akkulaufzeit |
| `bench/results/promptlaenge.jsonl` | Versuch zur Promptlänge | Ursachenanalyse Edge |
| `bench/results/kontrolle_cpu_20260915.jsonl` | Kontrollversuch ohne Beschleuniger | Ursachenanalyse Edge |
| `bench/summarize.py`, `bench/responses.py` | Mediane, Spannweiten und Antworttexte | Kapitel 6 |
| `bench/textqualitaet.py` | formale Verwertbarkeit der Antworten | Kapitel 6 |
| `bench/stift_latenz.py` | Median, 90. Perzentil und Anteil über 5 s der Wartezeit am Gerät | Kapitel 6 |
| `bench/stift_messreihe.py` | führt die kontrollierte Messreihe am Stift durch: zeigt die Bilder im Browser, schaltet den Server um, löst den Stift aus | Kapitel 4 und 6 |
| `bench/make_appendix.py` | erzeugt die Tabellen des Anhangs | Anhang |
| `bench/akku_szenarien.py`, `bench/audio_dauer.py` | Modellrechnung der Akkulaufzeit | Kapitel 6 |
| `bench/messe_energie.py`, `bench/plot_energie.py` | Energiemessung und ihre Abbildung | Kapitel 6 |
| `bench/README.md` | Laborbuch: Aufbau der Messrechner, Ablauf und Befunde der Messreihen | |

## Ergebnisse nachprüfen

Für die Auswertung reicht Python 3.10 oder neuer ohne weitere Pakete.

```bash
cd bench
python3 summarize.py results/*_20260910_*.jsonl results/*_20260914_*.jsonl --compare
python3 responses.py results/hybrid_*.jsonl --unique --lang de
python3 textqualitaet.py --selbsttest
python3 check_prompts.py
python3 stift_latenz.py results/stift_protokoll_202608_202609.jsonl
python3 stift_messreihe.py --auswerten results/stift_messreihe_20261018_093155.jsonl
```

Die Tabellen und Abbildungen der Arbeit entstehen direkt aus den Rohdaten.
`KIBA_THESIS` gibt das Verzeichnis der Arbeit an. Ohne die Variable landen
die Dateien unter `out/`.

```bash
cd bench
export KIBA_THESIS=/pfad/zur/arbeit
python3 make_appendix.py results/cloud_sonnet_20260910_161145.jsonl \
    results/edge_qwen2vl_20260910_160633.jsonl \
    results/edge_qwen3vl_20260914_132043.jsonl \
    results/hybrid_qwen3vl_20260910_161146.jsonl
python3 akku_szenarien.py
python3 plot_energie.py
```

## Messungen wiederholen

Jede Variante läuft auf der Hardware, auf der sie im System arbeiten würde. Der
Steuerrechner führt selbst keinen Benchmark aus, sondern startet die Läufe per
SSH. Die Bilder werden als Argumente übergeben oder unter `images/` abgelegt. Gebraucht werden ein Anthropic-API-Schlüssel für die Cloud, ein Compute
Module 5 mit Hailo-10H und HailoRT 5.3 für Edge, ein Rechner mit `llama-server`
für On-Premise und auf allen Messrechnern Piper mit der Stimme
`de_DE-thorsten-medium`. Einrichtung, Parameter und Fallstricke stehen in
[`bench/README.md`](bench/README.md).

```bash
cd bench
./bench_cloud.sh                 # Cloud, HOST=sw
./bench.sh                       # Edge, HOST=cm5
HOST=gaming ./bench_hybrid.sh    # On-Premise
```

Für die Energiemessung erwartet `messe_energie.py` das Werkzeug
[tc66c-toolkit](https://github.com/skgsergio/tc66c-toolkit) unter
`bench/tools/`. Fehlt es, nennt das Skript den Build-Befehl.
