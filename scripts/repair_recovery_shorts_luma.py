#!/usr/bin/env python3
"""Replace persistently dark recovery Shorts shots with matching existing Long-scene art.

No image generation or external API calls are performed. Source images are cropped
to 9:16 from the corresponding scene in the same saved episode.
"""
import json
from pathlib import Path

from PIL import Image, ImageOps, ImageStat

ROOT = Path(".")
PUBLIC = ROOT / "public"
IMAGE_DIR = PUBLIC / "images"
OUT = ROOT / "out"
DARK_MEAN_LUMA = 24.0
MIN_REPLACEMENT_LUMA = 30.0
SIZE = (896, 1600)


def mean_luma(path: Path) -> float:
    with Image.open(path) as image:
        return float(ImageStat.Stat(image.convert("L")).mean[0])


def portrait_crop(source: Path, destination: Path) -> float:
    with Image.open(source) as image:
        image = ImageOps.fit(
            image.convert("RGB"), SIZE,
            method=Image.Resampling.LANCZOS,
            centering=(0.5, 0.5),
        )
        destination.parent.mkdir(parents=True, exist_ok=True)
        image.save(destination, "JPEG", quality=94, optimize=True)
        return float(ImageStat.Stat(image.convert("L")).mean[0])


def repair(long_props_path="public/props.json", shorts_props_path="public/props_shorts.json"):
    long_props = json.loads(Path(long_props_path).read_text(encoding="utf-8"))
    shorts_props = json.loads(Path(shorts_props_path).read_text(encoding="utf-8"))
    long_scene = next((s for s in long_props.get("scenes", []) if int(s.get("scene_number", 0)) == 4), None)
    short_scene = next((s for s in shorts_props.get("scenes", []) if int(s.get("scene_number", 0)) == 4), None)
    if not long_scene or not short_scene:
        raise ValueError("Recovery luma repair requires matching Long and Shorts scene 4.")

    candidates = []
    for shot in long_scene.get("shots", []):
        filename = shot.get("file")
        if not filename:
            continue
        source = IMAGE_DIR / filename
        if not source.is_file():
            continue
        if mean_luma(source) >= MIN_REPLACEMENT_LUMA:
            candidates.append((shot, source))
    if not candidates:
        raise ValueError("No sufficiently bright existing Long scene-4 images are available.")

    replacements = []
    candidate_index = 0
    for shot in short_scene.get("shots", []):
        filename = shot.get("file")
        source = IMAGE_DIR / filename if filename else None
        if source is None or not source.is_file() or mean_luma(source) > DARK_MEAN_LUMA:
            continue
        source_shot, source_image = candidates[candidate_index % len(candidates)]
        candidate_index += 1
        output_name = f"recovery_shorts_scene_4_beat_{int(shot.get('beatIndex', candidate_index))}.jpg"
        output = IMAGE_DIR / output_name
        output_luma = portrait_crop(source_image, output)
        if output_luma <= DARK_MEAN_LUMA:
            raise ValueError(f"Replacement remains too dark after portrait crop: {output_name}")
        shot["file"] = output_name
        shot["recoveryVisualFallback"] = {
            "sourceFile": source_image.name,
            "sourceScene": 4,
            "reason": "reused matching Long scene-4 image because Shorts source was persistently dark",
            "meanLuma": round(output_luma, 2),
        }
        replacements.append({
            "originalFile": filename,
            "replacementFile": output_name,
            "sourceLongFile": source_image.name,
            "meanLuma": round(output_luma, 2),
        })

    Path(shorts_props_path).write_text(
        json.dumps(shorts_props, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    report = {
        "status": "repaired" if replacements else "no_repair_needed",
        "method": "reuse_and_center_crop_existing_matching_long_scene_art",
        "darkThresholdMeanLuma": DARK_MEAN_LUMA,
        "replacementCount": len(replacements),
        "replacements": replacements,
        "generatedNewMedia": False,
    }
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "shorts_luma_repair_report.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    print(json.dumps(report, ensure_ascii=False))
    return report


if __name__ == "__main__":
    repair()
