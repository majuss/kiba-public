#!/usr/bin/env bash
# Zustand des Hailo-10H auf dem CM5 anzeigen.
#
#   ./hailo_status.sh          einmalig
#   ./hailo_status.sh watch    alle 5 s, bis Strg-C
#
# ACHTUNG ZUR LESART: Die Speicherzeilen unter "CM5" sind der Arbeitsspeicher
# des Raspberry Pi -- NICHT der Speicher der TPU. Das Modell liegt aber gerade
# nicht im Host-RAM: das 2,18-GB-HEF wird ueber PCIe in die 8 GB LPDDR4 des
# Hailo-10H geschoben, der Benchmarkprozess belegt auf dem CM5 nur ~0,23 GB.
# Ein hoher freier Host-RAM sagt deshalb nichts ueber die Auslastung des Chips.
#
# Wie voll der TPU-Speicher ist, laesst sich mit dem installierten Stack
# (hailo-h10-all 5.1.1) NICHT auslesen. Geprueft und nicht vorhanden:
#   hailortcli fw-control identify --extended   liefert SoC-ID, LCS, SKU,
#       PM-Werte -- keine Speicherbelegung
#   /sys/class/hailo_chardev/hailo0/device/     nur PCIe-Standardattribute
#   /sys/kernel/debug/                          kein hailo-Eintrag
#   dmesg                                       nur Host-seitige Allokation
# Es gibt kein Gegenstueck zu nvidia-smi oder rocm-smi.
#
# Was der HEF auf dem Chip belegt, laesst sich nur statisch aus dem Artefakt
# ablesen:  hailortcli parse-hef <datei>  -- zeigt Netzgruppen, Kontextzahl
# (hier 134 + 124 + 95) und die Ein-/Ausgabeformen, nicht die Byte-Belegung.
#
# Weiteres, das NICHT geht und warum:
#
#   hailortcli measure-power  -- scheitert mit HAILO_OPEN_FILE_FAILURE(13),
#       solange ein Benchmark laeuft. Der Chip wird exklusiv belegt; eine
#       zweite Sitzung bekommt ihn nicht. Fuer die Energiemessung (FF2) muss
#       die Messung deshalb *in* den Benchmarkprozess, nicht daneben.
#
#   hailortcli monitor        -- zeigt nur Prozesse, die mit HAILO_MONITOR=1
#       gestartet wurden. Nachtraeglich laesst sich das nicht einschalten.
#       Wer das braucht, startet den Benchmark mit  HAILO_MONITOR=1 ...
#
# Beobachtbar bleiben: Firmware antwortet (= Chip lebt), PCIe-Verbindung und
# Verhandlungsbreite, Treiberzustand, und der Fortschritt des Benchmarks.

set -euo pipefail

HOST="${HOST:-cm5}"

show() {
    ssh -o ConnectTimeout=10 "$HOST" '
        echo "=== Hailo-10H (TPU)"
        timeout 15 hailortcli fw-control identify 2>&1 \
            | grep -E "Device Architecture|Firmware Version" \
            | sed "s/^/  /" \
            || echo "  Chip antwortet nicht (belegt oder Fehler)"
        echo "  Eigener Speicher   8 GB LPDDR4 -- Belegung nicht auslesbar,"
        echo "                     der Stack exportiert dafuer keine Schnittstelle"

        echo
        echo "=== PCIe-Anbindung"
        lspci -d 1e60: 2>/dev/null | sed "s/^/  /" || echo "  nicht gefunden"
        for f in current_link_speed current_link_width; do
            v=$(cat /sys/class/hailo_chardev/hailo0/device/$f 2>/dev/null) \
                && printf "  %-20s %s\n" "$f" "$v"
        done

        echo
        echo "=== Treiber"
        lsmod 2>/dev/null | grep -E "^hailo" | sed "s/^/  /" || echo "  kein Modul geladen"

        echo
        echo "=== CM5-Host (NICHT der TPU-Speicher)"
        printf "  CPU-Temp           %.1f C\n" "$(( $(cat /sys/class/thermal/thermal_zone0/temp) ))e-3"
        printf "  Load               %s\n" "$(cut -d" " -f1-3 /proc/loadavg)"
        printf "  RAM frei           %s von %s\n" \
            "$(free -h | awk "/^Mem:/ {print \$7}")" \
            "$(free -h | awk "/^Mem:/ {print \$2}")"

        echo
        echo "=== Benchmark"
        if pgrep -f "[r]un_edge_benchmark" > /dev/null; then
            pid=$(pgrep -f "[r]un_edge_benchmark" | head -1)
            printf "  laeuft (PID %s, seit %s)\n" "$pid" "$(ps -o etime= -p "$pid" | tr -d " ")"
            printf "  Host-RAM des Prozesses  %.2f GB (das Modell liegt auf der TPU)\n" \
                "$(( $(ps -o rss= -p "$pid" | tr -d " ") ))e-6"
            latest=$(ls -t ~/kiba-bench/results/*.jsonl 2>/dev/null | head -1)
            if [ -n "$latest" ]; then
                printf "  %s Datensaetze in %s\n" "$(wc -l < "$latest")" "$(basename "$latest")"
                printf "  zuletzt geschrieben: %s\n" "$(stat -c %y "$latest" | cut -d. -f1)"
            fi
        else
            echo "  kein Benchmark aktiv"
        fi
    '
}

if [ "${1:-}" = "watch" ]; then
    while true; do
        clear
        date "+%Y-%m-%d %H:%M:%S"
        show
        sleep 5
    done
else
    show
fi
