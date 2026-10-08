#!/usr/bin/env python3
"""
KIBA Cloud-Benchmark (Architekturvariante A): Claude Sonnet 4.6 ueber die
Anthropic-API.

Laeuft auf dem Server (``sturmwind``), nicht auf dem Arbeitsrechner -- der
Cloudpfad des Systems geht ebenfalls von dort aus, und die Netzstrecke ist Teil
der gemessenen Latenz.

Gemessen wird dieselbe Kette wie im Edge-Pfad:

    Anfrage -> erstes Token (TTFT) -> erster vollstaendiger Satz -> dessen
    Piper-Synthese -> Ende der Antwort.

Bewusst *nicht* durch ``/analyze`` des Flask-Servers: dessen Preprocessing,
SSE-Broadcast und Threadpool haben im Edge-Pfad keine Entsprechung. Gemessen
wird der Modell- und Netzanteil; der Serveraufschlag ist eine eigene Frage.

Aufruf:
    python3 run_cloud_benchmark.py --images ~/kiba-bench/images --repeats 5 --tts

Es werden ausschliesslich gemessene Werte geschrieben. Faellt ein Lauf aus,
steht im Datensatz ein Fehlereintrag, kein Ersatzwert.
"""

from __future__ import annotations

import argparse
import base64
import os
import sys
import time
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from kiba_common import (  # noqa: E402
    PROMPTS,
    JsonlWriter,
    OverlappedTTS,
    TTSStage,
    base_environment,
    collect_images,
    image_meta,
    response_record,
    sha256_text,
    write_env,
)

# Wie kiba/server/server.py::analyze_and_tts_stream (Stand 2026-09-06).
DEFAULT_MODEL = "claude-sonnet-4-6"
DEFAULT_MAX_TOKENS = 1024

# Abrechnungssaetze der Anthropic-API in USD je 1 Mio. Token, Stand 2026-09-06.
# Nur fuer die Kostenhochrechnung in Kapitel 6; die Tokenzahlen selbst kommen
# aus dem ``usage``-Feld der API, nicht aus einer Schaetzung.
PRICING_USD_PER_MTOK = {
    "claude-sonnet-4-6": {"input": 3.00, "output": 15.00},
    "claude-sonnet-5": {"input": 2.00, "output": 10.00},
    "claude-opus-5": {"input": 5.00, "output": 25.00},
    "claude-haiku-4-5": {"input": 1.00, "output": 5.00},
}


def encode_image(path: Path) -> str:
    return base64.standard_b64encode(path.read_bytes()).decode("utf-8")


def media_type(path: Path) -> str:
    suffix = path.suffix.lower()
    if suffix == ".png":
        return "image/png"
    if suffix == ".bmp":
        return "image/bmp"
    return "image/jpeg"


