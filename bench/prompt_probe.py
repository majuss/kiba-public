"""Promptlaenge vs. Ausgabequalitaet auf dem Hailo-10H (Qwen2-VL-2B INT4).

Belegt den Befund aus Kapitel 6: das HEF kollabiert nicht zufaellig, sondern
ab einer Schwelle der Instruktionslaenge -- auf Deutsch sofort, auf Englisch
nach etwa 120 Zeichen. Ergebnis als JSONL, damit es zitierfaehig bleibt.
"""
import sys, json, time
sys.path.insert(0, "/home/majuss/kiba-bench")
import numpy as np
from PIL import Image
from hailo_platform import VDevice
from hailo_platform.genai import VLM
from kiba_common import ANALYSIS_PROMPT, CONTROL_PROMPT_EN, sha256_text

HEF = "/home/majuss/kiba-bench/models/Qwen2-VL-2B-Instruct.hef"
IMG = "/home/majuss/kiba-bench/images/img13_text_einfach_.jpg"
OUT = "/home/majuss/kiba-bench/results/promptlaenge.jsonl"

STUFEN = [
    ("de", "kurz",   "Beschreibe das Bild in einem Satz."),
    ("de", "mittel", "Du bist ein freundlicher Vorlesestift. Schau dir das Bild an und erzaehle in zwei Saetzen, was daran interessant ist."),
    ("de", "studie", ANALYSIS_PROMPT),
    ("en", "kurz",   "Describe this image in one sentence."),
    ("en", "mittel", "You are a friendly assistant for children. Look at the picture and explain in two sentences what is interesting about it."),
    ("en", "studie", CONTROL_PROMPT_EN),
]

with VDevice() as vd:
    with VLM(vd, HEF) as vlm:
        h, w = tuple(vlm.input_frame_shape())[:2]
        with Image.open(IMG) as im:
            frame = np.array(im.convert("RGB").resize((w, h), Image.Resampling.LANCZOS), dtype=np.uint8)
        with open(OUT, "w", encoding="utf-8") as fh:
            for lang, stufe, prompt in STUFEN:
                msgs = [{"role": "system", "content": [{"type": "text", "text": "You are a helpful assistant that analyzes images."}]},
                        {"role": "user", "content": [{"type": "image"}, {"type": "text", "text": prompt}]}]
                toks, t0 = [], time.perf_counter()
                # Greedy: schliesst Sampling als Ursache aus.
                with vlm.generate(msgs, [frame], max_generated_tokens=120, do_sample=False) as st:
                    for t in st:
                        toks.append(t)
                txt = "".join(toks).split("<|im_end|>")[0].strip()
                rec = {
                    "prompt_lang": lang, "stufe": stufe,
                    "prompt_chars": len(prompt), "prompt_sha256": sha256_text(prompt),
                    "do_sample": False, "generated_tokens": len(toks),
                    "inference_total_s": round(time.perf_counter() - t0, 3),
                    "response_text": txt,
                }
                fh.write(json.dumps(rec, ensure_ascii=False) + "\n")
                print(f"### {lang}/{stufe} ({len(prompt)} Zeichen)\n{txt[:230]}\n", flush=True)
print("geschrieben:", OUT)
