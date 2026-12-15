#!/usr/bin/env python3
"""Rebuild long-form Hindi narration while proportionally retiming cached visuals."""
import json
import math
import os
import re
import subprocess
from pathlib import Path

# This workflow executes the file directly (python scripts/recover_long_narration.py),
# so Python places the scripts/ directory—not the repository root—on sys.path.
from gemini_tts import generate_gemini_audio

STORY = Path(os.environ.get("RECOVERY_STORY_FILE", "data/replay_stories/manual_dispatch_payload_48243358030.json"))
PROPS = Path("public/props.json")
OUT = Path("out")
AUDIO = Path("public/audio")


def word_count(text):
    return len(re.findall(r"\S+", str(text or "").strip()))


def duration(path):
    result = subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration",
         "-of", "default=noprint_wrappers=1:nokey=1", str(path)],
        check=True, capture_output=True, text=True,
    )
    return float(result.stdout.strip())


def scale_timing_fields(items, scale, start_key, end_key, duration_key):
    """Keep cached visual beats aligned proportionally with the new narration."""
    for item in items or []:
        start = item.get(start_key)
        end = item.get(end_key)
        if isinstance(start, (int, float)) and isinstance(end, (int, float)) and end > start:
            new_start = round(float(start) * scale, 3)
            new_end = round(float(end) * scale, 3)
            item[start_key] = new_start
            item[end_key] = new_end
            if duration_key:
                item[duration_key] = round(new_end - new_start, 3)


def estimate_runtime_window(pilot_seconds, pilot_words, total_words, margin=0.25):
    """Project total narration runtime from one completed scene, with a wide safety band."""
    try:
        seconds = float(pilot_seconds)
        scene_words = int(pilot_words)
        words = int(total_words)
        tolerance = float(margin)
    except (TypeError, ValueError):
        raise ValueError("Pilot runtime inputs must be numeric.")
    if not math.isfinite(seconds) or seconds <= 0 or scene_words <= 0 or words < scene_words:
        raise ValueError("Pilot runtime inputs must be positive and internally consistent.")
    if not 0 <= tolerance < 1:
        raise ValueError("Runtime projection margin must be between 0 and 1.")
    projected = seconds / scene_words * words
    return {
        "projected_seconds": projected,
        "minimum_seconds": projected * (1 - tolerance),
        "maximum_seconds": projected * (1 + tolerance),
    }


def require_runtime_window(window, minimum=360.0, maximum=597.9):
    """Reject only when even the broad pilot estimate cannot fit the final composition."""
    if window["maximum_seconds"] < minimum or window["minimum_seconds"] > maximum:
        raise SystemExit(
            "Pilot narration runtime is incompatible with the 6-10 minute target: "
            f"projected {window['projected_seconds']:.1f}s "
            f"(plausible {window['minimum_seconds']:.1f}-{window['maximum_seconds']:.1f}s). "
            "Stopping before generating the remaining five Gemini segments."
        )


def validate_recovery_inputs(payload, props):
    """Validate every deterministic story/visual condition before paid TTS calls."""
    if not isinstance(payload, dict):
        raise SystemExit("Story gate failed: payload must be a JSON object.")
    long_video = payload.get("long_video")
    source_scenes = long_video.get("scenes") if isinstance(long_video, dict) else None
    if not isinstance(source_scenes, list):
        raise SystemExit("Story gate failed: long_video.scenes must be a list.")
    if len(source_scenes) != 6:
        raise SystemExit(f"Story gate failed: scenes={len(source_scenes)}; expected exactly 6.")
    narrations = []
    for index, scene in enumerate(source_scenes, start=1):
        if not isinstance(scene, dict):
            raise SystemExit(f"Scene {index} must be a JSON object.")
        narration = str(scene.get("text") or scene.get("narration_chunk") or "").strip()
        if not narration:
            raise SystemExit(f"Scene {index} has empty narration.")
        if len(" ".join(narration.split())) > 12500:
            raise SystemExit(f"Scene {index} narration exceeds Gemini TTS's 12500-character limit.")
        narrations.append(narration)

    total_words = sum(word_count(text) for text in narrations)
    if not 960 <= total_words <= 1600:
        raise SystemExit(
            f"Story gate failed: words={total_words}; expected 960-1600 across 6 scenes "
            "to protect the six-minute minimum at up to 160 WPM. Regenerate the approved "
            "script through the Make editorial workflow before retrying this recovery."
        )
    if not isinstance(props, dict) or not isinstance(props.get("scenes"), list):
        raise SystemExit("Cached visual props must contain a scenes list.")
    rendered_scenes = props["scenes"]
    if len(rendered_scenes) != 6:
        raise SystemExit(
            f"Cached visual props contain {len(rendered_scenes)} scenes, expected 6."
        )
    old_durations = []
    for index, visual_scene in enumerate(rendered_scenes, start=1):
        if not isinstance(visual_scene, dict):
            raise SystemExit(f"Cached visual scene {index} must be a JSON object.")
        try:
            old_duration = float(visual_scene.get("durationInSeconds") or 0)
        except (TypeError, ValueError):
            old_duration = 0
        if not math.isfinite(old_duration) or old_duration <= 0:
            raise SystemExit(
                f"Scene {index} has invalid cached duration; refusing to retime visuals."
            )
        old_durations.append(old_duration)
    return source_scenes, rendered_scenes, narrations, old_durations, total_words


