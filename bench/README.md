# KIBA Benchmark-Suite — drei Architekturen, eine Messkette

Vergleicht die drei Architekturvarianten der Masterarbeit auf **demselben
eingefrorenen Bildsatz** mit **demselben Prompt** und **derselben
Satz-für-Satz-Sprachausgabe**.

| # | Variante | Modell | Läuft auf | Skript |
|---|---|---|---|---|
| A | **Cloud** | Claude Sonnet 4.6 (Anthropic API) | `sturmwind` (Server im LAN) | `./bench_cloud.sh` |
| B | **Edge** | Qwen2-VL-2B-Instruct (INT4, HEF) | `kiba-cm` / CM5 + Hailo-10H | `./bench.sh` |
| C | **Hybrid** | Qwen3-VL-8B-Instruct (4-Bit GGUF) | Gaming-Rechner, llama.cpp | `./bench_hybrid.sh` |

**Auf diesem Mac läuft kein Benchmark.** Die drei Skripte sind Treiber: sie
kopieren Bildsatz und Messcode auf den jeweiligen Messrechner, starten den Lauf
dort und holen die Rohdaten zurück. Jede Variante wird auf der Hardware
gemessen, auf der sie im System auch arbeiten würde — alles andere wäre keine
Architekturmessung.

Die Rohdaten in `results/` sind die Messreihen, auf denen die Ergebnisse der
Arbeit beruhen. Vorläufe vom 01. und 06.09.2026 mit älterem Prompt und älterem
Bildsatz gehören nicht dazu und sind hier nicht enthalten.

**Nur A läuft im Gerät.** Der Stift spricht ausschließlich mit dem
Cloud-Server. B und C sind Messgegenstände: sie verarbeiten archivierte Bilder
und werden nie an den Stift angeschlossen. Deshalb braucht keiner der beiden
einen `/analyze`-Endpunkt, und die Firmware braucht keinen Serverumschalter —
der Architekturvergleich entsteht vollständig aus den Rohdaten dieser Suite.

## Aufruf

```bash
./bench_cloud.sh                    # Variante A, auf sturmwind
./bench.sh                          # Variante B, auf dem CM5
HOST=gaming ./bench_hybrid.sh       # Variante C, sobald der Rechner steht
```

Ohne Argumente werden die Bilder aus `../images/` genommen (siehe Abschnitt
Bildsatz). Ein eigener
Satz geht als Argumentliste: `./bench.sh ~/bilder/*.jpg`

Parameter über Umgebungsvariablen, für alle drei gleich:

| Variable | Default | Bedeutung |
|---|---|---|
| `HOST` | je Skript | SSH-Ziel (`sw` / `cm5` / **muss gesetzt werden**) |
| `REPEATS` | 5 | gewertete Wiederholungen je Bild und Sprache |
| `WARMUP` | 1 | verworfene Vorläufe je Bild und Sprache |
| `LANGS` | `de,en` | `de` = Studienprompt, `en` = Kontrollbedingung |
| `MAX_TOKENS` | 1024 | wie `server.py` |
| `TTS` | 1 | Piper-Synthese des ersten Satzes mitmessen |

Cloud zusätzlich: `MODEL` (Default `claude-sonnet-4-6`), `SLEEP` (Pause
zwischen Läufen gegen Rate Limits).
Hybrid zusätzlich: `BASE_URL` (Default `http://127.0.0.1:8080`), `MODEL`,
`GGUF` (Pfad für die Prüfsumme), `TEMPERATURE`, `SEED`.

## Auswertung

```bash
python3 summarize.py results/*.jsonl              # je Bild und Sprache
python3 summarize.py results/*.jsonl --compare    # Gegenüberstellung
python3 summarize.py results/*.jsonl --csv auswertung.csv
```

### Antworttexte lesen

Jede Rohantwort steht vollständig im JSONL — aber eine Zeile mit 33 Feldern je
Lauf liest sich nicht. `responses.py` holt die Texte heraus:

```bash
python3 responses.py results/hybrid_*.jsonl --unique --lang de
python3 responses.py results/*.jsonl --image img03 --arch cloud
python3 responses.py results/*.jsonl --grep Pfannkuchen
python3 responses.py results/*.jsonl --unique --md anhang_antworten.md
```

`--unique` fasst identische Antworten zusammen und zeigt ihre Häufigkeit — damit
sieht man auf einen Blick, ob ein Modell reproduzierbar antwortet:

```
hybrid  |  Qwen3-VL-8B-Instruct  |  img01…  |  de  |  10 Läufe
  [10x identisch]  75 tok · 1.48s · Audio 1.13s
    Da ist ein weißer Teller auf einem Holztisch, darauf liegen ein paar …

cloud   |  claude-sonnet-4-6     |  img01…  |  de  |  10 Läufe
  [1x (rep 1)]  83 tok · 3.84s · Audio 3.51s · $0.0071
    … auf dem ein oder mehrere Pfannkuchen liegen …
  [1x (rep 3)]  87 tok · 4.08s · Audio 3.25s · $0.0071
    … auf dem ein Pfannkuchen liegt …
```

Weitere Filter: `--arch`, `--lang`, `--image`, `--grep`, `--first`, `--full`
(ganze Antwort statt der ersten 400 Zeichen), `--raw` (ungefilterte Ausgabe mit
Stop-Token), `--warmup`. `--md` schreibt einen zitierfähigen Markdown-Export für
den Anhang.

