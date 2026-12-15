#!/usr/bin/env python3
"""Validate native stock/AI scene assets before Remotion renders.

This replaces the optional Google Flow import entirely. This guard verifies
that generate_assets.py produced real, readable local media for BOTH formats.
No external video generation or network calls are required here.
"""
import json
import os
import re
import subprocess
from pathlib import Path
from image_framing import framing_issue, video_framing_issue
from visual_relevance_gate import visual_relevance_issues

ROOT = Path(__file__).resolve().parents[1]
MEDIA_ROOT = ROOT / "public" / "images"
FILES = [("Long", ROOT / "public" / "props.json"), ("Shorts", ROOT / "public" / "props_shorts.json")]


def verify_shot(kind, scene_num, shot):
    if not isinstance(shot, dict):
        raise ValueError(f"{kind} scene {scene_num}: invalid shot object")
    filename = shot.get("file")
    mediatype = shot.get("type")
    if mediatype not in ("image", "video") or not isinstance(filename, str) or not filename:
        raise ValueError(f"{kind} scene {scene_num}: missing or unsupported media: {shot!r}")
    path = (MEDIA_ROOT / filename).resolve()
    if not path.is_relative_to(MEDIA_ROOT.resolve()):
        raise ValueError(f"{kind} scene {scene_num}: unsafe path")
    if not path.is_file() or path.stat().st_size < 100:
        raise ValueError(f"{kind} scene {scene_num}: missing or empty media {filename}")
    with open(path, "rb") as stream:
        head = stream.read(16)
    if mediatype == "image":
        if not (head.startswith(b"\xff\xd8\xff") or head.startswith(b"\x89PNG\r\n\x1a\n") or head[:4] == b"RIFF" and head[8:12] == b"WEBP"):
            raise ValueError(f"{kind} scene {scene_num}: not a valid image signature {filename}")
        target_ratio = "9:16" if kind == "Shorts" else "16:9"
        issue = framing_issue(str(path), target_ratio)
        if issue:
            raise ValueError(f"{kind} scene {scene_num}: invalid image framing {filename}: {issue}")
    else:
        if len(head) < 12 or head[4:8] != b"ftyp":
            raise ValueError(f"{kind} scene {scene_num}: not an MP4 container {filename}")
        try:
            probe = subprocess.run(
                ["ffprobe", "-v", "error", "-select_streams", "v:0",
                 "-show_entries", "stream=width,height:format=duration",
                 "-of", "json", str(path)],
                check=True, capture_output=True, text=True, timeout=30,
            )
            meta = json.loads(probe.stdout)
            video = (meta.get("streams") or [{}])[0]
            if int(video.get("width") or 0) < 240 or int(video.get("height") or 0) < 240:
                raise ValueError("video resolution too low")
            if float(meta.get("format", {}).get("duration") or 0) <= 0:
                raise ValueError("zero video duration")
        except (OSError, subprocess.CalledProcessError, ValueError, json.JSONDecodeError) as exc:
            raise ValueError(f"{kind} scene {scene_num}: unreadable MP4 {filename}: {exc}") from exc
        if kind == "Shorts":
            issue = video_framing_issue(str(path), "9:16")
            if issue:
                raise ValueError(
                    f"Shorts scene {scene_num}: video is not full-bleed portrait "
                    f"({filename}): {issue}"
                )


from visual_identity_verifier import verify_named_identity
from visual_matcher import extract_visual_requirements


def verify_named_ai_images(scenes, kind):
    """Verify actual local image bytes for each named-entity AI image."""
    issues = []
    for scene_no, scene in enumerate(scenes, 1):
        beats = {
            int(beat.get("beatIndex") or i + 1): beat
            for i, beat in enumerate(scene.get("visualBeats") or [])
            if isinstance(beat, dict)
        }
        for shot_no, shot in enumerate(scene.get("shots") or [], 1):
            if not isinstance(shot, dict) or shot.get("type") != "image":
                continue
            if str(shot.get("source") or "") != "ai_image":
                continue
            beat = beats.get(int(shot.get("beatIndex") or shot_no), {})
            texts = (
                str(beat.get("narrationText") or ""),
                str(beat.get("subject") or ""),
                str(beat.get("action") or ""),
                str(shot.get("subject") or ""),
                str(shot.get("visualPrompt") or shot.get("prompt") or ""),
            )
            if not extract_visual_requirements(*texts).get("entities"):
                continue
            path = (MEDIA_ROOT / str(shot.get("file") or "")).resolve()
            verdict = (
                {"verified": False, "reason": "unsafe_image_path"}
                if not path.is_relative_to(MEDIA_ROOT.resolve())
                else verify_named_identity(path, *texts)
            )
            if not verdict.get("verified"):
                issues.append({
                    "format": kind, "scene": scene_no, "shot": shot_no,
                    "beat": shot.get("beatIndex"),
                    "reason": "ai_named_identity_verification_failed",
                    "verification": verdict,
                })
    return issues


