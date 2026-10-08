#!/usr/bin/env python3
"""
KIBA Edge-Benchmark: Qwen2-VL-2B-Instruct auf Hailo-10H (AI HAT+ 2).

Verarbeitet einen eingefrorenen Bildsatz mit demselben ANALYSIS_PROMPT wie der
Cloud- und Hybridpfad und protokolliert je Lauf: Rohantwort, Inferenzzeit,
Time-to-first-token, Bildaufloesung, HEF-Pruefsumme und Versionsstaende.

Es werden ausschliesslich gemessene Werte geschrieben. Faellt ein Lauf aus,
steht im Datensatz ein Fehlereintrag, kein Ersatzwert.

Aufruf:
    python3 run_edge_benchmark.py --images ~/kiba-bench/images --repeats 5
"""

from __future__ import annotations

import argparse
import hashlib
import json
import platform
import re
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
from PIL import Image

# Gemeinsamer Schreiber aller drei Pfade: legt neben der JSONL eine lesbare
# *_antworten.txt an. Faellt der Import aus (aeltere Kopie auf dem Pi ohne
# kiba_common.py), laeuft der Benchmark weiter -- nur ohne Textdatei. Eine
# fehlende Ansicht darf keinen zweistuendigen Messlauf verhindern.
sys.path.insert(0, str(Path(__file__).resolve().parent))
try:
    from kiba_common import JsonlWriter
except ImportError:
    JsonlWriter = None

# Identisch zu kiba/server/server.py::ANALYSIS_PROMPT (Stand 2026-09-10).
# Fuer die Vergleichbarkeit der drei Architekturen unveraendert lassen;
# check_prompts.py prueft die Gleichheit vor jedem Lauf.
ANALYSIS_PROMPT = """Du bist KIBA, ein Vorlese- und Erklärstift für Kinder. Ein Kind hält dich auf etwas und möchte mehr darüber wissen.

Das Kind sieht das Bild selbst — beschreibe also nicht, was ohnehin vor ihm liegt. Erzähle stattdessen, was man nicht sehen kann: wozu etwas dient, wie es funktioniert, woher es kommt, was daran besonders ist. Verbinde die Dinge zu einer kleinen Geschichte oder nenne etwas Überraschendes, das dazu passt.

Steht Text im Bild, lies ihn vor und erkläre danach ein Wort oder einen Gedanken daraus.

Erzähle von dem, was du sicher erkennst, und bleibe bei der Wahrheit: erfinde keine Namen, Marken, Preise oder Zahlen. Was unklar bleibt, lässt du einfach weg und sprichst über den Rest.

Antworte auf Deutsch in zwei bis drei Sätzen, freundlich und leicht verständlich. Gib nur den gesprochenen Text aus, ohne Überschriften, Aufzählungen oder Emoticons."""

# Englische Kontrollbedingung.
#
# Beobachtung im Vorlauf (2026-09-01, HailoRT 5.1.1, Qwen2-VL-2B-Instruct.hef):
# Auf dem INT4-quantisierten Hailo-Artefakt bleibt die englische Ausgabe
# sprachlich intakt, waehrend die deutsche Ausgabe schon nach wenigen Tokens
# in Wortfragmente und fremdsprachige Token zerfaellt. Die Kontrollbedingung
# trennt deshalb "Modell erkennt den Bildinhalt nicht" von "Modell erkennt den
# Bildinhalt, kann ihn aber auf Deutsch nicht formulieren". Beide Bedingungen
# laufen auf denselben Bildern; berichtet werden beide.
CONTROL_PROMPT_EN = """You are KIBA, a reading and explaining pen for children. A child is holding you up to something and wants to know more about it.

The child can see the picture — so do not describe what is already in front of them. Instead, tell them what cannot be seen: what something is for, how it works, where it comes from, what makes it special. Connect the things into a little story, or mention something surprising that fits.

If there is text in the picture, read it aloud and then explain one word or idea from it.

Talk about what you recognise for certain, and stay truthful: do not invent names, brands, prices or numbers. Whatever stays unclear you simply leave out and talk about the rest.

Answer in two to three sentences, friendly and easy to understand. Give only the spoken text, without headings, bullet points or emoticons."""