Liegen Läufe mehrerer Architekturen vor, druckt `summarize.py` von selbst eine
Gegenüberstellung — die Tabelle, die Kapitel 6 braucht:

```
Architektur  Modell                Spr    n     TTFT s   bis Audio s   Gesamt s   tok/s   Tokens   USD/Lauf
edge         Qwen2-VL-2B-Instruct  de    25       1.84          2.08     125.20    8.30  1025.00          -
edge         Qwen2-VL-2B-Instruct  en    25       1.54          2.64       6.73    8.28    44.00          -
```

Die Kostenspalte ist nur im Cloudpfad belegt; wo ein Wert fehlt, steht ein
Strich statt einer Schätzung.

### Tabellen für den Anhang der Arbeit

```bash
python3 make_appendix.py results/*.jsonl
```

Schreibt fertige LaTeX-Tabellen nach `$KIBA_THESIS/tables/` (ohne die Variable
nach `out/tables/` im Repository), die im Anhang per `\input{tables/<name>}`
eingebunden sind. `akku_szenarien.py` und `plot_energie.py` schreiben ebenfalls
dorthin bzw. nach `$KIBA_THESIS/figures/`.

| Datei | Inhalt |
|---|---|
| `bildsatz.tex` | Zuordnung `img01`–`img15` zu Auflösung, Größe, SHA-256 |
| `messreihen.tex` | Umfang und Reproduktionskontext je Architektur |
| `latenzen.tex` | **alle Zeitmessungen**, je Bild/Sprache/Architektur, plus Zusammenfassung |
| `antworten_cloud.tex` | Rohantworten je Architektur mit Qualitätsurteil |
| `antworten_edge-qwen2.tex` | " |
| `antworten_edge-qwen3.tex` | " |
| `antworten_hybrid.tex` | " |
| `bildtafel.tex` | Bildtafel des Bildsatzes (Bilder nach `figures/`) |

Damit bleiben Arbeit und Messdaten gekoppelt: neuer Lauf → erneuter Aufruf →
aktuelle Tabellen. Nichts wird abgetippt, also kann nichts auseinanderlaufen.

**Die Qualitätsspalte** kommt aus `results/bewertung_qualitaet.json`. Die
Bewertungen stammen vom Autor, zugeordnet über die SHA-256 des Antworttexts.
Das Skript vergibt selbst keine Bewertung.

Die Spalte `n` zählt, wie oft eine Antwort wortgleich auftrat — das ist selbst
ein Befund. Beim Hybrid steht dort durchgehend `10` (fester Seed, reproduzierbar),
bei der Cloud fast immer `1`. Weil 95 der 100 Cloud-Antworten verschieden sind,
druckt das Skript je Bild und Sprache höchstens drei ab und weist die
weggelassenen aus (`--sample 0` für alle). Der vollständige Wortlaut steht
ohnehin in den JSONL- und `_antworten.txt`-Dateien.

Nach dem Erzeugen läuft eine Strukturprüfung: balancierte Umgebungen,
konsistente Spaltenzahl, maskierte Sonderzeichen. Sie ersetzt keinen
LaTeX-Durchlauf, fängt aber die Fehler ab, die den Build sonst erst Minuten
später und mit irreführender Zeilenangabe abbrechen lassen. Fehlt eine
Messreihe noch, entsteht statt der Tabelle ein sichtbarer Platzhalter — eine
ausstehende Reihe soll auffallen, nicht verschwinden.

## Was gemessen wird

Je Lauf **zwei** Dateien, aus demselben Datensatz geschrieben:

- **`*.jsonl`** — das Archiv. Eine Zeile je Lauf, 33 Felder, maschinell
  auswertbar.
- **`*_antworten.txt`** — dieselben Antworten in lesbarer Form. Entsteht
  automatisch mit, wächst während des Laufs mit und lässt sich mit `tail -f`
  live mitlesen.

Dazu die **`*_env.json`** mit dem Reproduktionskontext des ganzen Laufs.

Die Textdatei sieht so aus:

```
Antworttexte: hybrid_qwen3vl_20260910_161146.jsonl
Architektur : hybrid
Modell      : Qwen3-VL-8B-Instruct
==============================================================================

[img01_20260904_162545_6a00bd3e_proc_.jpg] de rep 1
  75 tok  ·  1.48 s  ·  Audio 1.13 s
  Da ist ein weißer Teller auf einem Holztisch, darauf liegen ein paar
  flache, goldbraune Pfannkuchen. Man sieht auch noch ein bisschen von einem
  gelben Becher mit einem Muster …
```

Fehlgeschlagene Läufe stehen dort ebenfalls (`FEHLER ReadTimeout: …`) — sonst
entstünde der Eindruck, ein Lauf hätte nichts geliefert, wo er in Wahrheit
abgebrochen ist.

Für Läufe von vor dem 2026-09-06 lässt sich die Textdatei nachbilden, ohne neu
zu messen:

```bash
python3 make_answers.py results/*.jsonl
```

### Die Zeitmarken

Die Zeitmarken sind in allen drei Pfaden **dieselben Ereignisse**:

| Feld | Bedeutung |
|---|---|
| `time_to_first_token_s` | Anfrage → erstes Token (Prefill) |
| `time_to_first_sentence_text_s` | … → erster vollständiger Satz liegt als Text vor |
| `first_sentence_tts_s` | Dauer der Piper-Synthese dieses Satzes |
| **`time_to_first_audio_s`** | **Anfrage → Lautsprecher könnte zu sprechen beginnen** |
| `inference_total_s` | Anfrage → Ende der Antwort |
| `decode_tokens_per_s` | Tokens nach dem ersten je Sekunde nach dem ersten |

