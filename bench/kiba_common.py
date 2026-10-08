#!/usr/bin/env python3
"""
Gemeinsame Messkette der drei KIBA-Architekturvarianten.

Enthaelt alles, was zwischen Cloud-, Edge- und Hybridpfad *identisch* sein
muss, damit die gemessenen Zeiten vergleichbar sind:

  * die beiden Prompts (Studienprompt de, Kontrollbedingung en),
  * die Satzsegmentierung, an der die Sprachausgabe einsetzt,
  * die Piper-Stufe mit denselben Synthesevorgaben wie ``server.py``,
  * das JSONL-Satzformat der Rohdaten.

``run_edge_benchmark.py`` fuehrt aus historischen Gruenden eigene Kopien der
Prompts (Stand 2026-09-01, unveraendert). ``check_prompts.py`` prueft vor jedem
Lauf, dass alle Quellen denselben SHA-256 liefern -- eine stille Divergenz
wuerde den gesamten Vergleich entwerten.
"""

from __future__ import annotations

import hashlib
import json
import platform
import re
import subprocess
import time
from datetime import datetime, timezone
from pathlib import Path

# --------------------------------------------------------------------------
# Prompts -- identisch zu kiba/server/server.py::ANALYSIS_PROMPT
#
# Fassung vom 2026-09-10. Gegenueber der Erstfassung (2026-09-01) in zwei
# Punkten geaendert:
#
# 1. Weg von der Aufzaehlung des Sichtbaren, hin zum Hintergrund. Das Kind
#    haelt den Stift auf einen Gegenstand, den es vor sich sieht -- eine Liste
#    seiner Bestandteile sagt ihm nichts Neues. Gefragt ist, wozu etwas dient,
#    wie es funktioniert, woher es kommt.
# 2. Keine negativen Formulierungen mehr. Die alte Regel 4 ("formuliere die
#    Unsicherheit offen") erzeugte Antworten wie "leider ist das zu unscharf",
#    was fuer ein Kinderspielzeug entmutigend klingt. Der Schutz vor
#    Erfundenem bleibt, ist aber positiv gefasst: nenne, was du sicher
#    erkennst, und lass den Rest weg.
# --------------------------------------------------------------------------

ANALYSIS_PROMPT = """Du bist KIBA, ein Vorlese- und Erklärstift für Kinder. Ein Kind hält dich auf etwas und möchte mehr darüber wissen.

Das Kind sieht das Bild selbst — beschreibe also nicht, was ohnehin vor ihm liegt. Erzähle stattdessen, was man nicht sehen kann: wozu etwas dient, wie es funktioniert, woher es kommt, was daran besonders ist. Verbinde die Dinge zu einer kleinen Geschichte oder nenne etwas Überraschendes, das dazu passt.

Steht Text im Bild, lies ihn vor und erkläre danach ein Wort oder einen Gedanken daraus.

Erzähle von dem, was du sicher erkennst, und bleibe bei der Wahrheit: erfinde keine Namen, Marken, Preise oder Zahlen. Was unklar bleibt, lässt du einfach weg und sprichst über den Rest.

Antworte auf Deutsch in zwei bis drei Sätzen, freundlich und leicht verständlich. Gib nur den gesprochenen Text aus, ohne Überschriften, Aufzählungen oder Emoticons."""

CONTROL_PROMPT_EN = """You are KIBA, a reading and explaining pen for children. A child is holding you up to something and wants to know more about it.

The child can see the picture — so do not describe what is already in front of them. Instead, tell them what cannot be seen: what something is for, how it works, where it comes from, what makes it special. Connect the things into a little story, or mention something surprising that fits.

If there is text in the picture, read it aloud and then explain one word or idea from it.

Talk about what you recognise for certain, and stay truthful: do not invent names, brands, prices or numbers. Whatever stays unclear you simply leave out and talk about the rest.

Answer in two to three sentences, friendly and easy to understand. Give only the spoken text, without headings, bullet points or emoticons."""

PROMPTS = {"de": ANALYSIS_PROMPT, "en": CONTROL_PROMPT_EN}

IMAGE_SUFFIXES = {".jpg", ".jpeg", ".png", ".bmp"}

# --------------------------------------------------------------------------
# Piper -- identische Parametrisierung zu server.py::tts_pcm
# --------------------------------------------------------------------------

PIPER_MODEL = "de_DE-thorsten-medium"
PIPER_SYNTHESIS = {"length_scale": 0.9, "noise_scale": 0.75, "noise_w_scale": 0.9}

# Satzgrenze im laufenden Tokenstrom.
#
# ``server.py`` sucht ``[.!?]\\s`` und braucht damit ein nachfolgendes
# Leerzeichen; hier ist zusaetzlich das Stringende zugelassen, sonst wuerde der
# letzte Satz eines Chunks je nach Tokenisierung erst eine Runde spaeter
# erkannt. Die Edge-Messung vom 2026-09-01 verwendet bereits diese Variante --
# fuer die Vergleichbarkeit gilt sie in allen drei Pfaden.
_SENTENCE_END = re.compile(r"[.!?](\s|$)")