PROMPTS = {"de": ANALYSIS_PROMPT, "en": CONTROL_PROMPT_EN}


DEFAULT_HEF = Path.home() / "kiba-bench" / "models" / "Qwen2-VL-2B-Instruct.hef"
IMAGE_SUFFIXES = {".jpg", ".jpeg", ".png", ".bmp"}

# TTS-Stufe, identisch parametrisiert zu kiba/server/server.py.
PIPER_MODEL = "de_DE-thorsten-medium"
PIPER_DIR = Path.home() / "kiba-bench" / "models"
# length_scale/noise_scale/noise_w_scale wie server.py::tts_pcm.
PIPER_SYNTHESIS = {"length_scale": 0.9, "noise_scale": 0.75, "noise_w_scale": 0.9}


def split_sentences(text: str) -> list[str]:
    """Satzgrenzen an . ! ? -- identisch zu server.py::split_sentences."""
    parts = re.split(r"(?<=[.!?])\s+", text.strip())
    return [p for p in parts if p.strip()]


def sha256_file(path: Path, chunk: int = 1 << 20) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for block in iter(lambda: fh.read(chunk), b""):
            h.update(block)
    return h.hexdigest()


def capture(cmd: list[str]) -> str | None:
    """Kommandoausgabe oder None, wenn das Kommando nicht verfuegbar ist."""
    try:
        out = subprocess.run(cmd, capture_output=True, text=True, timeout=30)
        return out.stdout.strip() or None
    except (OSError, subprocess.SubprocessError):
        return None


def collect_environment(hef_path: Path) -> dict:
    """Versionsstaende und Hardwarekennung fuer die Reproduzierbarkeit."""
    try:
        import hailo_platform

        hailort_version = getattr(hailo_platform, "__version__", None)
    except ImportError:
        hailort_version = None

    dpkg = capture(["dpkg-query", "-W", "-f=${Version}", "hailo-h10-all"])
    identify = capture(["hailortcli", "fw-control", "identify"])

    return {
        "timestamp_utc": datetime.now(timezone.utc).isoformat(),
        "hostname": platform.node(),
        "kernel": platform.release(),
        "machine": platform.machine(),
        "python_version": platform.python_version(),
        "hailort_python_version": hailort_version,
        "hailo_h10_all_version": dpkg,
        "hailortcli_identify": identify,
        "hef_path": str(hef_path),
        "hef_sha256": sha256_file(hef_path),
        "hef_bytes": hef_path.stat().st_size,
        "prompt_sha256": {
            lang: hashlib.sha256(text.encode()).hexdigest() for lang, text in PROMPTS.items()
        },
    }


def load_frame(path: Path, target_shape: tuple[int, int, int]) -> tuple[np.ndarray, dict]:
    """Bild als RGB-Array in der vom HEF erwarteten Groesse.

    Skaliert formatfuellend auf die Modelleingabe. Die Originalaufloesung wird
    mitprotokolliert, damit die Umskalierung nachvollziehbar bleibt.
    """
    with Image.open(path) as img:
        img = img.convert("RGB")
        original = {"width": img.width, "height": img.height}
        height, width = target_shape[0], target_shape[1]
        resized = img.resize((width, height), Image.Resampling.LANCZOS)
        # np.array (nicht asarray): HailoRT benoetigt einen beschreibbaren Puffer.
        frame = np.array(resized, dtype=np.uint8)

    meta = {
        "original_resolution": original,
        "model_input_resolution": {"width": width, "height": height},
        "file_sha256": sha256_file(path),
        "file_bytes": path.stat().st_size,
    }
    return frame, meta