### Die Antwortfelder

| Feld | Inhalt |
|---|---|
| `response_text` | **die Bildbeschreibung**, bereinigt |
| `response_text_raw` | dieselbe Antwort ungefiltert, mit Stop-Token |
| `response_sha256` | Prüfsumme — zeigt, ob zwei Läufe wortgleich antworteten |
| `response_chars` | Länge in Zeichen |
| `first_sentence` | der Satz, der vertont wurde |

Dazu Tokenzahlen, `hit_token_limit`, SHA-256 und Auflösung der Bilddatei,
Promptsprache und Prompt-Hash. Der Cloudpfad schreibt zusätzlich
`input_tokens`, `cost_usd` und die Cache-Felder der API; der Hybridpfad
`finish_reason`, `temperature` und `seed`.

Die `*_env.json` hält Kernel, Python, Modell- und Laufzeitversionen,
Prompt-Hashes, TTS-Modell samt Prüfsumme — je nach Pfad außerdem HEF-SHA-256
und HailoRT-Version (Edge), SDK-Version und Preistabelle (Cloud),
GGUF-Prüfsumme und GPU-Kennung (Hybrid).

**Fehlgeschlagene Läufe werden als Fehlereintrag geschrieben, nicht durch einen
Ersatzwert überdeckt.** Warmup-Läufe sind markiert und gehen nicht in die
Statistik ein. Wo eine Größe nicht gemessen werden konnte, steht `null` — etwa
`decode_tokens_per_s`, wenn der Server keine Tokenzahlen liefert.

## Warum der Cloudpfad nicht durch `/analyze` läuft

`run_cloud_benchmark.py` spricht die Anthropic-API direkt an, nicht den
laufenden Flask-Server. Dessen Preprocessing, SSE-Broadcast und Threadpool
haben im Edge-Pfad keine Entsprechung; wären sie mitgemessen, ließe sich der
Unterschied zwischen den Architekturen nicht mehr vom Serveraufschlag trennen.
Gemessen wird der Modell- und Netzanteil. Der Aufschlag des Servers ist eine
eigene Frage und wäre eine eigene Messung.

Der Lauf startet trotzdem auf `sturmwind`, weil der Cloudpfad des Systems von
dort ausgeht — die Netzstrecke gehört zur Latenz.

## Aufbau der Skripte

```
kiba_common.py            Prompts, Satzsegmentierung, Piper-Stufe, JSONL-Format
check_prompts.py          prüft SHA-256-Gleichheit aller Promptquellen
lib_bench.sh              gemeinsame Treiberfunktionen (Upload, Abholen)
run_cloud_benchmark.py    Variante A   ─┐
run_edge_benchmark.py     Variante B    ├─ laufen auf dem Messrechner
run_hybrid_benchmark.py   Variante C   ─┘
bench_cloud.sh            Treiber A    ─┐
bench.sh                  Treiber B     ├─ laufen auf diesem Mac
bench_hybrid.sh           Treiber C    ─┘
summarize.py              Kennzahlen, Gegenüberstellung, CSV
responses.py              Antworttexte filtern, vergleichen, Markdown-Export
make_answers.py           *_antworten.txt für ältere Läufe nachbilden
make_appendix.py          LaTeX-Tabellen für den Anhang der Arbeit
hailo_status.sh           Zustand des Hailo-10H auf dem CM5
results/                  *.jsonl (Archiv) · *_antworten.txt (lesbar) · *_env.json
```

`kiba_common.py` hält die Messkette an einer Stelle. Jeder Treiber ruft vor dem
Lauf `check_prompts.py` auf und bricht ab, wenn die Prompt-Hashes auseinander-
laufen — eine stille Divergenz würde den gesamten Vergleich entwerten, und sie
fiele sonst erst beim Schreiben von Kapitel 6 auf.

`run_edge_benchmark.py` führt aus historischen Gründen eigene Kopien der
Prompts (Stand 2026-09-01, unverändert). Genau deshalb existiert die Prüfung.

## Aufbau auf den Messrechnern

### Cloud — `sturmwind` (`ssh sw`)

Debian 13, 4 Kerne, 12 GB RAM. Nutzt das venv des laufenden Flask-Servers
(nicht Teil dieses Repositorys), damit `anthropic` und `piper` in genau den
Versionen laufen, mit denen das System arbeitet. Für einen eigenen Lauf genügt
ein venv mit `anthropic` und `piper-tts`, `SERVER_DIR` zeigt dann darauf:

```
~/kiba/server/.venv        anthropic 0.122.0, piper, Python 3.13.5
~/kiba/server/models/      de_DE-thorsten-medium.onnx (+ .json)
~/kiba/server/.env         ANTHROPIC_API_KEY
```

Der API-Schlüssel wird auf dem Server aus `.env` gelesen und wandert nicht über
die Kommandozeile, wo ihn jedes `ps` sehen würde.

Verifiziert am 2026-09-06: ein Lauf über die volle Kette, 4,87 s gesamt,
2,89 s TTFT, 87 Tokens, 4,21 s bis Audio, 0,0071 USD.

### Edge — `kiba-cm` (`ssh cm5`)

Raspberry Pi Compute Module 5, Debian 13 Trixie arm64, Hailo-10H über PCIe.
Installiert am 2026-09-01:

