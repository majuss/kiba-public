#!/usr/bin/env bash
# KIBA Edge-Benchmark (Variante B): Qwen2-VL-2B-Instruct auf dem Hailo-10H.
#
# Dieser Mac fuehrt keinen Benchmark aus. Das Skript kopiert Bildsatz und
# Messcode auf den Compute Module 5, startet den Lauf dort und holt die
# Rohdaten zurueck.
#
#   ./bench.sh                      Bildsatz der Arbeit aus ../images
#   ./bench.sh bild1.jpg bild2.jpg  eigener Bildsatz
#   REPEATS=5 LANGS=de,en TTS=1 ./bench.sh
#
# Ergebnisse landen in results/ neben diesem Skript.

set -euo pipefail

HOST="${HOST:-${PI:-cm5}}"               # SSH-Alias des Compute Module 5
REMOTE_DIR="${REMOTE_DIR:-kiba-bench}"
REPEATS="${REPEATS:-5}"
WARMUP="${WARMUP:-1}"
LANGS="${LANGS:-de,en}"
MAX_TOKENS="${MAX_TOKENS:-1024}"
# TTS=1 misst zusaetzlich die Piper-Synthese des ersten Satzes auf dem Pi.
TTS="${TTS:-1}"

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd -P)"
# shellcheck source=lib_bench.sh
source "$SCRIPT_DIR/lib_bench.sh"

resolve_images "$SCRIPT_DIR" "$@"

echo "==> Verbindung zu $HOST pruefen"
ssh -o ConnectTimeout=10 "$HOST" \
    'hailortcli fw-control identify 2>&1 | grep -E "Device Architecture|Firmware Version"'

upload_images "$HOST" "$REMOTE_DIR"

echo "==> Messcode aktualisieren"
scp -q "$SCRIPT_DIR/run_edge_benchmark.py" \
       "$SCRIPT_DIR/kiba_common.py" \
       "$SCRIPT_DIR/check_prompts.py" \
       "$HOST:~/$REMOTE_DIR/"

# Die TTS-Stufe braucht piper-tts aus dem venv. Das venv ist mit
# --system-site-packages angelegt, sieht also weiterhin hailo_platform.
TTS_FLAG=""
PYTHON="python3"
if [ "$TTS" = "1" ]; then
    TTS_FLAG="--tts"
    PYTHON="\$HOME/$REMOTE_DIR/.venv/bin/python"
    scp -q "$SCRIPT_DIR/pronunciation.py" "$HOST:~/$REMOTE_DIR/"
fi

echo "==> Prompt-Gleichheit pruefen"
# server.py liegt nicht auf dem Pi; geprueft wird die Kopie im Edge-Skript
# gegen kiba_common.
ssh "$HOST" "cd ~/$REMOTE_DIR && $PYTHON check_prompts.py --server /nonexistent"

echo "==> Edge-Benchmark starten (repeats=$REPEATS, warmup=$WARMUP, langs=$LANGS, tts=$TTS)"
ssh "$HOST" "cd ~/$REMOTE_DIR && $PYTHON run_edge_benchmark.py \
    --repeats $REPEATS --warmup $WARMUP --langs $LANGS \
    --max-tokens $MAX_TOKENS $TTS_FLAG"

fetch_results "$HOST" "$REMOTE_DIR" "$SCRIPT_DIR" "edge_qwen2vl"
