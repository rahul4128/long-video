#!/usr/bin/env python3
"""Rebuild Remotion props from an existing partial-assets artifact only.

This script never generates images, narration, or other media.
"""
import json
from pathlib import Path

ROOT = Path(".")
OUT = ROOT / "out"
PUBLIC = ROOT / "public"
IMAGES = PUBLIC / "images"
AUDIO = PUBLIC / "audio"

def load(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))

def validate_identity_gate(identity_report, alignment_report):
    """Return a render policy; ambiguous AI visuals may only produce private review drafts."""
    if not isinstance(identity_report, dict):
        raise ValueError("Recovery blocked: visual identity report is missing.")
    status = identity_report.get("status")
    if status == "review_required":
        if identity_report.get("totalBlocked", 0) != 0:
            raise ValueError("Recovery blocked: manual-review identity report still has blocked shots.")
    elif status != "passed":
        raise ValueError(
            "Recovery blocked: visual identity report status is not passed "
            f"({status!r})."
        )
    for label in ("long", "shorts"):
        section = identity_report.get(label)
        if not isinstance(section, dict):
            raise ValueError(f"Recovery blocked: missing {label} verification details.")
        blocked = section.get("blocked")
        if not isinstance(blocked, list):
            raise ValueError(f"Recovery blocked: {label} blocked-shot list is missing.")
        if blocked:
            raise ValueError(
                f"Recovery blocked: {len(blocked)} blocked shot(s) remain identity-blocked in {label}."
            )

    if not isinstance(alignment_report, dict):
        raise ValueError("Recovery blocked: visual story-alignment report is missing.")
    if alignment_report.get("status") == "blocked":
        raise ValueError("Recovery blocked: visual story-alignment report is blocked.")
    issues = alignment_report.get("issues")
    if not isinstance(issues, list):
        raise ValueError("Recovery blocked: story-alignment issues are missing or invalid.")

    if not issues and alignment_report.get("status") in {
        "passed", "metadata_only_not_visual_proof"
    }:
        return {"mode": "normal", "reviewIssueCount": 0}

    # The saved report deliberately marks AI-generated images as requiring
    # human review. Preserve every flagged shot and allow only a private, non-publishable draft
    # render so a reviewer can inspect the actual video. This is NOT approval.
    if alignment_report.get("status") == "manual_review_required":
        if not alignment_report.get("aiImagesRequireManualReview"):
            raise ValueError("Recovery blocked: manual-review status has no declared AI-image review count.")
        allowed_reasons = {"ai_image_semantics_not_visually_verified"}
        if any(not isinstance(item, dict) or item.get("reason") not in allowed_reasons for item in issues):
            raise ValueError("Recovery blocked: alignment report contains an unsupported issue type.")
        flagged_actions = [
            item for item in issues
            if item.get("sceneActionVerification") == "ambiguous_or_mismatch"
        ]
        return {
            "mode": "private_review_only",
            "reviewIssueCount": len(issues),
            "flaggedSceneActions": len(flagged_actions),
        }

    if issues:
        raise ValueError("Recovery blocked: story-alignment issues are non-empty.")
    raise ValueError(
        "Recovery blocked: unsupported story-alignment status "
        f"({alignment_report.get('status')!r})."
    )