```
hailo-h10-all 5.1.1 · h10-hailort 5.1.1 · python3-h10-hailort 5.1.1-1
~/kiba-bench/.venv                       piper-tts 1.7.0, onnxruntime 1.29.0
~/kiba-bench/models/Qwen2-VL-2B-Instruct.hef   2.344.333.123 Bytes
~/kiba-bench/models/de_DE-thorsten-medium.onnx
```

Das venv ist mit `--system-site-packages` angelegt (zwingend, sonst fehlt
`hailo_platform`). Die HEF-Version ist bewusst v5.1.1 passend zur Runtime;
das v5.2.0-Artefakt (3.132.838.611 Bytes) passt nicht dazu.

Modell lädt in ~10 s, Eingabeform 336 × 336 × 3 RGB.

#### Auslastung beobachten — was geht und was nicht

```bash
./hailo_status.sh          # einmalig
./hailo_status.sh watch    # alle 5 s
```

Zeigt Firmware-Antwort, PCIe-Gerät, Treibermodul, CM5-Temperatur und den
Fortschritt eines laufenden Benchmarks.

**Eine Auslastungsanzeige wie `nvidia-smi` oder `rocm-smi` gibt es für den
Hailo-10H nicht.** Zwei naheliegende Wege scheitern:

- `hailortcli measure-power` bricht mit `HAILO_OPEN_FILE_FAILURE(13)` ab,
  solange ein Benchmark läuft — der Chip wird exklusiv belegt, eine zweite
  Sitzung bekommt ihn nicht. **Für die Energiemessung (FF2) heißt das: sie muss
  *in* den Benchmarkprozess, nicht daneben.** Das ist ein Umbau von
  `run_edge_benchmark.py`, kein Aufruf danebenher.
- `hailortcli monitor` zeigt nur Prozesse, die mit `HAILO_MONITOR=1` gestartet
  wurden. Nachträglich lässt sich das nicht einschalten; der Benchmark müsste
  mit gesetzter Variable neu starten.

Indirekt beobachtbar bleibt: Der Chip antwortet auf `fw-control identify`
(also lebt er), und die JSONL-Datei wächst im erwarteten Takt. Bei einem
deutschen Lauf sind das ~125 s je Datensatz — bleibt die Datei länger
unverändert, hängt etwas.

### Hybrid — `debian` (`ssh gaming`)

Debian 14 (forky/sid), Kernel 7.1.12, Ryzen 7 9800X3D (16 Threads), 30 GB RAM,
Radeon RX 9070 XT 16 GB. Eingerichtet am 2026-09-06.

**Vulkan statt ROCm.** ROCm ist in Debian forky nicht paketiert; Mesa 26.1.6
bringt RADV mit RDNA4-Unterstützung mit und erkennt die Karte als
`AMD Radeon RX 9070 XT (RADV GFX1201)`. llama.cpp wurde deshalb mit
`-DGGML_VULKAN=ON` gebaut. Das Modell liegt vollständig auf der GPU: die Karte
hält 7,6 GB von 15,9 GB, der Serverprozess selbst nur ~2 MB RSS.

```
~/llama.cpp                build 73a43d1 (2026-09-06), Vulkan-Backend
~/kiba-bench/.venv         Python 3.14.7, httpx 0.28.1, piper-tts, onnxruntime 1.29.0
~/kiba-bench/models/Qwen3-VL-8B-Instruct-Q4_K_M.gguf   5.027.785.568 Bytes
~/kiba-bench/models/mmproj-F16.gguf                    1.159.030.336 Bytes
~/kiba-bench/models/de_DE-thorsten-medium.onnx         SHA-256 wie auf sturmwind
```

Modelle von `unsloth/Qwen3-VL-8B-Instruct-GGUF` — die reguläre Konvertierung.
Die „abliterated"-Varianten auf HuggingFace sind inhaltlich veränderte Modelle
und für einen Architekturvergleich unbrauchbar.

Server starten (muss vor dem Benchmark laufen):

```bash
setsid nohup ~/llama.cpp/build/bin/llama-server \
  -m ~/kiba-bench/models/Qwen3-VL-8B-Instruct-Q4_K_M.gguf \
  --mmproj ~/kiba-bench/models/mmproj-F16.gguf \
  -ngl 99 --host 127.0.0.1 --port 8080 -c 8192 \
  --no-cache-prompt --parallel 1 \
  < /dev/null > ~/llama_server.log 2>&1 &
```

`setsid` ist nötig, damit der Server das Ende der SSH-Sitzung überlebt.

#### `--no-cache-prompt` ist nicht optional

Der erste Hybrid-Lauf am 2026-09-06 lieferte **TTFT von 0,025 s bei 1499
Eingabetokens** — physikalisch unmöglich. Ursache: llama-server cacht Prompts
per Voreinstellung, und da jede Wiederholung dasselbe Bild mit demselben Prompt
schickt, wurde ab dem zweiten Lauf nur noch der KV-Cache gelesen. Gemessen war
der Cache, nicht das Modell.

Mit `--no-cache-prompt` liegt die TTFT bei 0,70–0,75 s — der 28-fache Wert.
Weder der Cloud- noch der Edge-Pfad hat ein Gegenstück zu diesem Cache, ein
Vergleich mit den gecachten Werten wäre also sinnlos gewesen. Der erste Lauf
wurde verworfen.

`run_hybrid_benchmark.py` warnt seitdem selbst, wenn Läufe mit einer TTFT unter
50 ms auftreten.

### Hybrid-Aufbau von Grund auf

Falls der Rechner neu aufgesetzt werden muss:

