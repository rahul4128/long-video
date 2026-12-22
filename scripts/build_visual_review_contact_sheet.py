"""Build human-review contact sheets and a narration-linked ledger for AI visuals."""
import argparse
import json
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont, ImageOps, features

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "out" / "visual_review"
IMAGE_ROOT = ROOT / "public" / "images"
THUMB = (360, 220)
TILE = (390, 440)
COLS = 3


def load_json(path, default):
    path = Path(path)
    if not path.is_file():
        return default
    return json.loads(path.read_text(encoding="utf-8"))


def index_report(report, key="issues"):
    return {
        Path(str(item.get("file") or "")).name: item
        for item in (report.get(key) or [])
        if isinstance(item, dict) and item.get("file")
    }


def verification_status(value):
    if isinstance(value, dict):
        return value.get("status") or value.get("result") or "not_reported"
    if isinstance(value, str):
        return value.strip() or "not_reported"
    return "not_reported"


def build_entries(format_name, props, identity_report, alignment_report):
    identity = {}
    for item in identity_report.get(format_name, {}).get("reviewRequired", []):
        identity[Path(str(item.get("file") or "")).name] = item
    for item in identity_report.get(format_name, {}).get("blocked", []):
        identity[Path(str(item.get("file") or "")).name] = item
    alignment = index_report(alignment_report)
    scenes = props.get("scenes", props) if isinstance(props, dict) else props
    entries = []
    for scene_index, scene in enumerate(scenes or [], 1):
        beats = {
            int(beat.get("beatIndex") or i + 1): beat
            for i, beat in enumerate(scene.get("visualBeats") or [])
            if isinstance(beat, dict)
        }
        for shot_index, shot in enumerate(scene.get("shots") or [], 1):
            if not isinstance(shot, dict) or shot.get("type") != "image":
                continue
            filename = Path(str(shot.get("file") or "")).name
            if not filename:
                continue
            beat_no = int(shot.get("beatIndex") or shot_index)
            beat = beats.get(beat_no, {})
            identity_item = identity.get(filename, {})
            alignment_item = alignment.get(filename, {})
            identity_scores = identity_item.get("scores") or {}
            identity_summary = {}
            for name, scores in identity_scores.items():
                identity_summary[name] = {
                    "expected": scores.get("expected_score"),
                    "rival": scores.get("strongest_rival_score"),
                    "margin": scores.get("margin"),
                }
            entries.append({
                "format": format_name,
                "scene": int(scene.get("scene_number") or scene_index),
                "shot": shot_index,
                "beat": beat_no,
                "file": filename,
                "source": shot.get("source"),
                "subject": shot.get("subject") or beat.get("subject"),
                "action": beat.get("action") or shot.get("action"),
                "setting": beat.get("setting") or shot.get("setting"),
                "narration": shot.get("narrationCue") or beat.get("narrationText") or scene.get("narration_chunk", ""),
                "identity_status": (
                    "manual_review" if identity_item.get("entities") or identity_item.get("reviewRequiredEntities")
                    else "blocked" if identity_item else "not_flagged_by_recheck"
                ),
                "identity_entities": identity_item.get("entities") or identity_item.get("reviewRequiredEntities") or [],
                "identity_scores": identity_summary,
                "scene_action_status": (
                    verification_status(alignment_item.get("sceneActionVerification"))
                    if alignment_item.get("sceneActionVerification") is not None
                    else verification_status(shot.get("sceneActionVerification"))
                ),
                "scene_action_scores": (
                    alignment_item.get("sceneActionScores")
                    or {
                        "expected": (shot.get("sceneActionVerification") or {}).get("expected_score") if isinstance(shot.get("sceneActionVerification"), dict) else None,
                        "rival": (shot.get("sceneActionVerification") or {}).get("strongest_rival_score") if isinstance(shot.get("sceneActionVerification"), dict) else None,
                        "margin": (shot.get("sceneActionVerification") or {}).get("margin") if isinstance(shot.get("sceneActionVerification"), dict) else None,
                    }
                ),
                "review_reason": alignment_item.get("reason") or identity_item.get("reason") or "",
                "image_path": str(IMAGE_ROOT / filename),
            })
    return entries


def review_fonts(size=14):
    # Keep Latin and Devanagari glyphs in fonts that actually contain them.
    if not features.check_feature("raqm"):
        raise RuntimeError(
            "Pillow was built without libraqm; cannot shape Devanagari review text."
        )
    roots = Path("/usr/share/fonts")
    devanagari_candidates = [
        Path("/usr/share/fonts/truetype/noto/NotoSansDevanagari-Regular.ttf"),
        Path("/usr/share/fonts/truetype/lohit-devanagari/Lohit-Devanagari.ttf"),
    ]
    latin_candidates = [
        Path("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"),
        Path("/usr/share/fonts/truetype/liberation2/LiberationSans-Regular.ttf"),
    ]
    if roots.is_dir():
        for name in ("NotoSansDevanagari-Regular.ttf", "Lohit-Devanagari.ttf"):
            devanagari_candidates.extend(roots.rglob(name))
        latin_candidates.extend(roots.rglob("DejaVuSans.ttf"))
    def load(candidates):
        seen = set()
        for path in candidates:
            if path in seen or not path.is_file():
                continue
            seen.add(path)
            try:
                return ImageFont.truetype(
                    str(path), size, layout_engine=ImageFont.Layout.RAQM
                )
            except OSError:
                continue
        return None
    devanagari = load(devanagari_candidates)
    latin = load(latin_candidates)
    if devanagari is None or latin is None:
        raise RuntimeError(
            "Required review fonts missing. Install fonts-noto-core and fonts-dejavu-core."
        )
    print("Review fonts:", devanagari_candidates[0], latin_candidates[0])
    return latin, devanagari


