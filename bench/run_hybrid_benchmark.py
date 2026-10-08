#!/usr/bin/env python3
"""
KIBA Hybrid-Benchmark (Architekturvariante C): Qwen3-VL-8B-Instruct auf
selbst gehosteter Hardware, angesprochen ueber die OpenAI-kompatible
Schnittstelle von ``llama-server`` (llama.cpp).

Laeuft auf dem Hybrid-Rechner selbst, nicht auf dem Arbeitsrechner. Der
llama-server muss vorher gestartet sein, z. B.

    llama-server -m Qwen3-VL-8B-Instruct-Q4_K_M.gguf \\
                 --mmproj mmproj-Qwen3-VL-8B-Instruct-f16.gguf \\
                 -ngl 99 --host 127.0.0.1 --port 8080

Gemessen wird dieselbe Kette wie in Cloud- und Edge-Pfad:

    Anfrage -> erstes Token (TTFT) -> erster vollstaendiger Satz -> dessen
    Piper-Synthese -> Ende der Antwort.

Aufruf:
    python3 run_hybrid_benchmark.py --images ~/kiba-bench/images --repeats 5 --tts

Es werden ausschliesslich gemessene Werte geschrieben. Faellt ein Lauf aus,
steht im Datensatz ein Fehlereintrag, kein Ersatzwert.
"""

from __future__ import annotations

import argparse
import base64
import json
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
    capture,
    collect_images,
    image_meta,
    response_record,
    sha256_file,
    sha256_text,
    write_env,
)

DEFAULT_BASE_URL = "http://127.0.0.1:8080"
DEFAULT_MODEL = "Qwen3-VL-8B-Instruct"
DEFAULT_MAX_TOKENS = 1024
# Wie der Edge-Lauf: temperature 0.1, feste Seed. Der Cloudpfad kennt keine
# Seed, deshalb steht dort die API-Voreinstellung -- das ist in Kapitel 6 als
# Unterschied zu benennen, nicht stillschweigend anzugleichen.
DEFAULT_TEMPERATURE = 0.1
DEFAULT_SEED = 42


def encode_data_url(path: Path) -> str:
    suffix = path.suffix.lower()
    mime = {"png": "image/png", "bmp": "image/bmp"}.get(suffix.lstrip("."), "image/jpeg")
    b64 = base64.standard_b64encode(path.read_bytes()).decode("utf-8")
    return f"data:{mime};base64,{b64}"


def server_info(base_url: str) -> dict:
    """Was der llama-server ueber sich selbst meldet.

    Ohne diese Angaben ist nicht rekonstruierbar, welches Artefakt in welcher
    Quantisierung gemessen wurde.
    """
    import httpx

    info: dict = {}
    with httpx.Client(timeout=10.0) as client:
        for key, path in (("props", "/props"), ("models", "/v1/models")):
            try:
                resp = client.get(base_url.rstrip("/") + path)
                if resp.status_code == 200:
                    info[key] = resp.json()
            except Exception as exc:
                info[f"{key}_error"] = f"{type(exc).__name__}: {exc}"
    return info


def gpu_info() -> dict:
    """GPU-Kennung. Deckt sowohl ROCm (AMD) als auch nvidia-smi ab."""
    return {
        "rocm_smi": capture(["rocm-smi", "--showproductname"]),
        "nvidia_smi": capture(["nvidia-smi", "--query-gpu=name,driver_version,memory.total",
                               "--format=csv,noheader"]),
        "lspci_vga": capture(["sh", "-c", "lspci | grep -i 'vga\\|3d\\|display'"]),
    }