```bash
sudo apt-get install -y build-essential cmake git libcurl4-openssl-dev \
  libvulkan-dev mesa-vulkan-drivers vulkan-tools glslc pkg-config \
  spirv-headers spirv-tools glslang-tools libshaderc-dev python3-venv

git clone --depth 1 https://github.com/ggml-org/llama.cpp
cd llama.cpp
cmake -B build -DGGML_VULKAN=ON -DLLAMA_CURL=ON -DCMAKE_BUILD_TYPE=Release
cmake --build build --config Release -j16

python3 -m venv ~/kiba-bench/.venv
~/kiba-bench/.venv/bin/pip install httpx pillow piper-tts
```

`spirv-headers` wird von der CMake-Konfiguration verlangt und ist in den
llama.cpp-Anleitungen nicht immer erwähnt — ohne das Paket bricht `cmake -B
build` mit „Could not find SPIRV-Headers" ab.

## Bildsatz

Der Bildsatz der Arbeit besteht aus 15 Bildern: fünf Inhaltstypen (Alltag,
Bilderbuch, Katalog, Kinderbuch, Text) in je drei Schwierigkeitsstufen. Die
Bilder sind nicht veröffentlicht, weil sie Seiten aus Büchern und Katalogen
zeigen. Für einen eigenen Lauf gehören sie nach `../images/`. Die
Treiber benennen sie beim Hochladen in `img01` bis `img15` um, in derselben
Reihenfolge wie `bildsatz.tex`. Jede Zeile der Rohdaten führt die SHA-256 der
Eingabedatei, die Zuordnung lässt sich also jederzeit prüfen.

## Studienlauf 2026-09-10 — alle drei Architekturen, 15 Bilder

Maßgeblicher Lauf. 15 Bilder × de/en × 10 Wiederholungen + Warmup = je 330
Läufe, 300 gewertet, **0 Fehler** in allen drei Pfaden. `max_tokens=1024`,
Piper-Stufe aktiv. Neuer Systemprompt (siehe unten).

| Architektur | Modell | Spr | n | TTFT | **bis Audio** | Gesamt | tok/s | Tokens | USD/Lauf |
|---|---|---|---|---|---|---|---|---|---|
| cloud | claude-sonnet-4-6 | de | 150 | 2,32 s | **4,12 s** | 5,93 s | 42,0 | 146 | 0,0078 |
| cloud | claude-sonnet-4-6 | en | 150 | 2,08 s | **3,40 s** | 5,08 s | 38,7 | 108 | 0,0069 |
| edge | Qwen2-VL-2B-Instruct | de | 150 | 1,84 s | **4,21 s** | 24,51 s | 8,3 | 189 | — |
| edge | Qwen2-VL-2B-Instruct | en | 150 | 1,54 s | **3,49 s** | 124,83 s | 8,3 | 1025 | — |
| hybrid | Qwen3-VL-8B-Instruct | de | 150 | 0,71 s | **1,16 s** | 1,55 s | 97,0 | 83 | — |
| hybrid | Qwen3-VL-8B-Instruct | en | 150 | 0,70 s | **1,05 s** | 1,38 s | 95,6 | 65 | — |

Rohdaten: `results/cloud_sonnet_20260910_161145.jsonl`,
`results/edge_qwen2vl_20260910_160633.jsonl`,
`results/hybrid_qwen3vl_20260910_161146.jsonl`.
Cloud-Gesamtkosten der 300 gewerteten Läufe: **2,2111 USD**.
Reine Inferenzzeit über alle 330 Läufe: Hybrid 8 min, Cloud 32 min, Edge 375 min.

### Der neue Systemprompt und was er bewirkt

