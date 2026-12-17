#!/usr/bin/env python3
"""Offline Whisper verification of Hindi narration and burned-in subtitle timings.

Uses faster-whisper locally on the GitHub runner. No audio is sent to a hosted
speech API. A report is written for both Long and Shorts; any missing audio,
weak transcript match, or subtitle drift fails closed.
"""
import argparse
import json
import os
import re
import unicodedata
from pathlib import Path


def normalize(text):
    text = unicodedata.normalize("NFKC", str(text or "")).lower()
    # Python regex \w excludes Unicode combining marks (Mn/Mc/Me), which
    # are essential in Devanagari. Preserve letters, digits, and all marks;
    # discard punctuation, symbols, and whitespace.
    text = "".join(
        char for char in text
        if char.isalnum() or unicodedata.category(char).startswith("M")
    )
    return text


def tokens(text):
    return [normalize(part) for part in str(text or "").split() if normalize(part)]


def edit_distance(a, b):
    previous = list(range(len(b) + 1))
    for i, left in enumerate(a, 1):
        current = [i]
        for j, right in enumerate(b, 1):
            current.append(min(current[-1] + 1, previous[j] + 1,
                               previous[j - 1] + (left != right)))
        previous = current
    return previous[-1]


def compare_scene(expected, caption_words, recognized_words, duration):
    reference = tokens(expected)
    hypothesis = [normalize(item["word"]) for item in recognized_words
                  if normalize(item.get("word"))]
    errors = edit_distance(reference, hypothesis)
    wer = errors / max(1, len(reference))
    transcript_score = max(0.0, 1.0 - wer)

    valid_timing = bool(caption_words)
    previous_end = 0.0
    for word in caption_words:
        try:
            start, end = float(word["start"]), float(word["end"])
        except (KeyError, TypeError, ValueError):
            valid_timing = False
            break
        if start < 0 or end <= start or start + 0.02 < previous_end or end > duration + 0.75:
            valid_timing = False
            break
        previous_end = end

    # Align exact normalized words in order. Repeated words are handled
    # conservatively by the monotonic greedy scan.
    aligned_deltas = []
    cursor = 0
    for caption in caption_words or []:
        target = normalize(caption.get("word"))
        if not target:
            continue
        found = None
        for idx in range(cursor, len(recognized_words)):
            if normalize(recognized_words[idx].get("word")) == target:
                found = idx
                break
        if found is not None:
            try:
                aligned_deltas.append(abs(float(caption["start"]) -
                                          float(recognized_words[found]["start"])))
            except (KeyError, TypeError, ValueError):
                pass
            cursor = found + 1

    caption_coverage = len(aligned_deltas) / max(1, len(caption_words or []))
    mean_drift = (sum(aligned_deltas) / len(aligned_deltas)
                  if aligned_deltas else None)
    return {
        "expectedWords": len(reference),
        "recognizedWords": len(hypothesis),
        "expectedPreview": reference[:12],
        "recognizedPreview": hypothesis[:12],
        "expectedTokens": reference,
        "recognizedTokens": hypothesis,
        "transcriptMatch": round(transcript_score, 3),
        "wer": round(wer, 3),
        "captionTimingValid": valid_timing,
        "captionWordCoverage": round(caption_coverage, 3),
        "meanCaptionDriftSeconds": round(mean_drift, 3) if mean_drift is not None else None,
        "ok": (transcript_score >= 0.55 and valid_timing
               and caption_coverage >= 0.55 and mean_drift is not None
               and mean_drift <= 1.25),
    }


def inspect(props_path, audio_dir, prefix, report_path, model_name=None,
            transcriber=None):
    props = json.loads(Path(props_path).read_text(encoding="utf-8"))
    scenes = props.get("scenes")
    if not isinstance(scenes, list) or not scenes:
        raise ValueError(f"{props_path}: no scenes to verify")
    if transcriber is None:
        from faster_whisper import WhisperModel
        model_name = model_name or os.getenv("WHISPER_MODEL", "small")
        model = WhisperModel(model_name, device="cpu", compute_type="int8")
        def transcriber(path):
            segments, _ = model.transcribe(
                str(path), language="hi", beam_size=3,
                word_timestamps=True, vad_filter=True,
            )
            output = []
            for segment in segments:
                for word in segment.words or []:
                    output.append({
                        "word": word.word.strip(),
                        "start": float(word.start),
                        "end": float(word.end),
                    })
            return output

    results = []
    for index, scene in enumerate(scenes, 1):
        audio = Path(audio_dir) / f"{prefix}{index}.mp3"
        narration = scene.get("narration_chunk") or ""
        if not audio.is_file() or audio.stat().st_size == 0:
            results.append({"scene": index, "ok": False,
                            "error": f"missing narration audio: {audio.name}"})
            continue
        if not narration.strip():
            results.append({"scene": index, "ok": False,
                            "error": "empty narration text"})
            continue
        try:
            import subprocess
            probe = subprocess.run(
                ["ffprobe", "-v", "error", "-show_entries", "format=duration",
                 "-of", "default=noprint_wrappers=1:nokey=1", str(audio)],
                check=True, capture_output=True, text=True,
            )
            duration = float(probe.stdout.strip())
            recognized = transcriber(audio)
            result = compare_scene(narration, scene.get("words") or [],
                                   recognized, duration)
            result.update({"scene": index, "audio": audio.name,
                           "audioDurationSeconds": round(duration, 3)})
            results.append(result)
        except Exception as exc:
            results.append({"scene": index, "ok": False,
                            "error": f"transcription failed: {exc}"})

    report = {
        "status": "passed" if results and all(item.get("ok") for item in results) else "blocked",
        "engine": "faster-whisper-local",
        "model": model_name or os.getenv("WHISPER_MODEL", "base"),
        "language": "hi",
        "props": str(props_path),
        "scenesChecked": len(results),
        "failedScenes": [item["scene"] for item in results if not item.get("ok")],
        "results": results,
        "privacy": "audio transcribed locally on the GitHub runner; no hosted speech API",
    }
    destination = Path(report_path)
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_text(json.dumps(report, ensure_ascii=False, indent=2),
                           encoding="utf-8")
    print(json.dumps(report, ensure_ascii=False, indent=2))
    if report["status"] != "passed":
        raise SystemExit(1)
    return report


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--props", required=True)
    parser.add_argument("--audio-dir", default="public/audio")
    parser.add_argument("--prefix", required=True)
    parser.add_argument("--report", required=True)
    parser.add_argument("--model", default=os.getenv("WHISPER_MODEL", "base"))
    args = parser.parse_args()
    inspect(args.props, args.audio_dir, args.prefix, args.report, args.model)


if __name__ == "__main__":
    main()