def mixed_text_width(draw, text, fonts):
    latin, devanagari = fonts
    width = 0
    current = ""
    current_is_deva = None
    for char in str(text):
        code = ord(char)
        is_deva = 0x0900 <= code <= 0x097F or 0xA8E0 <= code <= 0xA8FF
        if current and is_deva != current_is_deva:
            width += draw.textlength(current, font=devanagari if current_is_deva else latin)
            current = ""
        current += char
        current_is_deva = is_deva
    if current:
        width += draw.textlength(current, font=devanagari if current_is_deva else latin)
    return width


def draw_mixed_text(draw, xy, text, fonts, fill="black"):
    latin, devanagari = fonts
    x, y = xy
    runs = []
    current = ""
    current_is_deva = None
    for char in str(text):
        code = ord(char)
        is_deva = 0x0900 <= code <= 0x097F or 0xA8E0 <= code <= 0xA8FF
        if current and is_deva != current_is_deva:
            runs.append((current, current_is_deva))
            current = ""
        current += char
        current_is_deva = is_deva
    if current:
        runs.append((current, current_is_deva))
    for run, is_deva in runs:
        font = devanagari if is_deva else latin
        draw.text((x, y), run, fill=fill, font=font)
        x += draw.textlength(run, font=font)


def wrap_mixed_text(draw, text, fonts, max_width, max_lines=None):
    words = str(text).split()
    lines = []
    current = ""
    for word in words:
        candidate = f"{current} {word}".strip()
        if current and mixed_text_width(draw, candidate, fonts) > max_width:
            lines.append(current)
            current = word
        else:
            current = candidate
    if current:
        lines.append(current)
    if max_lines is not None and len(lines) > max_lines:
        lines = lines[:max_lines]
        lines[-1] = lines[-1].rstrip(" .") + " …"
    return lines or [""]


def make_sheet(entries, output_path, title):
    fonts = review_fonts(13)
    groups = [entries[i:i + 12] for i in range(0, len(entries), 12)] or [[]]
    output_path = Path(output_path)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    written = []
    for page, group in enumerate(groups, 1):
        rows = max(1, (len(group) + COLS - 1) // COLS)
        sheet = Image.new("RGB", (COLS * TILE[0], rows * TILE[1] + 44), "white")
        draw = ImageDraw.Draw(sheet)
        draw_mixed_text(draw, (12, 12), f"{title} — page {page}/{len(groups)}", fonts)
        for i, entry in enumerate(group):
            x = (i % COLS) * TILE[0]
            y = 44 + (i // COLS) * TILE[1]
            image_path = Path(entry["image_path"])
            try:
                with Image.open(image_path) as source:
                    thumb = ImageOps.contain(source.convert("RGB"), THUMB)
                sheet.paste(thumb, (x + (THUMB[0] - thumb.width) // 2, y))
            except Exception:
                draw.rectangle((x + 8, y, x + TILE[0] - 8, y + THUMB[1]), outline="red", width=2)
                draw_mixed_text(draw, (x + 18, y + 12), "IMAGE MISSING / UNREADABLE", fonts, fill="red")

            fields = [
                (f'{entry["file"]} | scene {entry["scene"]} beat {entry["beat"]}', 2),
                (f'Subject: {entry.get("subject") or "unspecified"}', 2),
                (f'Identity: {entry["identity_status"]} | Action: {entry["scene_action_status"]}', 2),
                (f'Narration: {entry.get("narration") or ""}', 3),
                (f'Action/setting: {entry.get("action") or ""} / {entry.get("setting") or ""}', 2),
                (f'Scores: {json.dumps(entry.get("identity_scores") or {}, ensure_ascii=False)}', 2),
            ]
            text_y = y + THUMB[1] + 8
            for value, max_lines in fields:
                wrapped = wrap_mixed_text(draw, value, fonts, TILE[0] - 18, max_lines)
                for line in wrapped:
                    if text_y + 17 > y + TILE[1] - 6:
                        break
                    draw_mixed_text(draw, (x + 9, text_y), line, fonts)
                    text_y += 17
                if text_y + 17 > y + TILE[1] - 6:
                    break
        page_path = output_path.with_name(f"{output_path.stem}_p{page:02d}{output_path.suffix}")
        sheet.save(page_path, quality=88)
        written.append(str(page_path))
    return written


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--long-props", default="public/props.json")
    parser.add_argument("--shorts-props", default="public/props_shorts.json")
    parser.add_argument("--identity-report", default="out/partial_visual_identity_recheck.json")
    parser.add_argument("--alignment-report", default="out/visual_story_alignment_report.json")
    args = parser.parse_args()
    identity = load_json(args.identity_report, {})
    alignment = load_json(args.alignment_report, {})
    all_entries = []
    outputs = {}
    for name, path in (("long", args.long_props), ("shorts", args.shorts_props)):
        props = load_json(path, {})
        entries = build_entries(name, props, identity, alignment)
        all_entries.extend(entries)
        outputs[name] = make_sheet(entries, OUT / f"{name}_contact_sheet.jpg", f"{name.title()} visual review")
    ledger = {
        "status": "human_review_required",
        "publication_allowed": False,
        "entry_count": len(all_entries),
        "contact_sheets": outputs,
        "entries": all_entries,
        "instruction": "Compare each image with its narration, named subject, action and setting. Do not treat CLIP scores or prompts as visual proof.",
    }
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "visual_review_ledger.json").write_text(
        json.dumps(ledger, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    print(json.dumps({
        "status": ledger["status"], "entries": len(all_entries),
        "long_pages": len(outputs["long"]), "shorts_pages": len(outputs["shorts"]),
        "publication_allowed": False,
    }, ensure_ascii=False))


if __name__ == "__main__":
    main()