Die Fassung vom 2026-09-10 ersetzt die Aufzählung des Sichtbaren durch
Hintergrundwissen und verbietet negative Formulierungen („leider ist das zu
unscharf"). Beides ist in den Rohdaten messbar:

| | Cloud | Edge | Hybrid |
|---|---|---|---|
| negative Formulierungen (de) | 2 / 150 | 0 / 150 | 0 / 150 |
| Bildbeschreibungsfloskeln (de) | 3 / 150 | 60 / 150 | 0 / 150 |

Die Kürzungsvorgabe („zwei bis drei Sätze") wirkt beim Hybrid deutlich: Median
83 statt zuvor 172 Tokens. Claude nutzt den Rahmen mit 146 Tokens stärker aus.
Der Edge-Pfad ignoriert beide Vorgaben weitgehend — dazu unten mehr.

**Die Rangfolge der Latenz bleibt eindeutig: Hybrid < Cloud < Edge.** Der
Hybrid erreicht die 2,3-fache Decode-Rate der Cloud und ein Drittel ihrer Zeit
bis zur Sprachausgabe. Gegenüber dem 5-Bild-Lauf sind alle Cloud-Werte
gestiegen (bis Audio 2,58 → 4,12 s), weil die längeren Antworten des neuen
Prompts den ersten Satz später abschließen — kein Netzeffekt, sondern eine
Folge der Promptänderung.

**Die Streuung unterscheidet sich weiterhin um drei Größenordnungen.** Über
zehn Wiederholungen liegt die Spannweite der Gesamtzeit beim Hybrid zwischen
0,012 s und 0,030 s, bei der Cloud zwischen 1,057 s und 7,677 s. Der Hybrid
liefert in **allen 30** Bild-/Sprachgruppen byte-identische Antworten, die
Cloud in **keiner einzigen**.

**Beim Weltwissen liegt die Cloud vorn — jetzt deutlicher sichtbar.** Zum
Ninjago-Katalog liest Claude den Titel vor, ordnet ihn dem Sammelkartenspiel
zu, erklärt „Drehwurm" als deutsches Wort und referiert den abgedruckten
Spielertipp. Qwen3-VL erfüllt die Prompt-Vorgabe formal, füllt sie aber mit
Fantasie statt Wissen: „Das Plüschtier ist ein sanfter Träumer, der von
Abenteuern träumt." Der Prompt verbietet erfundene *Namen, Marken, Preise und
Zahlen* — erfundene Eigenschaften bleiben zulässig. Für die Qualitätsbewertung
in Kapitel 6 ist das die relevante Trennlinie: **Latenz spricht für den Hybrid,
Wissenstiefe für die Cloud.**

### Zweiter Edge-Lauf: Qwen3-VL-2B (14.09.)

Nach dem Befund zur Promptlänge wurde HailoRT von 5.1.1 auf 5.3.0 angehoben
und das zweite verfügbare Artefakt gemessen — 15 Bilder × de/en × 10
Wiederholungen, 300 gewertet, 0 Fehler.

| | Qwen2-VL-2B (A8W4) | **Qwen3-VL-2B (A16W4)** |
|---|---|---|
| TTFT de | 1,84 s | 3,34 s |
| Gesamt de | 24,51 s | 111,25 s |
| Decode | 8,3 tok/s | **4,74 tok/s** |
| Eingabeform | 336×336 | 288×512 |
| Modell laden | 9,9 s | 7,3 s |
| Token-Limit erreicht | — | **240/300 (80 %)** |

Der Durchsatz halbiert sich; das entspricht Hailos eigener Angabe (8,16 gegen
4,74 tok/s). Die Gesamtzeit ist wie beim Vorgänger **nicht als Latenz
interpretierbar**: 80 % der Läufe laufen gegen die Obergrenze.

**Das Ergebnis bleibt unbrauchbar, aber der Fehlertyp ändert sich.**

| | Qwen2-VL de/en | Qwen3-VL de/en |
|---|---|---|
| intakt | 0 % / 0 % | **13,3 % / 20,0 %** |
| Schleife | 13,3 % / 80,0 % | 80,0 % / 73,3 % |
| Fremdzeichen | 86,7 % / 20,0 % | 6,7 % / 6,7 % |

Der Zeichenzerfall ist praktisch verschwunden, Deutsch bleibt Deutsch, der
Bildbezug stimmt. An seine Stelle tritt semantische Erschöpfung: Das Modell
beginnt brauchbar und wiederholt dann einen Satz bis zur Obergrenze, etwa
dreizehnmal denselben:

> „Das ist ein großes, buntes Buch, das mit vielen Figuren und Kreativität zu
> spielen. […] Die Figuren sind mit einem großen, bunten, leuchtenden Kugel an
> der Seite, die man mit dem Finger ansehen kann." ×13

**Die intakten Antworten verteilen sich nicht zufällig.** Sie stammen aus
5 von 15 Bildern und dort jeweils aus genau einer Sprache:

| Bild | Sprache |
|---|---|
| img04 bilderbuch einfach | de |
| img06 bilderbuch mittel | en |
| img12 kinderbuch mittel | en |
| img13 text einfach | de |
| img15 text mittel | en |

Nie beide Sprachen zum selben Bild, nie ein Bild aus der Kategorie „komplex".
Alltagsgegenstände und Kataloge scheitern durchgängig. Das Modell trägt also
dort, wo wenig zu sagen ist — und kippt, sobald der Prompt mehr verlangt, als
es hergibt.

### Kontextgrenze: max\_tokens 512 statt 1024

Qwen3-VL hat 2048 Token Kontext. Mit dem ~850-Zeichen-Prompt und 144
Bildtoken scheitert `max_generated_tokens=1024` mit
`HAILO_INVALID_OPERATION(6)`; 768 läuft, 512 wurde für den Lauf gewählt.
Das ist eine Abweichung von Cloud und Hybrid (beide 1024) und beim Vergleich
der Gesamtzeiten zu berücksichtigen.

### Bekannte Lücke dieses Laufs

Der Lauf wurde ohne `--tts` gestartet. Dadurch fehlen `first_sentence`,
`time_to_first_sentence_text_s` und `time_to_first_audio_s` — also die
Leitgröße des Architekturvergleichs. TTFT, Decode-Rate und Gesamtzeit sind
davon unberührt.

Eine Rekonstruktion aus Antworttext und Decode-Rate wurde erwogen und
verworfen: Sie hätte geschätzte neben gemessene Werte in dieselbe Tabelle
gestellt. Wird die Größe für Kapitel 6 gebraucht, ist der Lauf mit `--tts`
zu wiederholen (~10 h).

### Der erste Edge-Lauf lieferte in keinem Lauf verwertbaren Text

Eine erste Auswertung mit einer Wiederholungsheuristik zählte 33 % der
deutschen Antworten als „intakt". Beim Nachsehen erwies sich das als
Artefakt der Heuristik: Auch diese Antworten sind Gibberish, nur zu kurz,
um als Schleife erkannt zu werden.

> „Das Bild ermutert**Tracey,output**: „Das\*\*\*\*\*\*\*\*."
> „DuFETCH, ein**odelo.SDKjsonp**; ein Kind \*((.) und**.ConnectionString**."

**Von 300 gewerteten Läufen enthält keiner brauchbaren Text** — weder
deutsch noch englisch. Die Latenzwerte messen damit nur, wie schnell das
Modell Unsinn erzeugt.

### Ursache: die Promptlänge, nicht das Sampling

Drei Hypothesen wurden am Gerät geprüft (`prompt_probe.py`, Rohdaten in
`results/promptlaenge.jsonl`):

| Hypothese | Prüfung | Ergebnis |
|---|---|---|
| Sampling zu heiß | `do_sample=False`, `frequency_penalty=1.2` | **kein Effekt**, Greedy liefert identischen Zerfall |
| Bildskalierung falsch | `input_frame_shape()` abgefragt | korrekt, 336$\times$336 wie vom HEF verlangt |
| **Promptlänge** | dasselbe Bild, Prompt variiert | **bestätigt** |

Gleiches Bild (`img13`), gleiches Modell, Greedy-Dekodierung, nur der Prompt
unterscheidet sich:

| Sprache | Zeichen | Ausgabe |
|---|---|---|
| en | 36 | *„The image shows a book with a child and a woman in a garden…"* — sauber |
| en | 121 | identisch sauber |
| en | 830 (Studienprompt) | *„Das Bildightschrift.apiUrl, 1000, 1000, 1000, …"* |
| de | 34 | *„Das Bild zeigt zwei Kinder, die**lecterischeatabase,assword,CONDS**…"* |
| de | 117 | kippt nach zwei Wörtern ins Englische, dann Zahlenschleife |
| de | 867 (Studienprompt) | *„…\"RIBERlayouts\"┻ 1000, 1000, 1000, …"* |

Englisch trägt bis etwa 120 Zeichen und bricht dann; **Deutsch degeneriert
bereits beim kürzestmöglichen Prompt**. Der Studienprompt liegt mit ~850
Zeichen weit jenseits der Belastungsgrenze dieses Artefakts.

Das ist ein eigenständiges Ergebnis für Kapitel 6 und unabhängig vom
Prompttext: Ein 2B-Modell in A8W4-Quantisierung trägt die Instruktionsdichte
nicht, die Cloud und Hybrid problemlos umsetzen. Die Grenze ist kein
gradueller Qualitätsabfall, sondern ein Kollaps.

### Modellalternativen auf dem Hailo-10H

Der GenAI-Katalog führt für die Architektur `hailo10h` genau **zwei** VLMs,
beide Qwen-2B. Kein SmolVLM, InternVL, PaliGemma, Florence-2 oder Moondream
(geprüft gegen `dev-public.hailo.ai` über die Versionen v5.0.0–v5.5.0).

| | Qwen2-VL-2B (eingesetzt) | Qwen3-VL-2B |
|---|---|---|
| Quantisierung | A8W4 channel-wise | **A16W4 group-wise** |
| Durchsatz | 8,16 tok/s | 4,74 tok/s |
| Eingabeform | 336$\times$336 | **512$\times$288** |
| ab HailoRT | 5.0.0 | **5.3.0** |

Qwen3-VL ist der einzige Kandidat: 16-Bit-Aktivierungen und feinere
Gewichtsgruppierung sind der Hebel, der bei mehrsprachiger Ausgabe
typischerweise greift. Zwei Hürden: HailoRT muss von 5.1.1 auf ≥5.3
aktualisiert werden, und die Eingabeform ändert sich — mit 336$\times$336
lädt das HEF nicht oder liefert Müll.

Ein Hailo-Statement zur Sprachdegeneration existiert nicht; im Community-Forum
finden sich zu Qwen2-VL nur Ladefehler, keine Qualitätsberichte.

### Bezug der HEF-Artefakte

`hailo-download-resources` ist kein HailoRT-Werkzeug, sondern ein
Console-Skript des Pakets `hailo-apps` — deshalb fehlt es auf dem CM5.
Direkter Bezug ohne dieses Paket:

```sh
curl -O https://dev-public.hailo.ai/v5.4.0/blob/Qwen3-VL-2B-Instruct.hef
```

Die Version im Pfad ist die Model-Zoo-Version und muss zur HailoRT-Version
passen.

## Was *nicht* gemessen ist

`time_to_first_audio_s` endet, sobald das PCM im Speicher liegt. **Nicht
enthalten** sind HTTP-Übertragung zum ESP32, I2S-Pufferbefüllung und der Anlauf
des MAX98357A.

Für den Architekturvergleich ist das unkritisch: diese Anteile fehlen in allen
drei Varianten gleichermaßen, weil B und C nie an den Stift angeschlossen
werden. Sie fallen damit aus dem Vergleich heraus, statt ihn zu verzerren.

Für eine Aussage über die **absolute** Ende-zu-Ende-Latenz des Geräts fehlen sie
allerdings. Diese Zahl ist ohne einen synchronisierten Zeitmarker beim
Wiedergabestart nicht messbar — die Lücke ist in `06_evaluation.tex` als offen
dokumentiert und betrifft nur Variante A, die einzige, die im Gerät läuft.

## Kontrollversuch: Qwen3-VL-2B ohne Beschleuniger (15.09.2026)

Frage: Verursacht die Hailo-Quantisierung die Wiederholungsschleifen von
Qwen3-VL-2B, oder gehoeren sie zum Modell?

Aufbau: dasselbe Modell als `Qwen3-VL-2B-Instruct-Q4_K_M.gguf` (unsloth) mit
`mmproj-Qwen3-VL-2B-Instruct-Q8_0.gguf` (ggml-org) unter llama.cpp auf der CPU
des CM5 -- also gleiche Hardware, kein Hailo. Gleiches Bild (img04), gleicher
Studienprompt (867 Zeichen, SHA d1b2b7e0de11818f), `--temp 0`, `-n 512`.

Ergebnis: **dieselbe Schleife.** Drei zutreffende Saetze, danach derselbe Satz
bis zur Tokengrenze (511 von 512 Token). `textqualitaet.py` klassifiziert
unabhaengig als `schleife`.

Gegenprobe mit kurzem Prompt ("Beschreibe dieses Bild in einem Satz.",
36 Zeichen): ein einzelner zutreffender Satz, Modell beendet von selbst.

Damit ist die Quantisierung als Ursache der Schleifen ausgeschlossen. Sie
erklaert nur den Zeichenzerfall von Qwen2-VL-2B (A8W4 kanalweise).

Rohdaten: `results/kontrolle_cpu_20260915.jsonl`

Befehl:
```bash
ssh cm5
cd ~/llama-hailo
M=~/kiba-bench/models
./build/bin/llama-mtmd-cli -m $M/Qwen3-VL-2B-Q4_K_M.gguf \
  --mmproj $M/mmproj-Qwen3-VL-2B-Instruct-Q8_0.gguf \
  --image ~/kiba-bench/images/img04_bilderbuch_einfach_.jpg \
  -p "$(cat /tmp/prompt_de.txt)" -n 512 --temp 0 -c 4096
```

### Hailo-Fork von llama.cpp: gebaut, aber nicht nutzbar

`hailo-ai/llama.cpp` mit `-DLLAMA_HAILO=ON` gebaut (`~/llama-hailo`, Commit
6a27290). Die Idee: Bildencoder auf der NPU, Textausgabe auf der CPU, indem man
ein `.hef` als `--mmproj` uebergibt.

Scheitert am fehlenden Artefakt. Der Code verlangt ein HEF mit **einer**
Netzwerkgruppe, genau 4 Ausgaengen und einer eingebetteten `hailo-config.json`.
Das veroeffentlichte `Qwen3-VL-2B-Instruct.hef` (3 GB) enthaelt drei Gruppen
(`base_model__prefill`, `base_model__tbt`, `qwen3_vl_vision_encoder`):

    [HailoRT] [error] CHECK failed - Model has more than one input!

Ein separates Vision-Encoder-HEF ist auf `dev-public.hailo.ai` nicht
veroeffentlicht (v5.3.0 und v5.4.0 geprueft, Positivkontrolle mit dem
Komplettmodell bestanden). Ohne Hailo-Werkzeugkette nicht selbst herstellbar.

Praktisch ist das ohnehin nachrangig: Der Kontrollversuch oben hat die
Textausgabe bereits auf der CPU laufen lassen, und sie schleift dort genauso.
Die Aufteilung wuerde das Qualitaetsproblem nicht loesen -- nur die
Encode-Zeit senken (CPU: 197 s fuer den Bildencoder).

## Energiemessung Edge-Pfad (15.09.2026)

Letzter Lauf vor Ruecksendung des AI HAT+ 2.

Aufbau: RDTech TC66C (Firmware 1.18) zwischen Netzteil und CM5, ueber
`/dev/cu.usbmodemTC661` am Mac mitgeschnitten. Werkzeug:
`skgsergio/tc66c-toolkit` (Commit afbd653). Das Binary gehört nach `tools/` und ist nicht eingecheckt, `messe_energie.py` nennt beim Fehlen den Build-Befehl.
Abtastung 500 ms, 3071 Messpunkte ueber 25,5 min.

**Warum extern:** Der PMIC des CM5 sieht den HAT nicht. Gegenprobe:

| Zustand | PMIC |
|---|---|
| Leerlauf | 2,25-2,30 W |
| CPU-Last 4 Kerne | 6,31-6,63 W |
| Hailo-Inferenz | 1,81-1,88 W |

CPU-Last schlaegt klar durch, NPU-Last gar nicht. Der PMIC wird trotzdem
parallel geloggt, um CM5-Anteil und Rest zu trennen.

### Ergebnis

| | Leerlauf | Last |
|---|---|---|
| extern gesamt | 3,23 W | 5,07 W |
| davon CM5 (PMIC) | 1,88 W | 1,89 W |
| Rest (HAT + Verluste) | 1,35 W | 3,18 W |

- 15 Laeufe, 2,179 Wh gesamt
- **0,145 Wh je Anfrage (523 J)**
- Kontrollrechnung Median x Dauer: 2,159 Wh -> 0,9 % Abweichung, keine Luecken

Der CM5 zieht unter Last dasselbe wie im Leerlauf. Die gesamte Mehrleistung
von 1,85 W geht an den HAT; die CPU wartet waehrend der Inferenz.

Rohdaten: `results/energie_20260915_103203.json` + `.jsonl`,
Benchmarkdaten `results/edge_qwen3vl_20260915_energie.jsonl`.

Befehl:
```bash
python3 messe_energie.py --leerlauf 60 -- \
  python3 run_edge_benchmark.py --hef models/Qwen3-VL-2B-Instruct.hef \
    --repeats 1 --warmup 0 --langs de --max-tokens 512
```

### Nicht gemessen

- Cloud und Hybrid: kein Vergleichswert, H3 bleibt damit ungeprueft
- Audio-Zeitmarken des Qwen3-VL-Laufs: der Lauf lief ohne `--tts`, nach
  Ruecksendung des HAT dauerhaft offen