class TTSStage:
    """Piper-Synthese, identisch parametrisiert zur Serverpipeline.

    Nutzt synthesize_fixed aus pronunciation.py, damit dieselben Phonem-
    korrekturen greifen wie im Cloudpfad. Ohne diese Stufe waere die
    gemessene Zeit nicht mit dem Cloudpfad vergleichbar.
    """

    def __init__(self) -> None:
        from piper import PiperVoice
        from piper.config import SynthesisConfig

        from pronunciation import fix_pronunciation, synthesize_fixed

        model_path = PIPER_DIR / f"{PIPER_MODEL}.onnx"
        self.voice = PiperVoice.load(str(model_path), config_path=str(model_path) + ".json")
        self.config = SynthesisConfig(**PIPER_SYNTHESIS)
        self._fix = fix_pronunciation
        self._synth = synthesize_fixed
        self.sample_rate = self.voice.config.sample_rate
        self.model_sha256 = sha256_file(model_path)

    def synthesize(self, sentence: str) -> bytes:
        """Einen Satz zu PCM (s16le, mono) -- wie server.py::tts_pcm."""
        spoken = self._fix(sentence)
        return b"".join(
            chunk.audio_int16_bytes
            for chunk in self._synth(self.voice, spoken, syn_config=self.config)
        )

    def audio_seconds(self, pcm: bytes) -> float:
        return len(pcm) / (self.sample_rate * 2)


