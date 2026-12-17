#!/usr/bin/env python3
"""Contact sheets + shot-to-Hindi-narration ledger before expensive Remotion.

Does not generate new video, query external APIs or modify selected assets.
Outputs proof of what frame was actually chosen for each narration beat.
"""
import html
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



def write_review_html(items):
    """Build a shot-by-shot HTML review page with local image previews."""
    thumb_dir = OUTPUT / "visual_review_thumbs"
    thumb_dir.mkdir(parents=True, exist_ok=True)
    cards = []
    for index, item in enumerate(items, 1):
        name = f"{item.get('format', 'story')}_{index:04}.jpg"
        _thumb(item.get("file"), item.get("type")).save(thumb_dir / name, quality=82)
        esc = lambda value: html.escape(str(value if value not in (None, "") else "—"))
        scores = item.get("sceneActionScores") or {}
        identity = item.get("namedIdentityVerification", "not_checked")
        action = item.get("sceneActionVerification", "not_checked")
        flagged = action == "ambiguous_or_mismatch" or identity == "failed_or_incomplete"
        cards.append(f"""
        <article class="shot {'flagged' if flagged else ''}">
          <img src="visual_review_thumbs/{name}" alt="Selected shot preview">
          <section><h2>{esc(item.get('format'))} · Scene {esc(item.get('scene'))} · Shot {esc(item.get('shot'))} · Beat {esc(item.get('beat'))}</h2>
          <p><b>Identity:</b> {esc(identity)} · <b>Scene/action:</b> {esc(action)}</p>
          <p><b>Narration</b><br>{esc(item.get('narration'))}</p>
          <p><b>Subject / action / setting</b><br>{esc(item.get('subject'))} / {esc(item.get('action'))} / {esc(item.get('setting'))}</p>
          <p><b>Screening scores</b><br>Expected: {esc(scores.get('expected'))} · Rival: {esc(scores.get('rival'))} · Margin: {esc(scores.get('margin'))}</p>
          <p><b>Asset:</b> {esc(item.get('file'))} · <b>Source:</b> {esc(item.get('source'))}</p>
          <details><summary>Visual prompt and selection details</summary><p>{esc(item.get('visualPrompt'))}</p><p><b>Query:</b> {esc(item.get('query'))} · <b>Selection score:</b> {esc(item.get('selectionScore'))}</p></details>
          <p class="review">Human review required: compare this image with the narration and intended scene.</p></section>
        </article>""")
    page = """<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>Visual shot review</title>
<style>body{font:15px/1.5 system-ui,sans-serif;margin:0;background:#f3f4f6;color:#17202a}header{padding:22px 5%;background:#17202a;color:white}main{max-width:1100px;margin:24px auto;padding:0 16px}.notice{background:#fff4d6;padding:14px;margin-bottom:18px}.shot{display:grid;grid-template-columns:minmax(220px,34%) 1fr;gap:18px;background:white;border:1px solid #ddd;border-radius:10px;padding:14px;margin:14px 0}.shot.flagged{border:2px solid #c2410c}.shot img{width:100%;max-height:260px;object-fit:contain;background:#20242a;border-radius:6px}h2{font-size:18px;margin:0 0 8px}.shot p{margin:8px 0}.review{font-weight:600;color:#9a3412}summary{cursor:pointer;font-weight:600}@media(max-width:650px){.shot{grid-template-columns:1fr}}</style></head>
<body><header><h1>Visual shot review</h1><p>Selected image, narration, identity and scene/action screening.</p></header><main>
<div class="notice"><b>Important:</b> Automated identity and CLIP checks are screening signals, not proof of full visual meaning. Every AI image still requires human review before approval.</div>
""" + cards.join("\n") + "</main></body></html>";
    (OUTPUT / "visual_review_report.html").write_text(page, encoding="utf-8")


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
    write_review_html(all_items)
    print("Shot-by-shot visual review sheets:", counts, flush=True)
    print(f"Visual review report: {OUTPUT / 'visual_review_report.html'}", flush=True)
    print(f"AI image semantic review required: {len(ai_items)}", flush=True)


if __name__ == "__main__":
    main()
