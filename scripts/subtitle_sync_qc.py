#!/usr/bin/env python3
"""Offline Hindi speech verification and ASR-aligned subtitle timing correction.

Uses faster-whisper locally on the GitHub runner. Audio is not sent to a hosted
speech API. Successful runs can write corrected word timings into Remotion props
so subtitles follow recognized speech rather than proportional estimates.
"""
import argparse
import copy
import json
import os
import subprocess
import unicodedata
from pathlib import Path


def normalize(text):
    text = unicodedata.normalize("NFKC", str(text or "")).lower()
    # Preserve Devanagari combining marks (matras/viramas). Python regex \w
    # excludes some marks, which would destroy Hindi words during comparison.
    return "".join(
        char for char in text
        if char.isalnum() or unicodedata.category(char).startswith("M")
    )


def tokens(text):
    return [value for part in str(text or "").split()
            if (value := normalize(part))]


def edit_distance(left, right):
    previous = list(range(len(right) + 1))
    for i, a in enumerate(left, 1):
        current = [i]
        for j, b in enumerate(right, 1):
            current.append(min(
                current[-1] + 1,
                previous[j] + 1,
                previous[j - 1] + (a != b),
            ))
        previous = current
    return previous[-1]


def token_similarity(left, right):
    if left == right:
        return 1.0
    if not left or not right:
        return 0.0
    return max(0.0, 1.0 - edit_distance(list(left), list(right)) /
               max(len(left), len(right)))


def token_match_threshold(left, right):
    # Short Hindi particles often differ by one matra in ASR output.
    return 0.50 if min(len(left), len(right)) <= 2 else 0.72


def align_tokens(reference, hypothesis):
    """Fuzzy sequence alignment; returns score and accepted ref->hyp pairs."""
    n, m = len(reference), len(hypothesis)
    costs = [[0.0] * (m + 1) for _ in range(n + 1)]
    steps = [[None] * (m + 1) for _ in range(n + 1)]
    for i in range(1, n + 1):
        costs[i][0], steps[i][0] = float(i), "delete"
    for j in range(1, m + 1):
        costs[0][j], steps[0][j] = float(j), "insert"

    for i in range(1, n + 1):
        for j in range(1, m + 1):
            similarity = token_similarity(reference[i - 1], hypothesis[j - 1])
            threshold = token_match_threshold(reference[i - 1], hypothesis[j - 1])
            accepted = similarity >= threshold
            substitution_cost = 1.0 - similarity if accepted else 1.0
            choices = [
                (costs[i - 1][j] + 1.0, "delete", 0),
                (costs[i][j - 1] + 1.0, "insert", 1),
                (costs[i - 1][j - 1] + substitution_cost,
                 "match" if accepted else "substitute", 2),
            ]
            cost, operation, _ = min(choices, key=lambda item: (item[0], -item[2]))
            costs[i][j], steps[i][j] = cost, operation

    pairs = []
    i, j = n, m
    while i or j:
        operation = steps[i][j]
        if operation in ("match", "substitute"):
            if operation == "match":
                pairs.append((i - 1, j - 1))
            i -= 1
            j -= 1
        elif operation == "delete":
            i -= 1
        elif operation == "insert":
            j -= 1
        else:
            break
    pairs.reverse()
    score = max(0.0, 1.0 - costs[n][m] / max(1, n))
    return score, pairs


def validate_caption_timing(caption_words, duration):
    if not isinstance(caption_words, list) or not caption_words:
        return False
    previous_end = 0.0
    for word in caption_words:
        try:
            start, end = float(word["start"]), float(word["end"])
        except (KeyError, TypeError, ValueError):
            return False
        if (start < 0 or end <= start or start + 0.02 < previous_end
                or end > duration + 0.75):
            return False
        previous_end = end
    return True


def retime_captions(caption_words, recognized_words, matched_pairs, duration):
    """Use ASR word boundaries for matches and interpolate only unmatched gaps."""
    corrected = copy.deepcopy(caption_words)
    anchors = sorted(matched_pairs)
    if not anchors:
        return corrected, False

    # Exact/fuzzy ASR matches become timing anchors.
    for caption_index, recognized_index in anchors:
        recognized = recognized_words[recognized_index]
        corrected[caption_index]["start"] = round(float(recognized["start"]), 3)
        corrected[caption_index]["end"] = round(float(recognized["end"]), 3)

    # Fill unmatched caption words between adjacent ASR anchors. Weights retain
    # a natural per-word rhythm while anchoring both ends to real speech.
    boundaries = [(-1, None)] + anchors + [(len(corrected), None)]
    for position in range(len(boundaries) - 1):
        left_index, left_recognized = boundaries[position]
        right_index, right_recognized = boundaries[position + 1]
        first_missing = left_index + 1
        last_missing = right_index
        if first_missing >= last_missing:
            continue

        left_time = (
            float(recognized_words[left_recognized]["end"])
            if left_recognized is not None else 0.0
        )
        right_time = (
            float(recognized_words[right_recognized]["start"])
            if right_recognized is not None else duration
        )
        gap = max(0.0, right_time - left_time)
        missing = list(range(first_missing, last_missing))
        weights = [
            max(1, len(normalize(corrected[index].get("word"))))
            for index in missing
        ]
        total_weight = float(sum(weights))
        cursor = left_time
        for index, weight in zip(missing, weights):
            span = gap * weight / total_weight if total_weight else 0.0
            corrected[index]["start"] = round(cursor, 3)
            corrected[index]["end"] = round(cursor + span, 3)
            cursor += span

    # Whisper can emit overlapping or near-zero word intervals, especially
    # around short Hindi particles. Preserve chronological order and guarantee
    # a small readable interval without allowing the final word past the clip.
    previous_end = 0.0
    minimum_span = 0.025
    for index, word in enumerate(corrected):
        start = max(0.0, float(word["start"]), previous_end)
        end = max(float(word["end"]), start + minimum_span)
        if end > duration:
            end = duration
            start = min(start, max(0.0, end - minimum_span))
        if start < previous_end:
            start = previous_end
            end = max(end, start + minimum_span)
        word["start"], word["end"] = round(start, 3), round(end, 3)
        previous_end = end

    return corrected, validate_caption_timing(corrected, duration)