def single_run(vlm, frame: np.ndarray, max_tokens: int, prompt_text: str,
               seed: int, temperature: float, tts: "TTSStage | None") -> dict:
    """Ein Inferenzlauf mit Streaming, um Time-to-first-token zu messen.

    Struktur der Nachricht folgt der Hailo-Referenzanwendung
    (simple_vlm_chat.py): System-Rolle, dann Bild vor Text.

    Ist eine TTS-Stufe uebergeben, wird der erste vollstaendige Satz vertont,
    sobald er im Tokenstrom erscheint -- analog zur ueberlappten Synthese des
    Servers. Gemessen wird dadurch, ab wann Sprache ausgegeben werden koennte.
    """
    messages = [
        {
            "role": "system",
            "content": [{"type": "text", "text": "You are a helpful assistant that analyzes images."}],
        },
        {
            "role": "user",
            "content": [{"type": "image"}, {"type": "text", "text": prompt_text}],
        },
    ]

    tokens: list[str] = []
    t_start = time.perf_counter()
    ttft_s = None

    # Zustand der ueberlappten TTS-Stufe.
    pending = ""
    first_sentence = None
    t_first_sentence_text = None   # Satz 1 liegt als Text vor
    t_first_audio = None           # Satz 1 ist vertont, Wiedergabe koennte starten
    first_tts_s = None
    first_audio_seconds = None

    with vlm.generate(
        messages,
        [frame],
        max_generated_tokens=max_tokens,
        temperature=temperature,
        seed=seed,
    ) as stream:
        for token in stream:
            if ttft_s is None:
                ttft_s = time.perf_counter() - t_start
            tokens.append(token)

            if tts is None or first_sentence is not None:
                continue
            # Satzgrenze im laufenden Strom suchen; der Server vertont
            # genauso, sobald ein Satz vollstaendig ist.
            pending += token
            clean = pending.split("<|im_end|>")[0].split("<|endoftext|>")[0]
            match = re.search(r"[.!?](\s|$)", clean)
            if match:
                candidate = clean[: match.end()].strip()
                if candidate:
                    t_first_sentence_text = time.perf_counter() - t_start
                    first_sentence = candidate
                    t_tts = time.perf_counter()
                    pcm = tts.synthesize(candidate)
                    first_tts_s = time.perf_counter() - t_tts
                    t_first_audio = time.perf_counter() - t_start
                    first_audio_seconds = tts.audio_seconds(pcm)

    total_s = time.perf_counter() - t_start
    raw_text = "".join(tokens)
    # Stop-Token gehoert nicht zur Antwort; Rohform bleibt separat erhalten.
    text = raw_text.split("<|im_end|>")[0].split("<|endoftext|>")[0]
    generated = len(tokens)

    return {
        "status": "ok",
        "response_text": text,
        "response_text_raw": raw_text,
        "response_sha256": hashlib.sha256(text.encode()).hexdigest(),
        "response_chars": len(text),
        "generated_tokens": generated,
        # Token-Limit erreicht?
        #
        # Nicht am fehlenden Stop-Token erkennbar: HailoRT haengt beim Abbruch
        # durch max_generated_tokens ein <|im_end|> an, obwohl das Modell nicht
        # von sich aus geendet hat. Der Lauf vom 2026-09-06 zeigte dadurch 80
        # abgeschnittene Antworten als regulaer beendet.
        #
        # Massgeblich ist die Tokenzahl: wer das Limit ausschoepft, wurde
        # abgeschnitten. Das Stop-Token bleibt als zusaetzliche Bedingung
        # erhalten, damit kurze Ausgaben ohne Endmarke ebenfalls auffallen.
        "hit_token_limit": (
            generated >= max_tokens
            or ("<|im_end|>" not in raw_text and "<|endoftext|>" not in raw_text)
        ),
        "time_to_first_token_s": ttft_s,
        "inference_total_s": total_s,
        # TTS-Stufe: None, wenn ohne --tts gelaufen oder kein Satzende auftrat.
        "first_sentence": first_sentence,
        "time_to_first_sentence_text_s": t_first_sentence_text,
        "first_sentence_tts_s": first_tts_s,
        # Leitgroesse: ab hier koennte der Lautsprecher zu sprechen beginnen.
        "time_to_first_audio_s": t_first_audio,
        "first_sentence_audio_seconds": first_audio_seconds,
        # Nur berechnen, wenn beide Werte tatsaechlich gemessen wurden.
        "decode_tokens_per_s": (
            (generated - 1) / (total_s - ttft_s)
            if ttft_s is not None and generated > 1 and total_s > ttft_s
            else None
        ),
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--images", type=Path, default=Path.home() / "kiba-bench" / "images")
    parser.add_argument("--hef", type=Path, default=DEFAULT_HEF)
    parser.add_argument("--repeats", type=int, default=5, help="Wiederholungen je Bild")
    parser.add_argument("--warmup", type=int, default=1, help="Verworfene Vorlaeufe je Bild")
    parser.add_argument("--max-tokens", type=int, default=1024,
                        help="wie Cloudpfad; fuer Qwen3-VL max. 768 "
                             "(Kontext 2048, sonst HAILO_INVALID_OPERATION)")
    parser.add_argument("--langs", default="de,en",
                        help="Promptsprachen, komma-separiert: de (Studienprompt), "
                             "en (Kontrollbedingung)")
    parser.add_argument("--temperature", type=float, default=0.1,
                        help="wie Hailo-Referenzanwendung")
    parser.add_argument("--seed", type=int, default=42, help="feste Seed fuer Reproduzierbarkeit")
    parser.add_argument("--tts", action="store_true",
                        help="Piper-Synthese des ersten Satzes mitmessen "
                             "(Zeit bis Sprache ausgegeben werden koennte)")
    parser.add_argument("--out", type=Path, default=Path.home() / "kiba-bench" / "results")
    args = parser.parse_args()

    langs = [x.strip() for x in args.langs.split(",") if x.strip()]
    unknown = [x for x in langs if x not in PROMPTS]
    if unknown:
        print(f"FEHLER: unbekannte Sprache(n): {unknown}. Erlaubt: {sorted(PROMPTS)}",
              file=sys.stderr)
        return 1

    if not args.hef.exists():
        print(f"FEHLER: HEF nicht gefunden: {args.hef}", file=sys.stderr)
        return 1

    images = sorted(p for p in args.images.iterdir() if p.suffix.lower() in IMAGE_SUFFIXES)
    if not images:
        print(f"FEHLER: keine Bilder in {args.images}", file=sys.stderr)
        return 1

    print(f"Bilder:       {len(images)}")
    print(f"Sprachen:     {', '.join(langs)}")
    print(f"Wiederholung: {args.repeats} (+{args.warmup} Warmup)")
    print(f"Laeufe:       {len(images) * len(langs) * args.repeats} gewertet")
    print(f"HEF:          {args.hef.name}")

    tts = None
    if args.tts:
        print("Lade Piper-Stimme ...")
        try:
            tts = TTSStage()
            print(f"    {PIPER_MODEL}, {tts.sample_rate} Hz")
        except Exception as exc:
            print(f"FEHLER: TTS-Stufe nicht ladbar: {type(exc).__name__}: {exc}",
                  file=sys.stderr)
            return 1

    print("Lade Modell auf den Hailo-10H (dauert beim ersten Mal einige Minuten) ...")

    from hailo_platform.genai import VLM, VDevice

    env = collect_environment(args.hef)
    if tts is not None:
        # TTS-Stufe gehoert zur Messkette, also auch zur Reproduktionsangabe.
        env["tts_model"] = PIPER_MODEL
        env["tts_model_sha256"] = tts.model_sha256
        env["tts_sample_rate"] = tts.sample_rate
        env["tts_synthesis_config"] = PIPER_SYNTHESIS
    args.out.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    # Kurzname aus dem HEF, damit Qwen2- und Qwen3-Laeufe nebeneinander liegen.
    modell = args.hef.stem                      # z.B. Qwen3-VL-2B-Instruct
    kurz = modell.split("-")[0].lower() + "vl"  # z.B. qwen3vl
    out_path = args.out / f"edge_{kurz}_{stamp}.jsonl"
    writer = JsonlWriter(out_path) if JsonlWriter is not None else None
    records: list[dict] = []

    t_load = time.perf_counter()
    with VDevice() as vdevice:
        with VLM(vdevice, str(args.hef)) as vlm:
            load_s = time.perf_counter() - t_load
            input_shape = tuple(vlm.input_frame_shape())
            env["model_load_s"] = load_s
            env["input_frame_shape"] = list(input_shape)
            env["input_frame_format_order"] = str(vlm.input_frame_format_order())
            env["input_frame_format_type"] = str(vlm.input_frame_format_type())
            print(f"Modell geladen in {load_s:.1f}s, Eingabeform {input_shape}\n")

            for image_path in images:
                frame, img_meta = load_frame(image_path, input_shape)
                print(f"[{image_path.name}] {img_meta['original_resolution']['width']}"
                      f"x{img_meta['original_resolution']['height']}")

                for lang in langs:
                    prompt_text = PROMPTS[lang]
                    for rep in range(-args.warmup, args.repeats):
                        is_warmup = rep < 0
                        # Kontext leeren, damit jeder Lauf unabhaengig ist.
                        vlm.clear_context()
                        try:
                            result = single_run(vlm, frame, args.max_tokens, prompt_text,
                                                args.seed, args.temperature, tts)
                        except Exception as exc:  # Fehler protokollieren, nicht ersetzen
                            result = {
                                "status": "error",
                                "error_type": type(exc).__name__,
                                "error_message": str(exc),
                            }

                        record = {
                            "image": image_path.name,
                            "prompt_lang": lang,
                            "prompt_sha256": hashlib.sha256(prompt_text.encode()).hexdigest(),
                            "repeat": None if is_warmup else rep + 1,
                            "warmup": is_warmup,
                            "architecture": "edge",
                            "model": modell,
                            "accelerator": "Hailo-10H",
                            "max_generated_tokens": args.max_tokens,
                            "temperature": args.temperature,
                            "seed": args.seed,
                            "tts_enabled": tts is not None,
                            **img_meta,
                            **result,
                        }
                        records.append(record)

                        if writer is not None:
                            # Schreibt JSONL und die lesbare Textdatei.
                            writer.write(record)
                        else:
                            with out_path.open("a", encoding="utf-8") as fh:
                                fh.write(json.dumps(record, ensure_ascii=False) + "\n")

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
                            print(line)
                        else:
                            print(f"  {label}: FEHLER {result['error_type']}: "
                                  f"{result['error_message'][:120]}")
                print()

    env_path = args.out / f"edge_{kurz}_{stamp}_env.json"
    env_path.write_text(json.dumps(env, indent=2, ensure_ascii=False), encoding="utf-8")

    ok = [r for r in records if r["status"] == "ok" and not r["warmup"]]
    failed = [r for r in records if r["status"] == "error" and not r["warmup"]]
    print(f"Fertig. {len(ok)} gueltige Laeufe, {len(failed)} Fehler.")
    print(f"Rohdaten: {out_path}")
    if writer is not None:
        print(f"Antworten: {writer.text_path}")
    print(f"Umgebung: {env_path}")
    if failed:
        print("Hinweis: fehlgeschlagene Laeufe stehen als Fehlereintrag in den Rohdaten.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
