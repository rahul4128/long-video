"""Create a traceable, human-editable queue for uncertain named identities.

This never approves an image. Every row starts pending and is bound to the
exact image bytes by SHA-256 so a later asset replacement invalidates review.
"""
import argparse
import csv
import hashlib
import json
from pathlib import Path

FIELDS = [
    "format", "scene", "shot", "beat", "file", "sha256", "entities",
    "scores", "decision", "reviewer", "reviewed_at", "notes",
]


def sha256_file(path):
    digest = hashlib.sha256()
    with Path(path).open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def build_queue(report, media_root):
    if not isinstance(report, dict):
        raise ValueError("identity recheck report must be an object")
    rows = []
    for format_name in ("long", "shorts"):
        section = report.get(format_name) or {}
        for item in section.get("reviewRequired") or []:
            filename = Path(str(item.get("file") or "")).name
            if not filename:
                raise ValueError(f"review item missing filename: {item}")
            path = Path(media_root) / filename
            if not path.is_file() or path.stat().st_size == 0:
                raise ValueError(f"review image missing or empty: {path}")
            rows.append({
                "format": format_name,
                "scene": item.get("scene", ""),
                "shot": item.get("shot", ""),
                "beat": item.get("beat", ""),
                "file": filename,
                "sha256": sha256_file(path),
                "entities": json.dumps(item.get("entities") or [], ensure_ascii=False),
                "scores": json.dumps(item.get("scores") or {}, ensure_ascii=False, sort_keys=True),
                "decision": "pending",
                "reviewer": "",
                "reviewed_at": "",
                "notes": "",
            })
    return rows


def write_queue(rows, csv_path, json_path):
    csv_path, json_path = Path(csv_path), Path(json_path)
    csv_path.parent.mkdir(parents=True, exist_ok=True)
    json_path.parent.mkdir(parents=True, exist_ok=True)
    with csv_path.open("w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=FIELDS)
        writer.writeheader()
        writer.writerows(rows)
    payload = {
        "status": "pending" if rows else "no_manual_review_items",
        "approvalPolicy": "Human approval only; inspect the exact image before changing decision.",
        "decisions": ["pending", "approved", "rejected"],
        "reviewCount": len(rows),
        "approvedCount": 0,
        "rejectedCount": 0,
        "items": rows,
    }
    json_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return payload


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--report", default="out/partial_visual_identity_recheck.json")
    parser.add_argument("--media-root", default="public/images")
    parser.add_argument("--csv", default="out/identity_review_queue.csv")
    parser.add_argument("--json", default="out/identity_review_queue.json")
    args = parser.parse_args()
    report = json.loads(Path(args.report).read_text(encoding="utf-8"))
    rows = build_queue(report, args.media_root)
    payload = write_queue(rows, args.csv, args.json)
    print(json.dumps({
        "status": payload["status"],
        "reviewCount": payload["reviewCount"],
        "csv": args.csv,
        "json": args.json,
        "approvalPolicy": payload["approvalPolicy"],
    }, ensure_ascii=False))


if __name__ == "__main__":
    main()