def compare_scene(expected, caption_words, recognized_words, duration):
    reference = tokens(expected)
    hypothesis = [normalize(item.get("word")) for item in recognized_words
                  if normalize(item.get("word"))]
    transcript_score, _ = align_tokens(reference, hypothesis)

    caption_tokens = [normalize(item.get("word")) for item in caption_words or []]
    caption_score, matched_pairs = align_tokens(caption_tokens, hypothesis)
    coverage = len(matched_pairs) / max(1, len(caption_tokens))

    original_timing_valid = validate_caption_timing(caption_words, duration)
    original_deltas = []
    if original_timing_valid:
        for caption_index, recognized_index in matched_pairs:
            try:
                original_deltas.append(abs(
                    float(caption_words[caption_index]["start"])
                    - float(recognized_words[recognized_index]["start"])
                ))
            except (KeyError, TypeError, ValueError):
                pass

    corrected, corrected_timing_valid = (caption_words, False)
    if original_timing_valid and coverage >= 0.65:
        corrected, corrected_timing_valid = retime_captions(
            caption_words, recognized_words, matched_pairs, duration
        )

    mean_original_drift = (
        sum(original_deltas) / len(original_deltas) if original_deltas else None
    )
    mean_corrected_drift = 0.0 if matched_pairs and corrected_timing_valid else None
    ok = (
        transcript_score >= 0.55
        and coverage >= 0.65
        and original_timing_valid
        and corrected_timing_valid
    )
    return {
        "expectedWords": len(reference),
        "recognizedWords": len(hypothesis),
        "expectedPreview": reference[:12],
        "recognizedPreview": hypothesis[:12],
        "transcriptMatch": round(transcript_score, 3),
        "captionTimingValidBeforeCorrection": original_timing_valid,
        "captionTimingValid": corrected_timing_valid,
        "captionWordCoverage": round(coverage, 3),
        "meanCaptionDriftBeforeCorrectionSeconds": (
            round(mean_original_drift, 3) if mean_original_drift is not None else None
        ),
        "meanCaptionDriftAfterCorrectionSeconds": (
            round(mean_corrected_drift, 3)
            if mean_corrected_drift is not None else None
        ),
        "timingCorrectionApplied": bool(ok and matched_pairs),
        "ok": ok,
        "_correctedWords": corrected if ok else None,
    }


