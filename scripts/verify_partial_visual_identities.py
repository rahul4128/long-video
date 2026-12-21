"""Recheck named identities on an existing partial-assets artifact without generation.

This gate is used before rendering recovered media and never calls image providers.
It intentionally mirrors beat-level visibility declarations from generation.
The recovery workflow pins this checker to the exact commit under test.
The recheck report is the authoritative identity gate for existing-media recovery.
"""
import json
import os
import sys
from pathlib import Path

# Running this file directly sets sys.path[0] to scripts/, so add the repo root
# explicitly for imports shared with the main generator.
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from scripts.visual_identity_verifier import verify_named_identity

NON_CHARACTER_ENTITIES = {
    "palace", "hastinapur court", "hastinapur", "royal court",
    "temple", "battlefield", "forest", "river", "kingdom",
}
GENERIC_SUBJECTS = {
    "person", "people", "warrior", "man", "woman", "child",
    "crowd", "soldier", "soldiers", "unknown", "narrative moment",
}


def _scenes(payload):
    return payload.get("scenes", payload) if isinstance(payload, dict) else payload


def verify_props(path, format_name):
    with open(path, encoding="utf-8") as handle:
        payload = json.load(handle)
    scenes = _scenes(payload)
    checked = 0
    blockers = []
    review_required = []
    for scene_no, scene in enumerate(scenes or [], 1):
        beats = {
            int(beat.get("beatIndex") or index + 1): beat
            for index, beat in enumerate(scene.get("visualBeats") or [])
            if isinstance(beat, dict)
        }
        for shot_no, shot in enumerate(scene.get("shots") or [], 1):
            if not isinstance(shot, dict) or shot.get("type") != "image":
                continue
            if str(shot.get("source") or "") != "ai_image":
                continue
            beat_index = int(shot.get("beatIndex") or shot_no)
            beat = beats.get(beat_index, {})
            texts = (
                str(beat.get("narrationText") or ""),
                str(beat.get("subject") or ""),
                str(beat.get("action") or ""),
                str(beat.get("setting") or ""),
                str(shot.get("subject") or ""),
                str(shot.get("visualPrompt") or shot.get("prompt") or ""),
            )
            declared = (
                beat.get("visualEntities") or beat.get("visual_entities")
                or shot.get("visualEntities") or shot.get("visual_entities") or []
            )
            if isinstance(declared, str):
                declared = [declared]
            if not declared:
                subject = beat.get("subject") or shot.get("subject")
                if subject and str(subject).strip().casefold() not in GENERIC_SUBJECTS:
                    declared = [str(subject).strip()]
            visible_entities = [
                str(value).strip() for value in declared
                if str(value).strip()
                and str(value).strip().casefold() not in NON_CHARACTER_ENTITIES
            ]
            filename = os.path.basename(str(shot.get("file") or ""))
            image_path = Path("public/images") / filename
            checked += 1
            if not filename or not image_path.is_file():
                blockers.append({
                    "format": format_name, "scene": scene_no, "shot": shot_no,
                    "beat": beat_index, "file": filename, "reason": "image_missing",
                })
                continue
            verdict = verify_named_identity(
                image_path, *texts, entities=visible_entities or None
            )
            if verdict.get("reviewRequired"):
                review_required.append({
                    "format": format_name, "scene": scene_no, "shot": shot_no,
                    "beat": beat_index, "file": filename,
                    "entities": verdict.get("reviewRequiredEntities"),
                    "scores": verdict.get("scores"),
                })
            if verdict.get("required") and not verdict.get("verified"):
                blockers.append({
                    "format": format_name, "scene": scene_no, "shot": shot_no,
                    "beat": beat_index, "file": filename, "verdict": verdict,
                })
    return {"checked": checked, "blocked": blockers, "reviewRequired": review_required}


def main():
    report = {"status": "passed", "long": {}, "shorts": {}}
    report["long"] = verify_props("out/partial_props_long.json", "long")
    report["shorts"] = verify_props("out/partial_props_shorts.json", "shorts")
    total = len(report["long"]["blocked"]) + len(report["shorts"]["blocked"])
    review_count = (
        len(report["long"]["reviewRequired"])
        + len(report["shorts"]["reviewRequired"])
    )
    report["status"] = "blocked" if total else ("review_required" if review_count else "passed")
    report["totalBlocked"] = total
    report["totalReviewRequired"] = review_count
    os.makedirs("out", exist_ok=True)
    with open("out/partial_visual_identity_recheck.json", "w", encoding="utf-8") as handle:
        json.dump(report, handle, ensure_ascii=False, indent=2)
    print(json.dumps({
        "status": report["status"],
        "longChecked": report["long"]["checked"],
        "shortsChecked": report["shorts"]["checked"],
        "blocked": total,
        "reviewRequired": review_count,
        "manualReviewShots": [
            item
            for group in ("long", "shorts")
            for item in report[group]["reviewRequired"]
        ],
        "blockers": [
            {
                "format": group,
                "scene": item.get("scene"),
                "beat": item.get("beat"),
                "file": item.get("file"),
                "reason": (item.get("verdict") or {}).get("reason", item.get("reason")),
                "entities": (item.get("verdict") or {}).get("entities"),
                "scores": (item.get("verdict") or {}).get("scores"),
            }
            for group in ("long", "shorts")
            for item in report[group]["blocked"]
        ],
    }, ensure_ascii=False))
    if total:
        print("Existing assets still contain named-identity failures; rendering is blocked.")
        sys.exit(1)


if __name__ == "__main__":
    main()
