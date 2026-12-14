"""Heuristic early-retention audit for generated Hindi story payloads.

This is advisory, not a prediction of viewer retention. It checks only the
opening narration for common structural signals and never blocks a render.
"""
import json
import os
import re
from pathlib import Path

GENERIC_OPENERS = (
    "नमस्कार दोस्तों", "स्वागत है दोस्तों", "आज की इस वीडियो में",
    "इस वीडियो में हम जानेंगे", "आज हम जानेंगे",
)
CURIOSITY_SIGNALS = (
    "क्या", "क्यों", "कैसे", "लेकिन", "रहस्य", "सच्चाई", "अचानक",
    "आखिर", "फिर क्या", "किस तरह", "असंभव", "सबसे बड़ा",
)
STAKE_SIGNALS = (
    "अकेला", "खतरा", "मौत", "युद्ध", "हार", "जीत", "विनाश",
    "फैसला", "बलिदान", "धोखा", "रहस्य", "असंभव", "आखिरी",
)


def _text(scene):
    if not isinstance(scene, dict):
        return ""
    return re.sub(r"\s+", " ", str(scene.get("text") or scene.get("narration_chunk") or "")).strip()


def _as_dict(value):
    """Accept native payload objects and JSON-encoded object strings from Make."""
    if isinstance(value, dict):
        return value
    if isinstance(value, str):
        try:
            parsed = json.loads(value)
            return parsed if isinstance(parsed, dict) else {}
        except (TypeError, ValueError):
            return {}
    return {}


def audit_opening(payload):
    payload = _as_dict(payload)
    long_video = _as_dict(payload.get("long_video"))
    scenes = long_video.get("scenes") or []
    opening = _text(scenes[0]) if scenes else ""
    first_two = " ".join(_text(scene) for scene in scenes[:2])
    words = opening.split()
    normalized = opening.lower()
    curiosity = [signal for signal in CURIOSITY_SIGNALS if signal in first_two]
    stakes = [signal for signal in STAKE_SIGNALS if signal in first_two]
    generic = any(normalized.startswith(value) for value in GENERIC_OPENERS)

    warnings = []
    if not opening:
        warnings.append("opening_scene_missing")
    elif len(words) < 18:
        warnings.append("opening_hook_under_18_words")
    if generic:
        warnings.append("generic_greeting_or_video_intro_at_start")
    if first_two and not curiosity:
        warnings.append("no_curiosity_or_open_loop_signal_in_first_two_scenes")
    if first_two and not stakes:
        warnings.append("no_clear_stakes_signal_in_first_two_scenes")

    return {
        "advisoryOnly": True,
        "openingWordCount": len(words),
        "openingPreview": opening[:280],
        "genericOpeningDetected": generic,
        "curiositySignals": curiosity,
        "stakesSignals": stakes,
        "warnings": warnings,
        "checks": {
            "openingHasAtLeast18Words": len(words) >= 18,
            "firstTwoScenesHaveCuriositySignal": bool(curiosity),
            "firstTwoScenesHaveStakesSignal": bool(stakes),
            "noGenericIntro": not generic,
        },
    }


def main():
    raw = os.environ.get("DISPATCH_PAYLOAD", "").strip()
    payload = json.loads(raw) if raw else {}
    report = audit_opening(payload)
    Path("out").mkdir(exist_ok=True)
    Path("out/retention_audit.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    print(json.dumps(report, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