def single_run(client, image_b64: str, mime: str, prompt_text: str, model: str,
               max_tokens: int, tts: TTSStage | None) -> dict:
    """Ein Streaming-Aufruf mit Zeitmessung.

    Die Nachrichtenstruktur folgt ``server.py``: Bild vor Text, kein System-
    Prompt, keine Temperatureinstellung -- die API-Voreinstellung bleibt, wie
    sie im laufenden System auch bleibt.
    """
    t_start = time.perf_counter()
    ttft_s = None
    parts: list[str] = []
    overlap = OverlappedTTS(tts, t_start)
    usage = None
    stop_reason = None

    with client.messages.stream(
        model=model,
        max_tokens=max_tokens,
        messages=[
            {
                "role": "user",
                "content": [
                    {
                        "type": "image",
                        "source": {
                            "type": "base64",
                            "media_type": mime,
                            "data": image_b64,
                        },
                    },
                    {"type": "text", "text": prompt_text},
                ],
            }
        ],
    ) as stream:
        for chunk in stream.text_stream:
            if ttft_s is None:
                ttft_s = time.perf_counter() - t_start
            parts.append(chunk)
            overlap.feed(chunk)
        final = stream.get_final_message()
        usage = final.usage
        stop_reason = final.stop_reason

    total_s = time.perf_counter() - t_start
    text = "".join(parts)

    output_tokens = getattr(usage, "output_tokens", None)
    input_tokens = getattr(usage, "input_tokens", None)

    record = {
        "status": "ok",
        **response_record(text),
        "generated_tokens": output_tokens,
        "input_tokens": input_tokens,
        # Cache-Felder mitschreiben: bei identischem Prompt ueber viele Laeufe
        # koennte die API cachen, was die Kosten- und Latenzzahlen erklaeren
        # wuerde. Ohne die Felder waere dieser Effekt unsichtbar.
        "cache_read_input_tokens": getattr(usage, "cache_read_input_tokens", None),
        "cache_creation_input_tokens": getattr(usage, "cache_creation_input_tokens", None),
        "stop_reason": stop_reason,
        "hit_token_limit": stop_reason == "max_tokens",
        "time_to_first_token_s": ttft_s,
        "inference_total_s": total_s,
        **overlap.record(),
    }

    # Decode-Rate: Tokens nach dem ersten, geteilt durch die Zeit nach dem
    # ersten. Nur berechnen, wenn beide Werte tatsaechlich gemessen wurden.
    if (ttft_s is not None and output_tokens is not None
            and output_tokens > 1 and total_s > ttft_s):
        record["decode_tokens_per_s"] = (output_tokens - 1) / (total_s - ttft_s)
    else:
        record["decode_tokens_per_s"] = None

    price = PRICING_USD_PER_MTOK.get(model)
    if price and input_tokens is not None and output_tokens is not None:
        record["cost_usd"] = round(
            input_tokens / 1e6 * price["input"] + output_tokens / 1e6 * price["output"], 6
        )
    else:
        record["cost_usd"] = None

    return record


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--images", type=Path, default=Path.home() / "kiba-bench" / "images")
    parser.add_argument("--out", type=Path, default=Path.home() / "kiba-bench" / "results")
    parser.add_argument("--model", default=DEFAULT_MODEL)
    parser.add_argument("--repeats", type=int, default=5, help="Wiederholungen je Bild")
    parser.add_argument("--warmup", type=int, default=1, help="Verworfene Vorlaeufe je Bild")
    parser.add_argument("--max-tokens", type=int, default=DEFAULT_MAX_TOKENS,
                        help="wie server.py")
    parser.add_argument("--langs", default="de,en",
                        help="Promptsprachen: de (Studienprompt), en (Kontrollbedingung)")
    parser.add_argument("--tts", action="store_true",
                        help="Piper-Synthese des ersten Satzes mitmessen")
    parser.add_argument("--piper-dir", type=Path,
                        default=Path.home() / "kiba" / "server" / "models")
    parser.add_argument("--sleep", type=float, default=0.0,
                        help="Pause zwischen Laeufen in Sekunden (gegen Rate Limits)")
    args = parser.parse_args()

    langs = [x.strip() for x in args.langs.split(",") if x.strip()]
    unknown = [x for x in langs if x not in PROMPTS]
    if unknown:
        print(f"FEHLER: unbekannte Sprache(n): {unknown}. Erlaubt: {sorted(PROMPTS)}",
              file=sys.stderr)
        return 1

    if not os.environ.get("ANTHROPIC_API_KEY"):
        print("FEHLER: ANTHROPIC_API_KEY nicht gesetzt.", file=sys.stderr)
        print("        source ~/kiba/server/.env  oder  export ANTHROPIC_API_KEY=...",
              file=sys.stderr)
        return 1

    if not args.images.is_dir():
        print(f"FEHLER: Bildverzeichnis fehlt: {args.images}", file=sys.stderr)
        return 1

    images = collect_images(args.images)
    if not images:
        print(f"FEHLER: keine Bilder in {args.images}", file=sys.stderr)
        return 1

    try:
        import anthropic
    except ImportError:
        print("FEHLER: Paket 'anthropic' fehlt in dieser Python-Umgebung.", file=sys.stderr)
        return 1

    print(f"Bilder:       {len(images)}")
    print(f"Sprachen:     {', '.join(langs)}")
    print(f"Wiederholung: {args.repeats} (+{args.warmup} Warmup)")
    print(f"Laeufe:       {len(images) * len(langs) * args.repeats} gewertet")
    print(f"Modell:       {args.model}")

    tts = None
    if args.tts:
        print("Lade Piper-Stimme ...")
        try:
            tts = TTSStage(args.piper_dir)
            print(f"    {tts.model_name}, {tts.sample_rate} Hz")
        except Exception as exc:
            print(f"FEHLER: TTS-Stufe nicht ladbar: {type(exc).__name__}: {exc}",
                  file=sys.stderr)
            return 1

    client = anthropic.Anthropic()

    env = base_environment()
    env.update({
        "architecture": "cloud",
        "model": args.model,
        "max_tokens": args.max_tokens,
        "anthropic_sdk_version": getattr(anthropic, "__version__", None),
        "pricing_usd_per_mtok": PRICING_USD_PER_MTOK.get(args.model),
        "endpoint": "messages.stream",
    })
    if tts is not None:
        env.update(tts.env())

    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    writer = JsonlWriter(args.out / f"cloud_sonnet_{stamp}.jsonl")

    for image_path in images:
        meta = image_meta(image_path)
        image_b64 = encode_image(image_path)
        mime = media_type(image_path)
        print(f"\n[{image_path.name}] {meta['original_resolution']['width']}"
              f"x{meta['original_resolution']['height']}")

        for lang in langs:
            prompt_text = PROMPTS[lang]
            for rep in range(-args.warmup, args.repeats):
                is_warmup = rep < 0
                try:
                    result = single_run(client, image_b64, mime, prompt_text,
                                        args.model, args.max_tokens, tts)
                except Exception as exc:  # Fehler protokollieren, nicht ersetzen
                    result = {
                        "status": "error",
                        "error_type": type(exc).__name__,
                        "error_message": str(exc),
                    }

                writer.write({
                    "image": image_path.name,
                    "prompt_lang": lang,
                    "prompt_sha256": sha256_text(prompt_text),
                    "repeat": None if is_warmup else rep + 1,
                    "warmup": is_warmup,
                    "architecture": "cloud",
                    "model": args.model,
                    "accelerator": "Anthropic API",
                    "max_generated_tokens": args.max_tokens,
                    "tts_enabled": tts is not None,
                    **meta,
                    **result,
                })

                label = f"{lang} " + ("warmup" if is_warmup
                                      else f"rep {rep + 1}/{args.repeats}")
                if result["status"] == "ok":
                    line = (f"  {label}: {result['inference_total_s']:.2f}s  "
                            f"ttft {result['time_to_first_token_s']:.2f}s  "
                            f"{result['generated_tokens']} tok")
                    if tts is not None:
                        audio = result.get("time_to_first_audio_s")
                        # None = kein Satzende im Strom, also keine Sprache.
                        line += ("  audio " + (f"{audio:.2f}s" if audio is not None
                                               else "n/a"))
                    if result.get("cost_usd") is not None:
                        line += f"  ${result['cost_usd']:.4f}"
                    print(line)
                else:
                    print(f"  {label}: FEHLER {result['error_type']}: "
                          f"{result['error_message'][:120]}")

                if args.sleep:
                    time.sleep(args.sleep)

    env_path = args.out / f"cloud_sonnet_{stamp}_env.json"
    write_env(env_path, env)

    scored = [r for r in writer.records if not r["warmup"]]
    ok = [r for r in scored if r["status"] == "ok"]
    failed = [r for r in scored if r["status"] != "ok"]
    print(f"\nFertig. {len(ok)} gueltige Laeufe, {len(failed)} Fehler.")

    costs = [r["cost_usd"] for r in ok if r.get("cost_usd") is not None]
    if costs:
        print(f"API-Kosten gewerteter Laeufe: ${sum(costs):.4f} "
              f"(Median ${sorted(costs)[len(costs) // 2]:.4f}/Lauf)")

    print(f"Rohdaten: {writer.path}")
    print(f"Antworten: {writer.text_path}")
    print(f"Umgebung: {env_path}")
    if failed:
        print("Hinweis: fehlgeschlagene Laeufe stehen als Fehlereintrag in den Rohdaten.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
