"""Attach exact Long/Shorts provenance to saved visual-alignment issues.

The original report can be generated before recovery props are assembled. This
post-pass maps each issue by its exact image filename against both props files;
it never changes verification scores or verdicts and fails closed on ambiguity.
"""
import argparse
import json
from pathlib import Path


def _load(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def build_image_index(long_props, shorts_props):
    index = {}
    for format_name, payload in (("long", long_props), ("shorts", shorts_props)):
        scenes = payload.get("scenes", payload) if isinstance(payload, dict) else payload
        if not isinstance(scenes, list):
            raise ValueError(f"{format_name} props must contain a scenes list")
        for scene_no, scene in enumerate(scenes, 1):
            for shot_no, shot in enumerate(scene.get("shots") or [], 1):
                if not isinstance(shot, dict) or shot.get("type") != "image":
                    continue
                filename = Path(str(shot.get("file") or "")).name
                if not filename:
                    continue
                beat = shot.get("beatIndex", shot_no)
                entry = {
                    "format": format_name,
                    "scene": int(scene.get("scene_number", scene_no) or scene_no),
                    "shot": shot_no,
                    "beat": int(beat or shot_no),
                }
                index.setdefault(filename, []).append(entry)
    return index


def label_report(report, long_props, shorts_props):
    if not isinstance(report, dict) or not isinstance(report.get("issues"), list):
        raise ValueError("alignment report must contain an issues list")
    index = build_image_index(long_props, shorts_props)
    updated = []
    for issue in report["issues"]:
        if not isinstance(issue, dict):
            raise ValueError("alignment issue must be an object")
        filename = Path(str(issue.get("file") or "")).name
        matches = index.get(filename, [])
        if len(matches) != 1:
            raise ValueError(
                f"Cannot map issue file {filename!r} uniquely to Long/Shorts props "
                f"(matches={len(matches)})"
            )
        match = matches[0]
        # Existing coordinates, when present, must agree with the props.
        for key in ("scene", "beat"):
            if issue.get(key) is not None and int(issue[key]) != match[key]:
                raise ValueError(
                    f"Report {key} mismatch for {filename}: "
                    f"report={issue[key]} props={match[key]}"
                )
        issue["format"] = match["format"]
        issue.setdefault("shot", match["shot"])
        updated.append(issue)
    report["issues"] = updated
    report["formatLabeling"] = {
        "status": "passed",
        "method": "exact_image_filename_match_against_long_and_shorts_props",
        "labeledIssues": len(updated),
    }
    return report


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--report", default="out/visual_story_alignment_report.json")
    parser.add_argument("--long-props", default="out/partial_props_long.json")
    parser.add_argument("--shorts-props", default="out/partial_props_shorts.json")
    args = parser.parse_args()
    report_path = Path(args.report)
    result = label_report(
        _load(report_path), _load(args.long_props), _load(args.shorts_props)
    )
    report_path.write_text(
        json.dumps(result, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    print(json.dumps(result["formatLabeling"], ensure_ascii=False))


if __name__ == "__main__":
    main()
