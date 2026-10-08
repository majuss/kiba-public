#!/usr/bin/env bash
# KIBA Cloud-Benchmark (Variante A): Claude Sonnet 4.6 ueber die Anthropic-API.
#
# Dieser Mac fuehrt keinen Benchmark aus. Das Skript kopiert Bildsatz und
# Messcode auf sturmwind, startet den Lauf dort und holt die Rohdaten zurueck.
# Der Cloudpfad des Systems geht ebenfalls von diesem Server aus -- die
# Netzstrecke ist damit Teil der gemessenen Latenz.
#
#   ./bench_cloud.sh                      Bildsatz der Arbeit aus ../images
#   ./bench_cloud.sh bild1.jpg bild2.jpg  eigener Bildsatz
#   REPEATS=5 LANGS=de,en TTS=1 ./bench_cloud.sh
#
# Ergebnisse landen in results/ neben diesem Skript.

set -euo pipefail

HOST="${HOST:-sw}"                       # SSH-Alias des Servers
REMOTE_DIR="${REMOTE_DIR:-kiba-bench}"
SERVER_DIR="${SERVER_DIR:-kiba/server}"  # dort liegen .venv, .env (API-Schluessel) und models/
REPEATS="${REPEATS:-5}"
WARMUP="${WARMUP:-1}"
LANGS="${LANGS:-de,en}"
MAX_TOKENS="${MAX_TOKENS:-1024}"
MODEL="${MODEL:-claude-sonnet-4-6}"
TTS="${TTS:-1}"
SLEEP="${SLEEP:-0}"

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd -P)"
# shellcheck source=lib_bench.sh
source "$SCRIPT_DIR/lib_bench.sh"

resolve_images "$SCRIPT_DIR" "$@"

# Das venv des laufenden Flask-Servers: dort sind anthropic und piper in genau
# den Versionen installiert, mit denen das System auch im Betrieb arbeitet.
PY="\$HOME/$SERVER_DIR/.venv/bin/python"

echo "==> Verbindung und Umgebung pruefen"
ssh -o ConnectTimeout=10 "$HOST" "hostname; uname -sm; \
    $PY -c 'import anthropic, piper; print(\"anthropic\", anthropic.__version__)'"

upload_images "$HOST" "$REMOTE_DIR"

echo "==> Messcode aktualisieren"
scp -q "$SCRIPT_DIR/kiba_common.py" \
       "$SCRIPT_DIR/run_cloud_benchmark.py" \
       "$SCRIPT_DIR/check_prompts.py" \
       "$SCRIPT_DIR/pronunciation.py" \
       "$HOST:~/$REMOTE_DIR/"

echo "==> Prompt-Gleichheit mit server.py pruefen"
ssh "$HOST" "cd ~/$REMOTE_DIR && $PY check_prompts.py \
    --server \$HOME/$SERVER_DIR/server.py --edge /nonexistent"

TTS_FLAG=""
[ "$TTS" = "1" ] && TTS_FLAG="--tts"

echo "==> Cloud-Benchmark starten (model=$MODEL, repeats=$REPEATS, langs=$LANGS, tts=$TTS)"
# set -a / . .env: der API-Schluessel bleibt auf dem Server und wandert nicht
# ueber die Kommandozeile, wo ihn jedes ps sehen wuerde.
ssh "$HOST" "cd ~/$REMOTE_DIR && set -a && . \$HOME/$SERVER_DIR/.env && set +a && \
    $PY run_cloud_benchmark.py \
    --images \$HOME/$REMOTE_DIR/images \
    --out \$HOME/$REMOTE_DIR/results \
    --model '$MODEL' \
    --repeats $REPEATS --warmup $WARMUP --langs $LANGS \
    --max-tokens $MAX_TOKENS --sleep $SLEEP \
    --piper-dir \$HOME/$SERVER_DIR/models $TTS_FLAG"

fetch_results "$HOST" "$REMOTE_DIR" "$SCRIPT_DIR" "cloud_sonnet"