def split_sentences(text: str) -> list[str]:
    """Satzgrenzen an . ! ? -- identisch zu server.py::split_sentences."""
    parts = re.split(r"(?<=[.!?])\s+", text.strip())
    return [p for p in parts if p.strip()]


def find_first_sentence(pending: str) -> str | None:
    """Erster vollstaendiger Satz im Puffer, sonst None.

    Genau die Bedingung, unter der die Serverpipeline die Synthese startet.
    """
    match = _SENTENCE_END.search(pending)
    if not match:
        return None
    candidate = pending[: match.end()].strip()
    return candidate or None


class TTSStage:
    """Piper-Synthese, identisch parametrisiert zur Serverpipeline.

    Nutzt ``synthesize_fixed`` aus ``pronunciation.py``, damit dieselben
    Phonemkorrekturen greifen wie im Cloudpfad. Ohne diese Stufe waere die
    gemessene Zeit bis zur Sprachausgabe nicht mit ``server.py`` vergleichbar.
    """

    def __init__(self, model_dir: Path, model_name: str = PIPER_MODEL) -> None:
        from piper import PiperVoice
        from piper.config import SynthesisConfig

        from pronunciation import fix_pronunciation, synthesize_fixed

        model_path = Path(model_dir) / f"{model_name}.onnx"
        self.voice = PiperVoice.load(str(model_path), config_path=str(model_path) + ".json")
        self.config = SynthesisConfig(**PIPER_SYNTHESIS)
        self._fix = fix_pronunciation
        self._synth = synthesize_fixed
        self.model_name = model_name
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

    def env(self) -> dict:
        """Reproduktionsangaben der TTS-Stufe."""
        return {
            "tts_model": self.model_name,
            "tts_model_sha256": self.model_sha256,
            "tts_sample_rate": self.sample_rate,
            "tts_synthesis_config": PIPER_SYNTHESIS,
        }


class OverlappedTTS:
    """Zustand der ueberlappten Synthese waehrend eines Laufs.

    Der Server vertont den ersten Satz, sobald er im Tokenstrom vollstaendig
    ist, waehrend das Modell noch weiterschreibt. Diese Klasse bildet genau
    diesen Moment ab und liefert die Zeitmarken dafuer.
    """

    def __init__(self, tts: TTSStage | None, t_start: float) -> None:
        self._tts = tts
        self._t_start = t_start
        self._pending = ""
        self.first_sentence: str | None = None
        self.t_first_sentence_text: float | None = None
        self.t_first_audio: float | None = None
        self.tts_seconds: float | None = None
        self.audio_seconds: float | None = None

    def feed(self, chunk: str) -> None:
        """Ein Textstueck aus dem Stream. Loest die Synthese ggf. aus."""
        if self._tts is None or self.first_sentence is not None:
            return
        self._pending += chunk
        candidate = find_first_sentence(self._pending)
        if candidate is None:
            return
        self.t_first_sentence_text = time.perf_counter() - self._t_start
        self.first_sentence = candidate
        t0 = time.perf_counter()
        pcm = self._tts.synthesize(candidate)
        self.tts_seconds = time.perf_counter() - t0
        self.t_first_audio = time.perf_counter() - self._t_start
        self.audio_seconds = self._tts.audio_seconds(pcm)

    def record(self) -> dict:
        return {
            "first_sentence": self.first_sentence,
            "time_to_first_sentence_text_s": self.t_first_sentence_text,
            "first_sentence_tts_s": self.tts_seconds,
            # Leitgroesse: ab hier koennte der Lautsprecher zu sprechen beginnen.
            "time_to_first_audio_s": self.t_first_audio,
            "first_sentence_audio_seconds": self.audio_seconds,
        }


# --------------------------------------------------------------------------
# Hilfsfunktionen
# --------------------------------------------------------------------------


def sha256_file(path: Path, chunk: int = 1 << 20) -> str:
    h = hashlib.sha256()
    with Path(path).open("rb") as fh:
        for block in iter(lambda: fh.read(chunk), b""):
            h.update(block)
    return h.hexdigest()


def sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()


def capture(cmd: list[str]) -> str | None:
    """Kommandoausgabe oder None, wenn das Kommando nicht verfuegbar ist."""
    try:
        out = subprocess.run(cmd, capture_output=True, text=True, timeout=30)
        return out.stdout.strip() or None
    except (OSError, subprocess.SubprocessError):
        return None


def base_environment() -> dict:
    """Reproduktionskontext, den alle drei Pfade gemeinsam haben."""
    return {
        "timestamp_utc": datetime.now(timezone.utc).isoformat(),
        "hostname": platform.node(),
        "kernel": platform.release(),
        "machine": platform.machine(),
        "python_version": platform.python_version(),
        "prompt_sha256": {lang: sha256_text(text) for lang, text in PROMPTS.items()},
    }


