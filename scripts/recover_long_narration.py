#!/usr/bin/env python3
"""Rebuild long-form Hindi narration while proportionally retiming cached visuals."""
import json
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


def main():
    if not os.environ.get("GEMINI_API_KEY", "").strip():
        raise SystemExit("GEMINI_API_KEY is missing; refusing to use a different voice engine.")
    payload = json.loads(STORY.read_text(encoding="utf-8"))
    source_scenes = payload.get("long_video", {}).get("scenes", [])
    total_words = sum(word_count(s.get("text") or s.get("narration_chunk")) for s in source_scenes)
    if len(source_scenes) != 6 or not 700 <= total_words <= 1200:
        raise SystemExit(f"Story gate failed: scenes={len(source_scenes)}, words={total_words}; expected 6 scenes and 700-1200 words.")
    if not PROPS.exists():
        raise SystemExit("Cached public/props.json is missing; cannot safely reuse original visuals.")
    props = json.loads(PROPS.read_text(encoding="utf-8"))
    rendered_scenes = props.get("scenes", [])
    if len(rendered_scenes) != 6:
        raise SystemExit(f"Cached visual props contain {len(rendered_scenes)} scenes, expected 6.")
    AUDIO.mkdir(parents=True, exist_ok=True)
    OUT.mkdir(parents=True, exist_ok=True)
    durations = []
    for index, (story_scene, visual_scene) in enumerate(zip(source_scenes, rendered_scenes), start=1):
        narration = str(story_scene.get("text") or story_scene.get("narration_chunk") or "").strip()
        if not narration:
            raise SystemExit(f"Scene {index} has empty narration.")
        old_scene_duration = float(visual_scene.get("durationInSeconds") or 0)
        if old_scene_duration <= 0:
            raise SystemExit(f"Scene {index} has invalid cached duration; refusing to retime visuals.")
        audio_path = AUDIO / f"chunk_{index}.mp3"
        print(f"Generating Gemini Hindi narration {index}/6 ...", flush=True)
        generate_gemini_audio(narration, str(audio_path))
        seconds = duration(audio_path)
        if seconds < 5:
            raise SystemExit(f"Scene {index} audio is unexpectedly short ({seconds:.1f}s).")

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