def single_run(client, base_url: str, data_url: str, prompt_text: str, model: str,
               max_tokens: int, temperature: float, seed: int,
               tts: TTSStage | None, timeout: float) -> dict:
    """Ein Streaming-Aufruf gegen /v1/chat/completions mit Zeitmessung.

    Es wird bewusst roh gegen die HTTP-Schnittstelle gesprochen statt ueber
    einen Client mit eigener Pufferung: nur so ist die Zeit bis zum ersten
    Token die Zeit bis zum ersten Token und nicht die Zeit bis zum ersten
    ausgelieferten Puffer.
    """
    payload = {
        "model": model,
        "max_tokens": max_tokens,
        "temperature": temperature,
        "seed": seed,
        "stream": True,
        # Manche llama.cpp-Builds liefern usage nur auf Anforderung.
        "stream_options": {"include_usage": True},
        "messages": [
            {
                "role": "user",
                "content": [
                    {"type": "image_url", "image_url": {"url": data_url}},
                    {"type": "text", "text": prompt_text},
                ],
            }
        ],
    }

    t_start = time.perf_counter()
    ttft_s = None
    parts: list[str] = []
    overlap = OverlappedTTS(tts, t_start)
    usage = None
    finish_reason = None
    chunk_count = 0

    with client.stream("POST", base_url.rstrip("/") + "/v1/chat/completions",
                       json=payload, timeout=timeout) as resp:
        resp.raise_for_status()
        for line in resp.iter_lines():
            if not line or not line.startswith("data:"):
                continue
            data = line[5:].strip()
            if data == "[DONE]":
                break
            event = json.loads(data)

            if event.get("usage"):
                usage = event["usage"]

            for choice in event.get("choices", []):
                if choice.get("finish_reason"):
                    finish_reason = choice["finish_reason"]
                piece = (choice.get("delta") or {}).get("content")
                if not piece:
                    continue
                if ttft_s is None:
                    ttft_s = time.perf_counter() - t_start
                chunk_count += 1
                parts.append(piece)
                overlap.feed(piece)

    total_s = time.perf_counter() - t_start
    text = "".join(parts)

    # Tokenzahl aus usage, sonst gar nicht. Die Zahl der Streaming-Chunks ist
    # *keine* Tokenzahl -- sie zu verwenden waere ein erfundener Messwert.
    output_tokens = (usage or {}).get("completion_tokens")
    input_tokens = (usage or {}).get("prompt_tokens")

    record = {
        "status": "ok",
        **response_record(text),
        "generated_tokens": output_tokens,
        "input_tokens": input_tokens,
        "stream_chunks": chunk_count,
        "finish_reason": finish_reason,
        "hit_token_limit": finish_reason == "length",
        "time_to_first_token_s": ttft_s,
        "inference_total_s": total_s,
        **overlap.record(),
    }

    if (ttft_s is not None and output_tokens is not None
            and output_tokens > 1 and total_s > ttft_s):
        record["decode_tokens_per_s"] = (output_tokens - 1) / (total_s - ttft_s)
    else:
        record["decode_tokens_per_s"] = None

    return record


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--images", type=Path, default=Path.home() / "kiba-bench" / "images")
    parser.add_argument("--out", type=Path, default=Path.home() / "kiba-bench" / "results")
    parser.add_argument("--base-url", default=DEFAULT_BASE_URL,
                        help="llama-server, OpenAI-kompatibel")
    parser.add_argument("--model", default=DEFAULT_MODEL,
                        help="Modellname im Request und in den Rohdaten")
    parser.add_argument("--gguf", type=Path,
                        help="Pfad zum GGUF; wird fuer die SHA-256-Pruefsumme gelesen")
    parser.add_argument("--repeats", type=int, default=5)
    parser.add_argument("--warmup", type=int, default=1)
    parser.add_argument("--max-tokens", type=int, default=DEFAULT_MAX_TOKENS)
    parser.add_argument("--langs", default="de,en")
    parser.add_argument("--temperature", type=float, default=DEFAULT_TEMPERATURE)
    parser.add_argument("--seed", type=int, default=DEFAULT_SEED)
    parser.add_argument("--timeout", type=float, default=600.0)
    parser.add_argument("--tts", action="store_true",
                        help="Piper-Synthese des ersten Satzes mitmessen")
    parser.add_argument("--piper-dir", type=Path,
                        default=Path.home() / "kiba-bench" / "models")
    args = parser.parse_args()

    langs = [x.strip() for x in args.langs.split(",") if x.strip()]
    unknown = [x for x in langs if x not in PROMPTS]
    if unknown:
        print(f"FEHLER: unbekannte Sprache(n): {unknown}. Erlaubt: {sorted(PROMPTS)}",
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
        import httpx
    except ImportError:
        print("FEHLER: Paket 'httpx' fehlt in dieser Python-Umgebung.", file=sys.stderr)
        return 1

    info = server_info(args.base_url)
    if "props" not in info and "models" not in info:
        print(f"FEHLER: llama-server unter {args.base_url} nicht erreichbar.",
              file=sys.stderr)
        print("        Server starten, dann erneut aufrufen.", file=sys.stderr)
        return 1

    print(f"Bilder:       {len(images)}")
    print(f"Sprachen:     {', '.join(langs)}")
    print(f"Wiederholung: {args.repeats} (+{args.warmup} Warmup)")
    print(f"Laeufe:       {len(images) * len(langs) * args.repeats} gewertet")
    print(f"Server:       {args.base_url}")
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

    env = base_environment()
    env.update({
        "architecture": "hybrid",
        "model": args.model,
        "runtime": "llama.cpp (llama-server, OpenAI-kompatibel)",
        "base_url": args.base_url,
        "max_tokens": args.max_tokens,
        "temperature": args.temperature,
        "seed": args.seed,
        "server_info": info,
        "gpu": gpu_info(),
        "cpu_model": capture(["sh", "-c", "grep -m1 'model name' /proc/cpuinfo"]),
    })
    if args.gguf:
        if args.gguf.exists():
            print("Bilde GGUF-Pruefsumme ... (dauert bei mehreren GB einen Moment)")
            env["gguf_path"] = str(args.gguf)
            env["gguf_sha256"] = sha256_file(args.gguf)
            env["gguf_bytes"] = args.gguf.stat().st_size
        else:
            print(f"WARNUNG: --gguf {args.gguf} existiert nicht, "
                  "Pruefsumme fehlt in der Umgebungsangabe.", file=sys.stderr)
    if tts is not None:
        env.update(tts.env())

    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    writer = JsonlWriter(args.out / f"hybrid_qwen3vl_{stamp}.jsonl")

    with httpx.Client() as client:
        for image_path in images:
            meta = image_meta(image_path)
            data_url = encode_data_url(image_path)
            print(f"\n[{image_path.name}] {meta['original_resolution']['width']}"
                  f"x{meta['original_resolution']['height']}")

            for lang in langs:
                prompt_text = PROMPTS[lang]
                for rep in range(-args.warmup, args.repeats):
                    is_warmup = rep < 0
                    try:
                        result = single_run(client, args.base_url, data_url, prompt_text,
                                            args.model, args.max_tokens, args.temperature,
                                            args.seed, tts, args.timeout)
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
                        "architecture": "hybrid",
                        "model": args.model,
                        "accelerator": "llama.cpp",
                        "max_generated_tokens": args.max_tokens,
                        "temperature": args.temperature,
                        "seed": args.seed,
                        "tts_enabled": tts is not None,
                        **meta,
                        **result,
                    })

                    label = f"{lang} " + ("warmup" if is_warmup
                                          else f"rep {rep + 1}/{args.repeats}")
                    if result["status"] == "ok":
                        tok = result["generated_tokens"]
                        line = (f"  {label}: {result['inference_total_s']:.2f}s  "
                                f"ttft {result['time_to_first_token_s']:.2f}s  "
                                f"{tok if tok is not None else '?'} tok")
                        if tts is not None:
                            audio = result.get("time_to_first_audio_s")
                            line += ("  audio " + (f"{audio:.2f}s" if audio is not None
                                                   else "n/a"))
                        print(line)
                    else:
                        print(f"  {label}: FEHLER {result['error_type']}: "
                              f"{result['error_message'][:120]}")

    env_path = args.out / f"hybrid_qwen3vl_{stamp}_env.json"
    write_env(env_path, env)

    scored = [r for r in writer.records if not r["warmup"]]
    ok = [r for r in scored if r["status"] == "ok"]
    failed = [r for r in scored if r["status"] != "ok"]
    print(f"\nFertig. {len(ok)} gueltige Laeufe, {len(failed)} Fehler.")

    # Prompt-Cache-Warnung.
    #
    # Laeuft der Server ohne --no-cache-prompt, bedient er jede Wiederholung
    # desselben Bildes aus dem KV-Cache; die Time-to-first-token faellt dann von
    # Sekundenbruchteilen auf wenige Millisekunden. Gemessen waere dann der
    # Cache, nicht das Modell -- und weder Cloud- noch Edge-Pfad haben dazu ein
    # Gegenstueck. Der Schwellwert ist grosszuegig: 50 ms Prefill fuer ueber
    # tausend Eingabetokens ist auf keiner Hardware erreichbar.
    ttfts = [r["time_to_first_token_s"] for r in ok
             if r.get("time_to_first_token_s") is not None]
    suspicious = [t for t in ttfts if t < 0.05]
    if suspicious:
        print()
        print(f"WARNUNG: {len(suspicious)} von {len(ttfts)} Laeufen mit TTFT unter "
              "50 ms.", file=sys.stderr)
        print("         Das deutet auf aktiven Prompt-Cache hin. Server mit "
              "--no-cache-prompt", file=sys.stderr)
        print("         neu starten und den Lauf wiederholen -- sonst wird der "
              "Cache gemessen,", file=sys.stderr)
        print("         nicht das Modell.", file=sys.stderr)

    # Fehlende Tokenzahlen ausweisen statt ersetzen: ohne usage ist die
    # Decode-Rate nicht berechenbar, und das gehoert in den Bericht.
    missing = [r for r in ok if r.get("generated_tokens") is None]
    if missing:
        print(f"Hinweis: {len(missing)} Laeufe ohne usage-Feld -- der Server "
              "liefert keine Tokenzahlen, Decode-Rate bleibt leer.")

    print(f"Rohdaten: {writer.path}")
    print(f"Antworten: {writer.text_path}")
    print(f"Umgebung: {env_path}")
    if failed:
        print("Hinweis: fehlgeschlagene Laeufe stehen als Fehlereintrag in den Rohdaten.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