def main():
    if not os.environ.get("GEMINI_API_KEY", "").strip():
        raise SystemExit("GEMINI_API_KEY is missing; refusing to use a different voice engine.")
    story_data = json.loads(STORY.read_text(encoding="utf-8"))
    # GitHub recovery artifacts store the approved payload inside a replay envelope.
    # Direct/manual story files may still contain the payload at the top level.
    payload = story_data.get("payload", story_data) if isinstance(story_data, dict) else story_data
    if isinstance(payload, str):
        payload = json.loads(payload)
    if not PROPS.exists():
        raise SystemExit("Cached public/props.json is missing; cannot safely reuse original visuals.")
    props = json.loads(PROPS.read_text(encoding="utf-8"))
    source_scenes, rendered_scenes, narrations, old_durations, total_words = (
        validate_recovery_inputs(payload, props)
    )
    AUDIO.mkdir(parents=True, exist_ok=True)
    OUT.mkdir(parents=True, exist_ok=True)
    durations = []
    pilot_report = None
    for index, (narration, visual_scene, old_scene_duration) in enumerate(
        zip(narrations, rendered_scenes, old_durations), start=1
    ):
        audio_path = AUDIO / f"chunk_{index}.mp3"
        print(f"Generating Gemini Hindi narration {index}/6 ...", flush=True)
        generate_gemini_audio(narration, str(audio_path))
        seconds = duration(audio_path)
        if seconds < 5:
            raise SystemExit(f"Scene {index} audio is unexpectedly short ({seconds:.1f}s).")

        # Use the first completed scene as a low-cost runtime pilot. If even a
        # generous +/-25% projection cannot fit, stop before spending credits
        # on the remaining five scenes.
        if index == 1:
            pilot_words = word_count(narration)
            pilot_report = estimate_runtime_window(seconds, pilot_words, total_words)
            print(
                "Pilot runtime estimate: "
                f"{pilot_report['projected_seconds']:.1f}s "
                f"(plausible {pilot_report['minimum_seconds']:.1f}-"
                f"{pilot_report['maximum_seconds']:.1f}s)",
                flush=True,
            )
            require_runtime_window(pilot_report)

        # Cached shot/beat timestamps were generated against the old voice.
        # Scale them to the new audio length so visuals remain distributed
        # across the expanded narration instead of bunching up near the start.
        scale = seconds / old_scene_duration
        scale_timing_fields(visual_scene.get("shots"), scale,
                            "startSeconds", "endSeconds", "syncedDurationSeconds")
        scale_timing_fields(visual_scene.get("visualBeats"), scale,
                            "actualStartSeconds", "actualEndSeconds", "actualDurationSeconds")
        visual_scene["narration_chunk"] = narration
        visual_scene["durationInSeconds"] = round(seconds + 0.35, 2)
        visual_scene["words"] = []
        durations.append(seconds)
        print(f"Scene {index}: {seconds:.1f}s; visual timing scale {scale:.3f}x", flush=True)

    total_seconds = sum(durations)
    # Remotion adds 0.35s per scene; keep the final composition inside 6-10 minutes.
    if not 360 <= total_seconds <= 597.9:
        raise SystemExit(
            f"New narration duration is {total_seconds:.1f}s; expected 360-597.9s "
            "so the rendered composition remains within 6-10 minutes. Stopping before video render."
        )
    props["scenes"] = rendered_scenes
    PROPS.write_text(json.dumps(props, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    report = {
        "status": "passed",
        "source_run_id": os.environ.get("SOURCE_RUN_ID", ""),
        "story_file": str(STORY),
        "word_count": total_words,
        "scene_count": len(source_scenes),
        "tts_engine": "gemini",
        "audio_durations_seconds": [round(x, 2) for x in durations],
        "pilot_runtime_estimate": ({key: round(value, 2) for key, value in pilot_report.items()} if pilot_report else None),
        "total_audio_seconds": round(total_seconds, 2),
        "visual_timings_rebased": True,
        "visuals_reused": True,
        "canva_generation": False,
        "shorts_rerendered": False,
        "publishing": False,
    }
    (OUT / "long_recovery_report.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    print(json.dumps(report, ensure_ascii=False, indent=2), flush=True)


if __name__ == "__main__":
    main()