from visual_evidence import (
    detect_instructional_category,
    validate_demonstration_evidence,
)


def _requires_precise_action_footage(titles):
    """Compatibility helper used by older tests."""
    return detect_instructional_category(titles) is not None


def validate_tutorial_visual_evidence(titles, report, *, long_scenes=None,
                                      shorts_scenes=None, manifest_path=None,
                                      media_root=MEDIA_ROOT):
    """Use actual file-hash-pinned review, NEVER stock search title/score alone."""
    validate_demonstration_evidence(
        titles,
        long_scenes or [],
        shorts_scenes or [],
        report,
        manifest_path or ROOT / "public" / "verified_action_clips.json",
        media_root,
    )


def main():
    counts = {"images": 0, "videos": 0}
    for kind, propsfile in FILES:
        if not propsfile.is_file():
            raise ValueError(f"{kind}: props file not generated: {propsfile}")
        data = json.loads(propsfile.read_text(encoding="utf-8"))
        scenes = data.get("scenes")
        if not isinstance(scenes, list) or not scenes:
            raise ValueError(f"{kind}: empty scene array")
        expected = 6 if kind == "Long" else 5
        if len(scenes) != expected:
            raise ValueError(f"{kind}: expected {expected} scenes, found {len(scenes)}")
        for i, scene in enumerate(scenes, 1):
            shots = scene.get("shots")
            if not isinstance(shots, list) or not shots:
                raise ValueError(f"{kind} scene {i}: no visuals. Refusing black scene.")
            for shot in shots:
                verify_shot(kind, i, shot)
                counts["videos" if shot["type"] == "video" else "images"] += 1
            print(f"Native visuals OK: {kind} scene {i}, {len(shots)} shot(s)", flush=True)
    if counts["images"] + counts["videos"] == 0:
        raise ValueError("Native visuals: no shots at all")
    # Thumbnail images are separate from the scene props but must obey the
    # same aspect rules before the Remotion thumbnail jobs begin.
    for filename, target_ratio in (("thumbnail.jpg", "16:9"),
                                   ("thumbnail_shorts.jpg", "9:16")):
        image = MEDIA_ROOT / filename
        issue = framing_issue(str(image), target_ratio)
        if issue:
            raise ValueError(f"Thumbnail {filename}: invalid image framing: {issue}")
    props = [json.loads(filename.read_text(encoding="utf-8")) for _, filename in FILES]
    # Technical media integrity is necessary but NOT sufficient. An earlier
    # episode passed media QC with unrelated people, generic temple stock and
    # emergency brown atmosphere screens. Reject that *before* Remotion spends
    # CPU minutes rendering both formats.
    relevance = []
    for (kind, _), document in zip(FILES, props):
        relevance.extend(visual_relevance_issues(document["scenes"], kind))
    for (kind, _), document in zip(FILES, props):
        relevance.extend(verify_named_ai_images(document["scenes"], kind))
    audit = {
        "status": "blocked" if relevance else "metadata_only_not_visual_proof",
        "limitations": (
            "Source metadata/CLIP scores cannot prove the actual visual is "
            "accurate. Review any generated deity depictions before publishing."
        ),
        "issues": relevance,
        "checkedFormats": ["Long", "Shorts"],
    }
    alignment_path = ROOT / "out" / "visual_story_alignment_report.json"
    alignment_path.parent.mkdir(parents=True, exist_ok=True)
    alignment_path.write_text(json.dumps(audit, indent=2, ensure_ascii=False),
                              encoding="utf-8")
    if relevance:
        first = relevance[0]
        raise ValueError(
            f"Visual narrative mismatch: {len(relevance)} unsupported stock/"
            f"placeholder shot(s), first {first['format']} scene {first['scene']} "
            f"shot {first['shot']} ({first['reason']}). "
            f"Do not render unrelated imagery; see {alignment_path}."
        )
    titles = [data.get("title", "") for data in props]
    reportfile = ROOT / "out" / "visual_search_report.json"
    report = json.loads(reportfile.read_text(encoding="utf-8")) if reportfile.is_file() else None
    validate_tutorial_visual_evidence(
        titles, report,
        long_scenes=props[0]["scenes"],
        shorts_scenes=props[1]["scenes"],
        manifest_path=os.environ.get("ACTION_DEMONSTRATION_MANIFEST")
                      or ROOT / "public" / "verified_action_clips.json",
        media_root=MEDIA_ROOT,
    )
    print(f"SUCCESS: native media validated; {counts['videos']} stock/local clips, {counts['images']} AI/stock images", flush=True)


if __name__ == "__main__":
    main()