def image_meta(path: Path) -> dict:
    """Identitaet der Bilddatei. Ohne diese Angaben ist kein Lauf nachvollziehbar."""
    from PIL import Image

    with Image.open(path) as img:
        width, height = img.size
    return {
        "original_resolution": {"width": width, "height": height},
        "file_sha256": sha256_file(path),
        "file_bytes": path.stat().st_size,
    }


def collect_images(directory: Path) -> list[Path]:
    return sorted(p for p in Path(directory).iterdir() if p.suffix.lower() in IMAGE_SUFFIXES)


class JsonlWriter:
    """Schreibt jeden Lauf sofort auf Platte.

    Bewusst kein Sammeln im Speicher: bricht ein Lauf nach zwei Stunden ab,
    sind die bis dahin gemessenen Werte trotzdem vorhanden.

    Neben der JSONL entsteht eine ``*_antworten.txt`` mit denselben Antworten
    in lesbarer Form. Die JSONL ist das Archiv -- 33 Felder je Lauf, maschinell
    auswertbar, aber unlesbar. Wer waehrend eines Laufs sehen will, *was* das
    Modell antwortet, soll dafuer keinen JSON-Parser bemuehen muessen.
    Beide Dateien werden aus demselben Datensatz geschrieben; die Textdatei
    ist eine Ansicht, keine zweite Quelle.
    """

    def __init__(self, path: Path) -> None:
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.text_path = self.path.with_name(self.path.stem + "_antworten.txt")
        # Name, der im Kopf der Textdatei steht. Getrennt von self.path, damit
        # make_answers.py den Originalnamen eintragen kann, obwohl es zum
        # Schreiben eine Wegwerfdatei benutzt.
        self.source_name = self.path.name
        self.records: list[dict] = []
        self._text_header_written = False

    def write(self, record: dict) -> None:
        self.records.append(record)
        with self.path.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(record, ensure_ascii=False) + "\n")
        self._write_text(record)

    def _write_text(self, record: dict) -> None:
        """Einen Lauf lesbar anhaengen."""
        with self.text_path.open("a", encoding="utf-8") as fh:
            if not self._text_header_written:
                fh.write(f"Antworttexte: {self.source_name}\n")
                fh.write(f"Architektur : {record.get('architecture')}\n")
                fh.write(f"Modell      : {record.get('model')}\n")
                fh.write("=" * 78 + "\n")
                self._text_header_written = True

            label = "warmup" if record.get("warmup") else f"rep {record.get('repeat')}"
            fh.write(f"\n[{record.get('image')}] {record.get('prompt_lang')} {label}\n")

            if record.get("status") != "ok":
                # Fehler gehoeren in die Textdatei genauso wie Antworten --
                # sonst entsteht der Eindruck, ein Lauf haette nichts geliefert,
                # wo er in Wahrheit abgebrochen ist.
                fh.write(f"  FEHLER {record.get('error_type')}: "
                         f"{record.get('error_message')}\n")
                return

            meta = []
            if record.get("generated_tokens") is not None:
                meta.append(f"{record['generated_tokens']} tok")
            if record.get("inference_total_s") is not None:
                meta.append(f"{record['inference_total_s']:.2f} s")
            if record.get("time_to_first_audio_s") is not None:
                meta.append(f"Audio {record['time_to_first_audio_s']:.2f} s")
            if record.get("cost_usd") is not None:
                meta.append(f"${record['cost_usd']:.4f}")
            if record.get("hit_token_limit"):
                meta.append("TOKEN-LIMIT")
            if meta:
                fh.write("  " + "  ·  ".join(meta) + "\n")

            text = (record.get("response_text") or "").strip()
            fh.write(_indent_wrap(text) if text else "  (leere Antwort)\n")


def _indent_wrap(text: str, width: int = 76, indent: str = "  ") -> str:
    """Zeilenumbruch an Wortgrenzen. Absaetze des Modells bleiben erhalten."""
    out = []
    for paragraph in text.split("\n"):
        if not paragraph.strip():
            out.append("")
            continue
        line = indent
        for word in paragraph.split():
            if len(line) + len(word) + 1 > width and line != indent:
                out.append(line)
                line = indent + word
            else:
                line += ("" if line == indent else " ") + word
        out.append(line)
    return "\n".join(out) + "\n"


def write_env(path: Path, env: dict) -> None:
    Path(path).write_text(json.dumps(env, indent=2, ensure_ascii=False), encoding="utf-8")


def response_record(text: str, raw: str | None = None) -> dict:
    """Antwortfelder in der Form, die summarize.py erwartet."""
    return {
        "response_text": text,
        "response_text_raw": raw if raw is not None else text,
        "response_sha256": sha256_text(text),
        "response_chars": len(text),
    }
