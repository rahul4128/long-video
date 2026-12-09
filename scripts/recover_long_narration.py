#!/usr/bin/env python3
"""Rebuild only long-form Hindi narration and Remotion props from cached visuals."""
import json
import os
import re
import subprocess
from pathlib import Path

from scripts.gemini_tts import generate_gemini_audio

ROOT = Path(".")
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
        audio_path = AUDIO / f"chunk_{index}.mp3"
        print(f"Generating Gemini Hindi narration {index}/6 ...", flush=True)
        generate_gemini_audio(narration, str(audio_path))
        seconds = duration(audio_path)
        if seconds < 5:
            raise SystemExit(f"Scene {index} audio is unexpectedly short ({seconds:.1f}s).")
        visual_scene["narration_chunk"] = narration
        visual_scene["durationInSeconds"] = round(seconds + 0.35, 2)
        # Subtitle rendering is disabled for this episode; old word timings
        # must not be carried over to the new transcript/audio.
        visual_scene["words"] = []
        durations.append(seconds)
        print(f"Scene {index}: {seconds:.1f}s", flush=True)
    total_seconds = sum(durations)
    if not 360 <= total_seconds <= 600:
        raise SystemExit(
            f"New narration duration is {total_seconds:.1f}s; expected 360-600s. "
            "Stopping before video render so the story can be reviewed."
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
