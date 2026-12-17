#!/usr/bin/env python3
"""Contact sheets + shot-to-Hindi-narration ledger before expensive Remotion.

Does not generate new video, query external APIs or modify selected assets.
Outputs proof of what frame was actually chosen for each narration beat.
"""
import json
from pathlib import Path
import subprocess
import tempfile

from PIL import Image, ImageDraw, ImageFont, ImageOps

ROOT = Path(__file__).resolve().parents[1]
ROOT_MEDIA = ROOT / "public" / "images"
OUTPUT = ROOT / "out"


def _thumb(file, shot_type, width=288, height=162):
    path = (ROOT_MEDIA / str(file or "")).resolve()
    if not path.is_relative_to(ROOT_MEDIA.resolve()) or not path.is_file():
        return Image.new("RGB", (width, height), (55, 32, 30))
    if shot_type == "video":
        with tempfile.TemporaryDirectory() as tmp:
            still = Path(tmp) / "shot.jpg"
            p = subprocess.run([
                "ffmpeg", "-hide_banner", "-loglevel", "error", "-y",
                "-ss", "0.6", "-i", str(path), "-frames:v", "1",
                "-q:v", "4", str(still),
            ], capture_output=True, timeout=20)
            if p.returncode != 0 or not still.is_file():
                return Image.new("RGB", (width, height), (55, 32, 30))
            with Image.open(still) as frame:
                return ImageOps.fit(frame.convert("RGB"), (width, height))
    try:
        with Image.open(path) as frame:
            return ImageOps.fit(frame.convert("RGB"), (width, height))
    except Exception:
        return Image.new("RGB", (width, height), (55, 32, 30))


def _named_identity_status(shot):
    """Expose named-character verification without overstating scene/action proof."""
    verdict = shot.get("identityVerification")
    if not isinstance(verdict, dict):
        return "not_checked"
    if verdict.get("verified") is True:
        return "verified"
    retry = verdict.get("retryVerdict")
    if verdict.get("retryAccepted") is True and isinstance(retry, dict) and retry.get("verified") is True:
        return "verified_after_retry"
    return "failed_or_incomplete"


