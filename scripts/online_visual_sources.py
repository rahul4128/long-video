"""Rights-aware Internet Archive video retrieval.

Only items with explicit CC0, public-domain, CC-BY or CC-BY-SA metadata
are eligible. Unknown, NC and ND rights are rejected. YouTube is deliberately
discovery-only elsewhere: public availability is not a reuse licence.
"""
import json
import os
import re
import urllib.parse
from datetime import datetime, timezone

import requests

API = "https://archive.org/advancedsearch.php"
DETAILS = "https://archive.org/metadata/{identifier}"
USER_AGENT = "VelvetBunnyVisualResearch/1.0 (rights-aware media retrieval)"


def normalize_license(value):
    text = str(value or "").strip().lower().replace("_", "-")
    if not text:
        return ""
    if any(term in text for term in ("noncommercial", "non-commercial", "no derivatives", "no-derivatives", "/by-nc", "/by-nd", "all rights reserved")):
        return ""
    if "creativecommons.org/publicdomain/zero" in text or text == "cc0":
        return "CC0/Public Domain"
    if text in {"public domain", "public-domain"}:
        return "Public Domain"
    if "creativecommons.org/licenses/by-sa/" in text or text.startswith(("cc-by-sa", "cc by-sa")) or ("creative commons" in text and "attribution" in text and "sharealike" in text):
        return "CC BY-SA"
    if "creativecommons.org/licenses/by/" in text or text.startswith(("cc-by ", "cc by ")) or text in {"cc-by", "cc by"} or ("creative commons" in text and "attribution" in text):
        return "CC BY"
    if "publicdomain" in text or "public domain" in text:
        return "Public Domain"
    return ""


def _tokens(value):
    return {x for x in re.findall(r"[a-z0-9]{3,}", str(value or "").lower())}


def _write_manifest(record):
    path = os.getenv("VISUAL_SOURCE_MANIFEST", "out/visual_source_manifest.json")
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    try:
        with open(path, encoding="utf-8") as handle:
            data = json.load(handle)
        if not isinstance(data, list):
            data = []
    except (OSError, ValueError):
        data = []
    data.append(record)
    with open(path, "w", encoding="utf-8") as handle:
        json.dump(data, handle, ensure_ascii=False, indent=2)


def fetch_internet_archive_video(query, dest_path, target_keywords=None):
    """Find and download one relevant, explicitly reusable IA MP4 item."""
    if not query:
        return False
    headers = {"User-Agent": USER_AGENT}
    try:
        params = {
            "q": f'({query[:100]}) AND mediatype:movies',
            "fl[]": ["identifier", "title", "description", "licenseurl"],
            "rows": 12,
            "page": 1,
            "output": "json",
        }
        response = requests.get(API, params=params, headers=headers, timeout=18)
        response.raise_for_status()
        docs = response.json().get("response", {}).get("docs", [])
        wanted = set(target_keywords or [])
        ranked = []
        for doc in docs:
            title = doc.get("title", "")
            description = doc.get("description", "")
            if isinstance(description, list):
                description = " ".join(map(str, description))
            license_name = normalize_license(doc.get("licenseurl", ""))
            if not license_name:
                continue
            score = len(_tokens(f"{title} {description}") & wanted) if wanted else 0
            if wanted and score == 0:
                continue
            ranked.append((score, doc, license_name))
        ranked.sort(key=lambda row: row[0], reverse=True)

        for _score, doc, license_name in ranked[:6]:
            identifier = str(doc.get("identifier", "")).strip()
            if not identifier or not re.fullmatch(r"[A-Za-z0-9._-]+", identifier):
                continue
            meta_response = requests.get(DETAILS.format(identifier=urllib.parse.quote(identifier)),
                                         headers=headers, timeout=18)
            if meta_response.status_code != 200:
                continue
            metadata = meta_response.json().get("metadata", {})
            # Re-check rights on the canonical item metadata; search index fields
            # can be absent or stale.
            verified_license = normalize_license(metadata.get("licenseurl") or metadata.get("rights"))
            if not verified_license:
                continue
            files = metadata.get("files", [])
            mp4s = [f for f in files if str(f.get("name", "")).lower().endswith(".mp4")
                    and not f.get("private") and int(f.get("size") or 0) > 100000]
            mp4s.sort(key=lambda f: int(f.get("size") or 0))
            if not mp4s:
                continue
            chosen = mp4s[0]
            media_url = f"https://archive.org/download/{urllib.parse.quote(identifier)}/{urllib.parse.quote(chosen['name'])}"
            media = requests.get(media_url, headers=headers, timeout=60, stream=True)
            if media.status_code != 200:
                continue
            total = 0
            with open(dest_path, "wb") as output:
                for chunk in media.iter_content(1024 * 1024):
                    if not chunk:
                        continue
                    total += len(chunk)
                    if total > 500 * 1024 * 1024:
                        break
                    output.write(chunk)
            if total <= 100000 or total > 500 * 1024 * 1024:
                try:
                    os.remove(dest_path)
                except OSError:
                    pass
                continue
            _write_manifest({
                "source": "internet_archive",
                "identifier": identifier,
                "title": doc.get("title", ""),
                "page_url": f"https://archive.org/details/{identifier}",
                "media_url": media_url,
                "license": verified_license,
                "license_url": metadata.get("licenseurl") or metadata.get("rights"),
                "creator": metadata.get("creator", ""),
                "attribution": metadata.get("creator", ""),
                "downloaded_at": datetime.now(timezone.utc).isoformat(),
                "reuse_allowed": True,
                "derivative_allowed": True,
                "file": os.path.basename(dest_path),
            })
            return True
    except Exception as exc:
        print(f"Internet Archive retrieval notice: {exc}", flush=True)
    return False


def discover_youtube_creative_commons(query, max_results=5):
    """Discover YouTube CC-licensed videos for review; never download them.

    YouTube Data API v3 enforces videoLicense=creativeCommon. A result is a
    discovery lead only: verify the creator's licence/attribution before reuse.
    """
    api_key = os.getenv("YOUTUBE_API_KEY", "").strip()
    if not api_key or not query:
        return []
    try:
        response = requests.get(
            "https://www.googleapis.com/youtube/v3/search",
            params={
                "part": "snippet",
                "type": "video",
                "q": str(query)[:180],
                "videoLicense": "creativeCommon",
                "maxResults": max(1, min(int(max_results), 10)),
                "order": "relevance",
                "safeSearch": "strict",
                "key": api_key,
            },
            headers={"User-Agent": USER_AGENT},
            timeout=15,
        )
        response.raise_for_status()
        items = response.json().get("items", [])
        results = []
        for item in items:
            video_id = (item.get("id") or {}).get("videoId")
            snippet = item.get("snippet") or {}
            if not video_id:
                continue
            results.append({
                "source": "youtube",
                "video_id": video_id,
                "title": snippet.get("title", ""),
                "channel": snippet.get("channelTitle", ""),
                "published_at": snippet.get("publishedAt", ""),
                "page_url": f"https://www.youtube.com/watch?v={video_id}",
                "license_filter": "creativeCommon",
                "downloaded": False,
                "reuse_allowed": "verify_on_video_page",
            })
        return results
    except Exception as exc:
        print(f"YouTube CC discovery notice: {exc}", flush=True)
        return []
