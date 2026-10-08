#!/usr/bin/env bash
# Gemeinsame Funktionen der drei Treiberskripte.
#
# Dieser Mac fuehrt keinen Benchmark aus -- er kopiert Bildsatz und Messcode
# auf den jeweiligen Messrechner, startet den Lauf dort und holt die Rohdaten
# zurueck. Alles, was dabei fuer alle drei Varianten gleich ist, steht hier.

# Bildsatz bestimmen: Argumente, sonst der Bildsatz der Arbeit in ../images.
# Setzt das globale Array IMAGES.
resolve_images() {
    local script_dir="$1"
    shift

    if [ $# -gt 0 ]; then
        IMAGES=("$@")
    else
        local default_dir="$script_dir/../images"
        if [ ! -d "$default_dir" ]; then
            echo "FEHLER: $default_dir nicht gefunden." >&2
            echo "Entweder Bilder als Argumente uebergeben oder den Ordner anlegen." >&2
            exit 1
        fi
        IMAGES=()
        # Nullglob, damit ein leerer Ordner nicht das Glob-Muster selbst liefert.
        shopt -s nullglob
        for f in "$default_dir"/*.jpg "$default_dir"/*.jpeg \
                 "$default_dir"/*.png "$default_dir"/*.bmp; do
            IMAGES+=("$f")
        done
        shopt -u nullglob
    fi

    if [ ${#IMAGES[@]} -eq 0 ]; then
        echo "FEHLER: kein Bild gefunden." >&2
        exit 1
    fi
}

# Bildsatz auf dem Messrechner ersetzen.
#
# Die Namen werden durchnummeriert, damit die Reihenfolge im Log stabil ist und
# der Dateiname unabhaengig von Leerzeichen im Original. Der Inhalt bleibt
# unveraendert -- die SHA-256 im Datensatz muss zum Original passen.
upload_images() {
    local host="$1" remote_dir="$2"

    echo "==> Bildsatz ersetzen (${#IMAGES[@]} Bilder)"
    ssh "$host" "mkdir -p ~/$remote_dir/images && rm -f ~/$remote_dir/images/*"
    local i=1 img ext name base
    for img in "${IMAGES[@]}"; do
        if [ ! -f "$img" ]; then
            echo "FEHLER: $img nicht gefunden" >&2
            exit 1
        fi
        ext="${img##*.}"
        base="$(basename "${img%.*}" | tr -c 'A-Za-z0-9_-' '_')"
        printf -v name "img%02d_%s.%s" "$i" "$base" "$ext"
        scp -q "$img" "$host:~/$remote_dir/images/$name"
        echo "    $name  <-  $(basename "$img")"
        i=$((i + 1))
    done
}

# Rohdaten zurueckholen und auswerten.
#
# Es werden nur die Dateien des angeforderten Praefixes geholt, damit ein
# Cloud-Lauf nicht die Edge-Ergebnisse mit einsammelt. Das Glob deckt JSONL,
# *_env.json und *_antworten.txt gleichermassen ab.
fetch_results() {
    local host="$1" remote_dir="$2" script_dir="$3" prefix="$4"
    local local_results="$script_dir/results"

    echo "==> Rohdaten abholen"
    mkdir -p "$local_results"
    scp -q "$host:~/$remote_dir/results/${prefix}_*" "$local_results/"
    echo "    -> $local_results"

    local latest
    latest="$(ls -t "$local_results/${prefix}"_*.jsonl 2>/dev/null | head -1)"
    if [ -z "$latest" ]; then
        echo "WARNUNG: keine JSONL-Datei mit Praefix $prefix gefunden." >&2
        return 0
    fi

    local answers="${latest%.jsonl}_antworten.txt"
    if [ -f "$answers" ]; then
        echo "    Antworttexte: $(basename "$answers")"
    fi

    echo "==> Auswertung"
    python3 "$script_dir/summarize.py" "$latest"
}