def storyboard(format_name, scenes, *, width=288, height=162):
    scenes = list(scenes or [])
    items = []
    for sc_index, scene in enumerate(scenes, 1):
        beats = {
            int(b.get("beatIndex") or i + 1): b
            for i, b in enumerate(scene.get("visualBeats") or [])
            if isinstance(b, dict)
        }
        for shot_index, shot in enumerate(scene.get("shots") or [], 1):
            if not isinstance(shot, dict):
                continue
            beat_index = int(shot.get("beatIndex") or shot_index)
            beat = beats.get(beat_index, {})
            source = str(shot.get("source") or "unknown")
            is_ai = source == "ai_image"
            items.append({
                "scene": sc_index, "shot": shot_index, "beat": beat_index,
                "narration": str(shot.get("narrationCue") or beat.get("narrationText") or ""),
                "subject": str(shot.get("subject") or beat.get("subject") or ""),
                "action": str(beat.get("action") or ""),
                "setting": str(beat.get("setting") or ""),
                "visualPrompt": str(shot.get("visualPrompt") or shot.get("prompt") or ""),
                # Named-identity verification is useful evidence, but does
                # not prove the complete narrated action or scene semantics.
                "namedIdentityVerification": _named_identity_status(shot) if is_ai else "not_applicable",
                "sceneActionVerification": (
                    (shot.get("sceneActionVerification") or {}).get("status", "not_checked")
                    if is_ai else "not_applicable"
                ),
                "sceneActionScores": (
                    {
                        "expected": (shot.get("sceneActionVerification") or {}).get("expected_score"),
                        "rival": (shot.get("sceneActionVerification") or {}).get("strongest_rival_score"),
                        "margin": (shot.get("sceneActionVerification") or {}).get("margin"),
                    } if is_ai and isinstance(shot.get("sceneActionVerification"), dict) else None
                ),
                "semanticVerification": (
                    "manual_review_required" if is_ai else
                    "metadata_scored_not_visual_proof" if shot.get("scoreBreakdown") else
                    "unverified"
                ),
                "source": source,
                "file": str(shot.get("file") or ""),
                "type": shot.get("type"), "query": shot.get("queryUsed"),
                "selectionScore": shot.get("selectionScore"),
                "scoreBreakdown": shot.get("scoreBreakdown"),
                "isEmergency": shot.get("source") in {
                    "local_atmosphere_fallback", "local_continuity_fallback"
                },
            })
    OUTPUT.mkdir(exist_ok=True, parents=True)
    path_json = OUTPUT / f"visual_storyboard_{format_name}.json"
    path_json.write_text(json.dumps(items, indent=2, ensure_ascii=False), encoding="utf-8")
    if not items:
        return 0
    cols, pad, banner = 3, 10, 36
    tile_width, tile_height = width + pad * 2, height + pad * 2 + banner
    rows = (len(items) + cols - 1) // cols
    sheet = Image.new("RGB", (cols * tile_width, rows * tile_height), (19, 22, 27))
    draw = ImageDraw.Draw(sheet)
    for index, item in enumerate(items):
        x = (index % cols) * tile_width + pad
        y = (index // cols) * tile_height + pad
        frame = _thumb(item["file"], item["type"], width, height)
        sheet.paste(frame, (x, y))
        if item["isEmergency"]:
            draw.rectangle((x, y, x + width - 1, y + height - 1), outline=(240, 80, 65), width=5)
        label = (f"S{item['scene']:02} B{str(item['beat'] or item['shot']).zfill(2)} "
                 f"{item['source'][:17]} "
                 f"{str(item['selectionScore'] or '')[:5]}")
        draw.text((x + 3, y + height + 8), label, fill=(250, 248, 240))
    path_jpg = OUTPUT / f"visual_storyboard_{format_name}.jpg"
    sheet.save(path_jpg, quality=79, optimize=True)
    return len(items)


def main():
    counts = {}
    for format_name, filename in (("long", "props.json"), ("shorts", "props_shorts.json")):
        # If visual QC failed before creating Remotion props, inspect the
        # actual selected partial shots, not default sample props in git.
        partial = OUTPUT / f"partial_props_{format_name}.json"
        final = ROOT / "public" / filename
        path = partial if partial.is_file() else final
        if path.is_file():
            doc = json.loads(path.read_text(encoding="utf-8"))
            counts[format_name] = storyboard(format_name, doc.get("scenes", []))
    all_items = []
    ai_items = []
    for fmt in ("long", "shorts"):
        p = OUTPUT / f"visual_storyboard_{fmt}.json"
        if p.is_file():
            data = json.loads(p.read_text(encoding="utf-8"))
            all_items.extend({**item, "format": fmt} for item in data)
            ai_items.extend(item for item in data if item.get("semanticVerification") == "manual_review_required")
    identity_verified_items = [
        item for item in ai_items
        if item.get("namedIdentityVerification") in {"verified", "verified_after_retry"}
    ]
    action_supported_items = [
        item for item in ai_items
        if item.get("sceneActionVerification") == "model_supported"
    ]
    action_flagged_items = [
        item for item in ai_items
        if item.get("sceneActionVerification") == "ambiguous_or_mismatch"
    ]
    alignment = {
        "status": "manual_review_required" if ai_items else "metadata_only_not_visual_proof",
        "checkedFormats": [fmt for fmt in ("long", "shorts") if counts.get(fmt)],
        "aiImagesRequireManualReview": len(ai_items),
        "aiImagesNamedIdentityVerified": len(identity_verified_items),
        "aiImagesNamedIdentityUnverified": len(ai_items) - len(identity_verified_items),
        "aiImagesSceneActionModelSupported": len(action_supported_items),
        "aiImagesSceneActionFlagged": len(action_flagged_items),
        "aiImagesSceneActionNotCheckedOrUnavailable": len(ai_items) - len(action_supported_items) - len(action_flagged_items),
        "limitations": (
            "Named-identity verification checks only whether declared character identities "
            "are supported by the image. It does not prove the full narrated action, setting, "
            "relationships or scene meaning. Narration text, prompts, source metadata and CLIP "
            "scores are not complete visual proof; AI images still require human review of the "
            "contact sheet against the narration ledger."
        ),
        "issues": [
            {"format": item.get("format"), "scene": item.get("scene"), "shot": item.get("shot"),
             "beat": item.get("beat"), "reason": "ai_image_semantics_not_visually_verified",
             "namedIdentityVerification": item.get("namedIdentityVerification"),
             "sceneActionVerification": item.get("sceneActionVerification"),
             "sceneActionScores": item.get("sceneActionScores"),
             "narration": item.get("narration"), "subject": item.get("subject"), "file": item.get("file")}
            for item in ai_items
        ],
    }
    (OUTPUT / "visual_story_alignment_report.json").write_text(
        json.dumps(alignment, indent=2, ensure_ascii=False), encoding="utf-8"
    )
    print("Shot-by-shot visual review sheets:", counts, flush=True)
    print(f"AI image semantic review required: {len(ai_items)}", flush=True)


if __name__ == "__main__":
    main()