def main():
    # Gate before reading/transforming partial props. The source generation
    # report is authoritative; reviewOnly props are never an approval signal.
    # Prefer the fresh real-image recheck generated immediately before this
    # recovery step. The original generator report may contain false-positive
    # CLIP ambiguity for historical human figures that are now routed to review.
    recheck_path = OUT / "partial_visual_identity_recheck.json"
    identity_path = OUT / "visual_identity_retry_report.json"
    alignment_path = OUT / "visual_story_alignment_report.json"
    identity_source = recheck_path if recheck_path.is_file() else identity_path
    identity_report = load(identity_source) if identity_source.is_file() else None
    alignment_report = load(alignment_path) if alignment_path.is_file() else None
    render_policy = validate_identity_gate(identity_report, alignment_report)
    # Preserve the exact source report beside every recovered render.
    (OUT / "recovery_visual_review_status.json").write_text(
        json.dumps({
            **render_policy,
            "identityStatus": identity_report.get("status"),
            "identityManualReviewCount": identity_report.get("totalReviewRequired", 0),
            "storyAlignmentStatus": alignment_report.get("status"),
            "publicationAllowed": render_policy["mode"] == "normal",
        }, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )

    long_partial = load(OUT / "partial_props_long.json")
    shorts_partial = load(OUT / "partial_props_shorts.json")
    replay = load(OUT / "replay_inputs.json")
    payload = replay.get("payload", replay)
    if isinstance(payload, str):
        payload = json.loads(payload)

    long_scenes = long_partial.get("scenes")
    shorts_scenes = shorts_partial.get("scenes")
    if not isinstance(long_scenes, list) or len(long_scenes) != 6:
        raise SystemExit("Expected six existing Long scenes in partial props.")
    if not isinstance(shorts_scenes, list) or len(shorts_scenes) != 5:
        raise SystemExit("Expected five existing Shorts scenes in partial props.")

    missing = []
    for label, scenes in (("long", long_scenes), ("shorts", shorts_scenes)):
        for scene in scenes:
            for shot in scene.get("shots", []):
                filename = shot.get("file")
                if not filename or not (IMAGES / filename).is_file():
                    missing.append(f"{label}: {filename}")
    for i in range(1, 7):
        if not (AUDIO / f"chunk_{i}.mp3").is_file():
            missing.append(f"audio/chunk_{i}.mp3")
    for i in range(1, 6):
        if not (AUDIO / f"shorts_chunk_{i}.mp3").is_file():
            missing.append(f"audio/shorts_chunk_{i}.mp3")
    for filename in ("thumbnail.jpg", "thumbnail_shorts.jpg"):
        if not (IMAGES / filename).is_file():
            missing.append(f"images/{filename}")
    if missing:
        raise SystemExit("Existing asset check failed; refusing to generate replacements:\n" + "\n".join(missing))

    seo = payload.get("seo_metadata") or {}
    seo_block = payload.get("seo") or {}
    long_title = seo.get("long_video_title") or seo.get("title") or "सुदामा और कृष्ण की सच्ची मित्रता"
    shorts_title = seo.get("shorts_title") or "सुदामा और कृष्ण की मित्रता"
    long_hook = seo_block.get("thumbnailText") or long_title
    shorts_hook = (payload.get("shorts_thumbnail") or {}).get("text") or long_hook

    def clean_scenes(scenes):
        # Keep the exact existing shot order, timing, narration, and word timings.
        return [{k: v for k, v in scene.items() if k != "reviewOnly"} for scene in scenes]

    common_seo = {
        "long_video_title": long_title,
        "shorts_title": shorts_title,
        "description": seo.get("description", ""),
        "tags": seo.get("tags", []),
        "pinned_comment": seo.get("pinned_comment", ""),
    }
    long_props = {
        "title": long_title, "showSubtitles": True, "hookText": long_hook,
        "fps": 24, "scenes": clean_scenes(long_scenes),
        "seo_metadata": common_seo, "bgmSwellSceneNumbers": [],
    }
    shorts_props = {
        "title": shorts_title, "showSubtitles": True, "hookText": shorts_hook,
        "fps": 30, "scenes": clean_scenes(shorts_scenes),
        "seo_metadata": common_seo,
    }
    (PUBLIC / "props.json").write_text(json.dumps(long_props, ensure_ascii=False, indent=2), encoding="utf-8")
    (PUBLIC / "props_shorts.json").write_text(json.dumps(shorts_props, ensure_ascii=False, indent=2), encoding="utf-8")
    (PUBLIC / "thumbnail_props.json").write_text(json.dumps({
        "backgroundImage": "thumbnail.jpg", "hookText": long_hook, "textPosition": "centerRight"
    }, ensure_ascii=False, indent=2), encoding="utf-8")
    (PUBLIC / "thumbnail_props_shorts.json").write_text(json.dumps({
        "backgroundImage": "thumbnail_shorts.jpg", "hookText": shorts_hook, "textPosition": "centerRight"
    }, ensure_ascii=False, indent=2), encoding="utf-8")

    durations = {
        "long_seconds": round(sum(float(s.get("durationInSeconds", 0)) for s in long_scenes), 2),
        "shorts_seconds": round(sum(float(s.get("durationInSeconds", 0)) for s in shorts_scenes), 2),
        "long_shots": sum(len(s.get("shots", [])) for s in long_scenes),
        "shorts_shots": sum(len(s.get("shots", [])) for s in shorts_scenes),
        "source_run_id": replay.get("source_run_id"),
        "asset_policy": "reuse-only; no image/audio/video generation",
        "render_mode": render_policy["mode"],
        "publication_allowed": render_policy["mode"] == "normal",
        "visual_review_issue_count": render_policy["reviewIssueCount"],
        "flagged_scene_action_count": render_policy.get("flaggedSceneActions", 0),
    }
    (OUT / "partial_recovery_manifest.json").write_text(json.dumps(durations, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(durations, ensure_ascii=False))

if __name__ == "__main__":
    main()