def inspect(props_path, audio_dir, prefix, report_path, model_name=None,
            transcriber=None, voice_report_path=None, corrected_props_path=None):
    props_file = Path(props_path)
    props = json.loads(props_file.read_text(encoding="utf-8"))
    scenes = props.get("scenes")
    if not isinstance(scenes, list) or not scenes:
        raise ValueError(f"{props_path}: no scenes to verify")

    voice_engines = {}
    if voice_report_path:
        voice_report = json.loads(Path(voice_report_path).read_text(encoding="utf-8"))
        voice_engines = {
            item.get("file"): item.get("engine", "unknown")
            for item in voice_report.get("chunks", [])
            if isinstance(item, dict) and item.get("file")
        }

    retry_transcriber = None
    if transcriber is None:
        from faster_whisper import WhisperModel
        model_name = model_name or os.getenv("WHISPER_MODEL", "small")
        model = WhisperModel(model_name, device="cpu", compute_type="int8")

        def run_asr(path, *, vad_filter, beam_size):
            segments, _ = model.transcribe(
                str(path), language="hi", beam_size=beam_size,
                word_timestamps=True, vad_filter=vad_filter,
                condition_on_previous_text=False,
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

        def transcriber(path):
            return run_asr(path, vad_filter=True, beam_size=3)

        # VAD can discard quiet or tightly connected Hindi speech. Retry weak
        # scenes without VAD and with a stronger beam before blocking the asset.
        def retry_transcriber(path):
            return run_asr(path, vad_filter=False, beam_size=5)

    results = []
    for index, scene in enumerate(scenes, 1):
        audio_name = f"{prefix}{index}.mp3"
        audio = Path(audio_dir) / audio_name
        narration = scene.get("narration_chunk") or ""
        engine = voice_engines.get(audio_name, "not-reported")
        if voice_report_path and audio_name not in voice_engines:
            results.append({"scene": index, "ok": False,
                            "error": f"voice report missing {audio_name}"})
            continue
        if engine == "silent_placeholder":
            results.append({"scene": index, "ok": False,
                            "error": "silent placeholder narration is not allowed"})
            continue
        if not audio.is_file() or audio.stat().st_size == 0:
            results.append({"scene": index, "ok": False,
                            "error": f"missing narration audio: {audio_name}"})
            continue
        if not narration.strip():
            results.append({"scene": index, "ok": False,
                            "error": "empty narration text"})
            continue

        try:
            probe = subprocess.run(
                ["ffprobe", "-v", "error", "-show_entries", "format=duration",
                 "-of", "default=noprint_wrappers=1:nokey=1", str(audio)],
                check=True, capture_output=True, text=True,
            )
            duration = float(probe.stdout.strip())
            recognized = transcriber(audio)
            result = compare_scene(
                narration, scene.get("words") or [], recognized, duration
            )
            retry_attempted = False
            retry_selected = False
            retry_diagnostics = None
            if retry_transcriber and (
                not result["ok"] or result["transcriptMatch"] < 0.68
                or result["captionWordCoverage"] < 0.70
            ):
                retry_attempted = True
                retry_words = retry_transcriber(audio)
                retry_result = compare_scene(
                    narration, scene.get("words") or [], retry_words, duration
                )
                initial_score = (
                    result["transcriptMatch"] * 0.6
                    + result["captionWordCoverage"] * 0.4
                )
                retry_score = (
                    retry_result["transcriptMatch"] * 0.6
                    + retry_result["captionWordCoverage"] * 0.4
                )
                retry_diagnostics = {
                    "transcriptMatch": retry_result["transcriptMatch"],
                    "captionWordCoverage": retry_result["captionWordCoverage"],
                    "recognizedWords": retry_result["recognizedWords"],
                    "recognizedPreview": retry_result["recognizedPreview"],
                    "ok": retry_result["ok"],
                    "weightedScore": round(retry_score, 3),
                    "initialWeightedScore": round(initial_score, 3),
                }
                if retry_result["ok"] or retry_score > initial_score:
                    recognized, result = retry_words, retry_result
                    retry_selected = True
            corrected_words = result.pop("_correctedWords", None)
            if result["ok"] and corrected_words is not None:
                scene["words"] = corrected_words
            result.update({
                "scene": index,
                "audio": audio_name,
                "voiceEngine": engine,
                "audioDurationSeconds": round(duration, 3),
                "asrRetryAttempted": retry_attempted,
                "asrRetrySelected": retry_selected,
                "asrRetryDiagnostics": retry_diagnostics,
            })
            results.append(result)
        except Exception as exc:
            results.append({"scene": index, "ok": False,
                            "error": f"transcription failed: {exc}"})

    report = {
        "status": "passed" if results and all(item.get("ok") for item in results) else "blocked",
        "engine": "faster-whisper-local",
        "model": model_name or os.getenv("WHISPER_MODEL", "small"),
        "language": "hi",
        "props": str(props_path),
        "scenesChecked": len(results),
        "failedScenes": [item["scene"] for item in results if not item.get("ok")],
        "results": results,
        "correctedPropsWritten": bool(report_path and corrected_props_path
                                      and results and all(item.get("ok") for item in results)),
        "privacy": "audio transcribed locally on the GitHub runner; no hosted speech API",
    }
    destination = Path(report_path)
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_text(json.dumps(report, ensure_ascii=False, indent=2),
                           encoding="utf-8")
    print(json.dumps(report, ensure_ascii=False, indent=2))

    if report["status"] != "passed":
        raise SystemExit(1)

    if corrected_props_path:
        corrected_destination = Path(corrected_props_path)
        corrected_destination.parent.mkdir(parents=True, exist_ok=True)
        temporary = corrected_destination.with_suffix(corrected_destination.suffix + ".tmp")
        temporary.write_text(json.dumps(props, ensure_ascii=False, indent=2),
                              encoding="utf-8")
        temporary.replace(corrected_destination)
    return report


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--props", required=True)
    parser.add_argument("--audio-dir", default="public/audio")
    parser.add_argument("--prefix", required=True)
    parser.add_argument("--report", required=True)
    parser.add_argument("--model", default=os.getenv("WHISPER_MODEL", "small"))
    parser.add_argument("--voice-report")
    parser.add_argument("--corrected-props")
    args = parser.parse_args()
    inspect(
        args.props, args.audio_dir, args.prefix, args.report, args.model,
        voice_report_path=args.voice_report,
        corrected_props_path=args.corrected_props,
    )


if __name__ == "__main__":
    main()
