#!/usr/bin/env python3
"""Wiedergabedauer der vollständigen Antworten einer Messreihe.

Die Messreihen schreiben nur die Audiodauer des ersten Satzes mit
(``first_sentence_audio_seconds``). Für die Akkulaufzeit des Stifts zählt aber,
wie lange er eine Antwort insgesamt abspielt. Dieses Skript vertont jede
gewertete Antwort erneut, satzweise und mit derselben Piper-Stufe wie die
Serverpipeline (``kiba_common.TTSStage``), und misst die Länge des erzeugten
PCM. Piper ist bei festen Parametern deterministisch; die Dauer ist damit eine
Eigenschaft des Antworttexts, kein Schätzwert.

    python3 audio_dauer.py results/cloud_sonnet_20260910_161145.jsonl \
        --piper-dir ~/kiba/server/models --out results/audiodauer_cloud_20260910.json
"""

from __future__ import annotations

import argparse
import json
import statistics
from pathlib import Path

from kiba_common import TTSStage, split_sentences


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("jsonl", type=Path)
    ap.add_argument("--piper-dir", type=Path, required=True)
    ap.add_argument("--out", type=Path, required=True)
    args = ap.parse_args()

    tts = TTSStage(args.piper_dir)
    runs = []
    for line in args.jsonl.read_text(encoding="utf-8").splitlines():
        r = json.loads(line)
        if r.get("warmup") or r.get("status") != "ok":
            continue
        seconds = sum(tts.audio_seconds(tts.synthesize(s))
                      for s in split_sentences(r["response_text"]))
        runs.append({
            "image": r["image"],
            "prompt_lang": r["prompt_lang"],
            "repeat": r["repeat"],
            "response_sha256": r["response_sha256"],
            "time_to_first_audio_s": r.get("time_to_first_audio_s"),
            "inference_total_s": r.get("inference_total_s"),
            "answer_audio_s": round(seconds, 3),
        })

    summary = {}
    for lang in sorted({r["prompt_lang"] for r in runs}):
        a = [r["answer_audio_s"] for r in runs if r["prompt_lang"] == lang]
        summary[lang] = {"n": len(a), "median_s": statistics.median(a),
                         "min_s": min(a), "max_s": max(a)}

    args.out.write_text(json.dumps({
        "source": args.jsonl.name,
        **tts.env(),
        "summary": summary,
        "runs": runs,
    }, ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps(summary, indent=1))


if __name__ == "__main__":
    main()
