#!/usr/bin/env bash
# KIBA Hybrid-Benchmark (Variante C): Qwen3-VL-8B-Instruct auf dem eigenen
# Rechner, ueber llama.cpp (llama-server, OpenAI-kompatibel).
#
# Dieser Mac fuehrt keinen Benchmark aus. Das Skript kopiert Bildsatz und
# Messcode auf den Hybrid-Rechner, startet den Lauf dort und holt die Rohdaten
# zurueck.
#
# VORAUSSETZUNG: HOST muss gesetzt sein -- fuer den Gaming-Rechner existiert
# noch kein Eintrag in ~/.ssh/config. Sobald es einen gibt, hier eintragen.
#
#   HOST=gaming ./bench_hybrid.sh
#   HOST=gaming GGUF=~/models/Qwen3-VL-8B-Instruct-Q4_K_M.gguf ./bench_hybrid.sh
#   HOST=gaming REPEATS=5 LANGS=de,en TTS=1 ./bench_hybrid.sh
#
# Auf dem Hybrid-Rechner muss vorher laufen:
#   llama-server -m Qwen3-VL-8B-Instruct-Q4_K_M.gguf \
#                --mmproj mmproj-F16.gguf \
#                -ngl 99 --host 127.0.0.1 --port 8080 -c 8192 \
#                --no-cache-prompt --parallel 1
#
# --no-cache-prompt ist zwingend. Mit aktiviertem Prompt-Cache (Voreinstellung)
# bedient der Server jede Wiederholung desselben Bildes aus dem KV-Cache: die
# gemessene Time-to-first-token faellt dann von ~0,75 s auf ~0,025 s bei 1499
# Eingabetokens. Das waere kein Messwert des Modells, sondern einer des Caches --
# und weder der Cloud- noch der Edge-Pfad hat ein Gegenstueck dazu.
#
# Ergebnisse landen in results/ neben diesem Skript.

set -euo pipefail

HOST="${HOST:-}"
REMOTE_DIR="${REMOTE_DIR:-kiba-bench}"
PYTHON="${PYTHON:-\$HOME/$REMOTE_DIR/.venv/bin/python}"
BASE_URL="${BASE_URL:-http://127.0.0.1:8080}"
MODEL="${MODEL:-Qwen3-VL-8B-Instruct}"
GGUF="${GGUF:-}"
REPEATS="${REPEATS:-5}"
WARMUP="${WARMUP:-1}"
LANGS="${LANGS:-de,en}"
MAX_TOKENS="${MAX_TOKENS:-1024}"
TEMPERATURE="${TEMPERATURE:-0.1}"
SEED="${SEED:-42}"
TTS="${TTS:-1}"

if [ -z "$HOST" ]; then
    cat >&2 <<'EOF'
FEHLER: HOST ist nicht gesetzt.

Fuer den Hybrid-Rechner gibt es noch keinen SSH-Eintrag. Sobald er erreichbar
ist, entweder

    HOST=<adresse> ./bench_hybrid.sh

oder einen Eintrag in ~/.ssh/config anlegen:

    Host gaming
        HostName <adresse>
        User <benutzer>

und dann  HOST=gaming ./bench_hybrid.sh
EOF
    exit 1
fi

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd -P)"
# shellcheck source=lib_bench.sh
source "$SCRIPT_DIR/lib_bench.sh"

resolve_images "$SCRIPT_DIR" "$@"

echo "==> Verbindung und Umgebung pruefen"
ssh -o ConnectTimeout=10 "$HOST" "hostname; uname -sm; \
    $PYTHON -c 'import httpx, PIL; print(\"httpx\", httpx.__version__)'"

echo "==> llama-server erreichbar?"
# Von *dort* aus pruefen, nicht von hier: der Server lauscht typischerweise auf
# 127.0.0.1 und ist vom Mac aus gar nicht sichtbar.
ssh "$HOST" "curl -sS -m 5 -o /dev/null -w 'HTTP %{http_code}\n' $BASE_URL/v1/models" \
    || { echo "FEHLER: llama-server unter $BASE_URL nicht erreichbar." >&2; exit 1; }

upload_images "$HOST" "$REMOTE_DIR"

echo "==> Messcode aktualisieren"
scp -q "$SCRIPT_DIR/kiba_common.py" \
       "$SCRIPT_DIR/run_hybrid_benchmark.py" \
       "$SCRIPT_DIR/check_prompts.py" \
       "$SCRIPT_DIR/pronunciation.py" \
       "$HOST:~/$REMOTE_DIR/"

echo "==> Prompt-Gleichheit pruefen"
ssh "$HOST" "cd ~/$REMOTE_DIR && $PYTHON check_prompts.py \
    --server /nonexistent --edge /nonexistent"

TTS_FLAG=""
[ "$TTS" = "1" ] && TTS_FLAG="--tts"
GGUF_FLAG=""
[ -n "$GGUF" ] && GGUF_FLAG="--gguf $GGUF"

echo "==> Hybrid-Benchmark starten (model=$MODEL, repeats=$REPEATS, langs=$LANGS, tts=$TTS)"
ssh "$HOST" "cd ~/$REMOTE_DIR && $PYTHON run_hybrid_benchmark.py \
    --images \$HOME/$REMOTE_DIR/images \
    --out \$HOME/$REMOTE_DIR/results \
    --base-url '$BASE_URL' --model '$MODEL' $GGUF_FLAG \
    --repeats $REPEATS --warmup $WARMUP --langs $LANGS \
    --max-tokens $MAX_TOKENS --temperature $TEMPERATURE --seed $SEED \
    --piper-dir \$HOME/$REMOTE_DIR/models $TTS_FLAG"

fetch_results "$HOST" "$REMOTE_DIR" "$SCRIPT_DIR" "hybrid_qwen3vl"
