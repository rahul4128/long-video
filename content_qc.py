"""Pre-render content quality gate for policy-configured Long + standalone Short devotional episodes.

This is intentionally heuristic: it catches structural problems before spending
GitHub Actions time on media generation, but it does not claim to predict views.
"""
import hashlib, json, math, os, re, sys
from pathlib import Path

DEVANAGARI = re.compile(r"[\u0900-\u097F]")
def _norm(s):
    return re.sub(r"\s+", " ", str(s or "").strip()).lower()

def _as_dict(value):
    """Accept native objects and JSON-encoded object strings from Make."""
    if isinstance(value, dict):
        return value
    if isinstance(value, str):
        try:
            parsed = json.loads(value)
            return parsed if isinstance(parsed, dict) else {}
        except (TypeError, ValueError):
            return {}
    return {}

_SENT_SPLIT = re.compile(r"(?<=[।!?])\s+|\n+")
_CHECKABLE = re.compile(
    r"[0-9०-९]|अध्याय|श्लोक|पुराण|उपनिषद|वेद|रामायण|महाभारत|गीता|शिलालेख|"
    r"इतिहासकार|पुरातत्व|ASI|यूनेस्को|सदी|ईसा|वर्ष पहले|साल पहले|राजा|वंश|निर्माण|बनवाया"
)
_OVERCLAIM = re.compile(
    r"वैज्ञानिक(ों)?\s*(ने)?\s*(भी)?\s*(सिद्ध|साबित)|विज्ञान\s*(भी)?\s*(हैरान|नहीं समझ|समझा नहीं)|"
    r"100\s*%|सौ प्रतिशत|आज तक कोई नहीं|कोई नहीं जानता|एलियन|साबित हो चुका|पक्का सबूत"
)
_HEDGED = re.compile(r"मान्यता|लोक कथा|कहा जाता|माना जाता|परंपरा|कथा के अनुसार|प्रमाण नहीं")


def fact_check_items(payload, limit=12):
    items = []
    scenes = ((payload.get("long_video") or {}).get("scenes") or [])
    for n, scene in enumerate(scenes, start=1):
        for sent in _SENT_SPLIT.split(str(scene.get("text") or "")):
            sent = sent.strip()
            if len(sent) < 12:
                continue
            if _OVERCLAIM.search(sent):
                items.append({"scene": n, "claim": sent, "risk": "HIGH - overclaim; soften or remove"})
            elif _CHECKABLE.search(sent) and not _HEDGED.search(sent):
                items.append({"scene": n, "claim": sent, "risk": "CHECK - verify source / date / verse"})
    items.sort(key=lambda x: 0 if x["risk"].startswith("HIGH") else 1)
    return items[:limit]


def _merged_seo(payload):
    seo = _as_dict(payload.get("seo_metadata"))
    for k, v in _as_dict(payload.get("seo")).items():
        if v not in (None, "", [], {}) and not seo.get(k):
            seo[k] = v
    return seo


def normalize_episode_social_metadata(payload):
    """Deterministically complete social metadata before the paid-media gate.

    LLM output is not reliable about appending hashtags. Use the episode's
    stable experiment/series slug to create relevant English hashtags, while
    leaving short/missing captions for the validator to reject.
    """
    payload = _as_dict(payload)
    seo = _merged_seo(payload)
    meta = _as_dict(payload.get("_meta"))
    slug = str(meta.get("experiment_id") or meta.get("topic_key") or meta.get("series_id") or "")
    tokens = [
        token for token in re.findall(r"[A-Za-z][A-Za-z0-9]{2,}", slug)
        if not token.isdigit() and token.lower() not in {
            "episode", "series", "video", "short", "long", "daily", "weekly"
        }
    ]
    # Prefer episode-specific tokens; keep hashtags readable and deterministic.
    tags = []
    for token in tokens:
        tag = "#" + token[0].upper() + token[1:]
        if tag.lower() not in {x.lower() for x in tags}:
            tags.append(tag)
        if len(tags) == 3:
            break
    fallback = ["#DevotionalStory", "#IndianMythology", "#DharmaStory"]
    for tag in fallback:
        if len(tags) >= 3:
            break
        if tag.lower() not in {x.lower() for x in tags}:
            tags.append(tag)

    changed = []
    for key, label in (
        ("instagram_caption", "short"),
        ("instagram_long_caption", "long"),
    ):
        caption = str(seo.get(key) or "").strip()
        if len(caption) > 80:
            existing = re.findall(r"#[A-Za-z0-9_]+", caption, flags=re.UNICODE)
            additions = [tag for tag in tags if tag.lower() not in {x.lower() for x in existing}]
            needed = max(0, 3 - len(existing))
            if needed:
                caption = caption.rstrip() + " " + " ".join(additions[:needed])
                seo[key] = caption
                changed.append("instagram_" + label + "_hashtags")
    secondary = list(seo.get("secondaryKeywords") or [])
    if 0 < len(secondary) < 5:
        candidates = [" ".join(tokens[i:i+2]).title() for i in range(0, len(tokens)-1)]
        for candidate in candidates:
            if len(secondary) >= 5:
                break
            if candidate and candidate.lower() not in {str(x).lower() for x in secondary}:
                secondary.append(candidate)
        if len(secondary) > len(seo.get("secondaryKeywords") or []):
            seo["secondaryKeywords"] = secondary
            changed.append("secondary_keywords")
    payload["seo_metadata"] = seo
    return changed


def validate_payload(payload):
    payload = _as_dict(payload)
    seo = _merged_seo(payload)
    long_video = _as_dict(payload.get("long_video"))
    scenes = long_video.get("scenes") or []
    shorts = _as_dict(payload.get("shorts"))
    shorts_scenes = shorts.get("scenes") or []
    title = _norm(seo.get("long_video_title"))
    description = _norm(seo.get("long_video_description"))
    tags = seo.get("tags") or []
    hashtags = seo.get("hashtags") or []
    instagram_short = str(seo.get("instagram_caption") or "").strip()
    instagram_long = str(seo.get("instagram_long_caption") or "").strip()
    thumbnail = _as_dict(payload.get("thumbnail"))
    hook = _norm(thumbnail.get("thumbnailText") or seo.get("thumbnailText"))
    title_variants = seo.get("titleVariants") or []
    thumbnail_concepts = seo.get("thumbnailConcepts") or []
    primary_keyword = _norm(seo.get("primaryKeyword"))
    secondary_keywords = seo.get("secondaryKeywords") or []
    cta = _norm(seo.get("cta"))
    meta = _as_dict(payload.get("_meta"))
    entertainment_angle = _norm(meta.get("entertainment_angle"))
    festival_priority = _norm(meta.get("festival_priority"))
    fun_with_fact_angle = _norm(meta.get("fun_with_fact_angle"))
    content_role = _norm(meta.get("content_role"))
    experiment_hypothesis = _norm(meta.get("experiment_hypothesis"))
    next_episode_angle = _norm(meta.get("next_episode_angle"))
    retention_adaptation = _norm(meta.get("retention_adaptation"))
    experiment_id = _norm(meta.get("experiment_id"))
    shorts_funnel_hook = _norm(meta.get("shorts_funnel_hook"))
    long_video_continuation = _norm(meta.get("long_video_continuation"))
    issues, warnings = [], []
    try:
        from hindi_text import has_latin
        if has_latin(title):
            warnings.append("title_contains_latin_letters")
        latin_scenes = [i + 1 for i, sc in enumerate(scenes) if has_latin((sc or {}).get("text", ""))]
        if latin_scenes:
            warnings.append(f"latin_words_in_narration_scenes_{latin_scenes}_auto_converted")
        if has_latin(hook):
            warnings.append("thumbnail_text_contains_latin_auto_replaced")
    except Exception:
        pass

    if os.getenv("REQUIRE_INDEPENDENT_QA", "false").strip().lower() in ("1", "true", "yes"):
        qa_decision = str(meta.get("independent_qa_decision") or "").strip().upper()
        if qa_decision != "PASS":
            issues.append(f"independent_qa_not_pass:{qa_decision or 'MISSING'}")

    if not scenes:
        issues.append("no_long_video_scenes")
    if not title:
        issues.append("missing_title")
    if len(title) > 100:
        warnings.append("title_over_100_chars")
    if not description:
        warnings.append("missing_description")
    if not tags:
        warnings.append("missing_seo_tags")
    if not hashtags:
        warnings.append("missing_hashtags")
    # Both Instagram formats are required before media credits are spent.
    # Captions are English, episode-specific, and separate for Short vs Long.
    if len(instagram_short) <= 80:
        issues.append("instagram_short_caption_missing_or_too_short")
    if len(instagram_long) <= 100:
        issues.append("instagram_long_caption_missing_or_too_short")
    if re.search(r"[\u0900-\u097F]", instagram_short):
        issues.append("instagram_short_caption_must_be_english")
    if re.search(r"[\u0900-\u097F]", instagram_long):
        issues.append("instagram_long_caption_must_be_english")
    if len(re.findall(r"(?<!\w)#[\w]+", instagram_short, flags=re.UNICODE)) < 3:
        issues.append("instagram_short_caption_needs_episode_hashtags")
    if len(re.findall(r"(?<!\w)#[\w]+", instagram_long, flags=re.UNICODE)) < 3:
        issues.append("instagram_long_caption_needs_episode_hashtags")
    if len(hashtags) > 8:
        warnings.append("too_many_hashtags")
    if not hook:
        warnings.append("missing_thumbnail_hook")
    elif len(hook.split()) > 5:
        warnings.append("thumbnail_hook_too_long")
    if len(title_variants) != 3:
        warnings.append("title_variants_should_be_exactly_3")
    elif len({_norm(x) for x in title_variants if x}) < 3:
        warnings.append("title_variants_are_not_materially_distinct")
    if len(thumbnail_concepts) != 3:
        warnings.append("thumbnail_concepts_should_be_exactly_3")
    if not primary_keyword:
        warnings.append("missing_primary_keyword")
    if not (5 <= len(secondary_keywords) <= 10):
        warnings.append("secondary_keywords_should_be_5_to_10")
    if not cta:
        warnings.append("missing_story_specific_cta")
    if not entertainment_angle:
        warnings.append("missing_entertainment_angle")
    if not fun_with_fact_angle:
        warnings.append("missing_fun_with_fact_angle")
    if festival_priority in ("high", "medium") and not meta.get("festival_angle"):
        warnings.append("festival_priority_without_festival_angle")
    valid_content_roles = {"discovery", "retention", "conversion", "loyalty", "authority"}
    if content_role not in valid_content_roles:
        issues.append("missing_or_invalid_content_role")
    if not experiment_hypothesis:
        warnings.append("missing_experiment_hypothesis")
    if not next_episode_angle:
        warnings.append("missing_viewer_journey_next_episode")
    if not retention_adaptation:
        warnings.append("missing_retention_adaptation")
    if not experiment_id:
        warnings.append("missing_experiment_id")
    if not shorts_funnel_hook:
        warnings.append("missing_shorts_funnel_hook")
    if not long_video_continuation:
        warnings.append("missing_long_video_continuation")
    if cta and not any(token in cta for token in ("सब्सक्राइब", "subscribe", "कमेंट", "comment", "share", "शेयर")):
        warnings.append("cta_has_no_engagement_or_subscribe_signal")
    if scenes:
        texts = [_norm(s.get("text") or s.get("narration_chunk")) for s in scenes]
        empty = sum(not t for t in texts)
        if empty:
            issues.append(f"{empty}_scenes_missing_narration")
        nonempty = [t for t in texts if t]
        repeated = 0
        for i, t in enumerate(nonempty):
            if len(t.split()) < 7:
                warnings.append(f"scene_{i+1}_narration_very_short")
            if i and t == nonempty[i-1]:
                repeated += 1
        if repeated:
            issues.append("consecutive_duplicate_narration")
        strict_missing = [str(i + 1) for i, s in enumerate(scenes) if s.get("visualStrict") and not s.get("visualEntities")]
        if strict_missing:
            issues.append("strict_visual_scene_missing_entity:" + ",".join(strict_missing))
        if len(scenes) != 6:
            issues.append(f"long_scene_count_must_be_6:{len(scenes)}")
    if len(shorts_scenes) != 5:
        issues.append(f"short_scene_count_must_be_5:{len(shorts_scenes)}")

    all_scene_text = " ".join(_norm(s.get("text") or s.get("narration_chunk")) for s in scenes)
    words = all_scene_text.split() if all_scene_text else []
    short_words = sum(len(str(scene.get("text") or scene.get("narration_chunk") or "").split()) for scene in shorts_scenes)
    # The Long contract is episode-driven: metadata selects the intended runtime
    # and voice pace; QC derives the word range from those values. Bounds are
    # environment-configurable so policy changes do not require code edits.
    pacing = _as_dict(meta.get("narration_pacing"))
    def _env_number(name, default):
        try:
            return float(os.getenv(name, default))
        except (TypeError, ValueError):
            return float(default)

    min_minutes = _env_number("LONG_MIN_TARGET_MINUTES", 6.0)
    max_minutes = _env_number("LONG_MAX_TARGET_MINUTES", 10.0)
    min_wpm = _env_number("LONG_MIN_WPM", 110)
    max_wpm = _env_number("LONG_MAX_WPM", 160)
    default_wpm = _env_number("LONG_DEFAULT_WPM", 130)
    tolerance = _env_number("LONG_WORD_TOLERANCE", 0.15)
    if not (0 < min_minutes < max_minutes and 0 < min_wpm < max_wpm and 0 <= tolerance < 0.5):
        issues.append("invalid_long_duration_policy_environment")
        min_minutes, max_minutes, min_wpm, max_wpm, default_wpm, tolerance = 6.0, 10.0, 110.0, 160.0, 130.0, 0.15

    try:
        words_per_minute = float(pacing.get("words_per_minute", default_wpm))
    except (TypeError, ValueError):
        words_per_minute = default_wpm
    try:
        requested_minutes = float(meta.get("target_duration_minutes") or 0)
    except (TypeError, ValueError):
        requested_minutes = 0
    original_wpm = words_per_minute
    original_minutes = requested_minutes
    duration_mode = "declared"

    if not (min_wpm <= words_per_minute <= max_wpm):
        words_per_minute = default_wpm
        warnings.append("narration_pace_normalized_to_configured_range")
    if requested_minutes <= 0:
        requested_minutes = len(words) / words_per_minute if words else min_minutes
        duration_mode = "inferred_from_narration"
        warnings.append("target_duration_inferred_from_actual_narration")
    if not (min_minutes <= requested_minutes <= max_minutes):
        if duration_mode == "inferred_from_narration":
            requested_minutes = min_minutes if requested_minutes < min_minutes else max_minutes
            warnings.append("inferred_runtime_clamped_to_configured_target_window")
        else:
            issues.append(f"target_duration_outside_configured_range:{requested_minutes}:{min_minutes}_{max_minutes}")

    # First adapt speaking pace to the requested runtime. If that pace would
    # leave the supported natural-voice range, adapt runtime instead. If neither
    # can fit the actual script, fail before spending media-generation credits.
    if words and min_minutes <= requested_minutes <= max_minutes:
        required_wpm = len(words) / requested_minutes
        if min_wpm <= required_wpm <= max_wpm:
            if abs(required_wpm - words_per_minute) > 0.5:
                words_per_minute = round(required_wpm)
                duration_mode = "adapted_voice_pace"
                warnings.append("voice_pace_adapted_to_actual_narration")
        else:
            if os.getenv("LOCK_REQUESTED_DURATION", "false").strip().lower() in ("1", "true", "yes"):
                issues.append(
                    f"long_narration_cannot_fit_locked_runtime_and_voice_range:{len(words)}:"
                    f"requested_{requested_minutes}_minutes_at_{min_wpm}_{max_wpm}_wpm"
                )
            else:
                fitted_minutes = len(words) / min_wpm if required_wpm < min_wpm else len(words) / max_wpm
                if min_minutes <= fitted_minutes <= max_minutes:
                    requested_minutes = round(fitted_minutes, 2)
                    words_per_minute = min_wpm if required_wpm < min_wpm else max_wpm
                    duration_mode = "adapted_target_duration"
                    warnings.append("target_duration_adapted_to_actual_narration")
                else:
                    issues.append(
                        f"long_narration_cannot_fit_configured_runtime_and_voice_range:{len(words)}:"
                        f"{min_minutes}_{max_minutes}_minutes_at_{min_wpm}_{max_wpm}_wpm"
                    )

    pacing = dict(pacing)
    pacing["words_per_minute"] = int(round(words_per_minute))
    meta["narration_pacing"] = pacing
    meta["target_duration_minutes"] = requested_minutes
    min_long_words = math.floor(requested_minutes * words_per_minute * (1 - tolerance)) if requested_minutes > 0 else 0
    max_long_words = math.ceil(requested_minutes * words_per_minute * (1 + tolerance)) if requested_minutes > 0 else 0
    # Gemini TTS does not reliably obey requested WPM. Guarantee the configured
    # minimum-runtime floor even at the fastest supported natural narration rate
    # before spending TTS/image credits.
    absolute_min_long_words = math.ceil(min_minutes * max_wpm)
    if words and len(words) < absolute_min_long_words:
        issues.append(
            f"long_narration_below_absolute_runtime_word_floor:{len(words)}:"
            f"minimum_{absolute_min_long_words}_words_for_{min_minutes:g}_minutes_at_{max_wpm:g}_wpm"
        )
    estimated_minutes = round(len(words) / words_per_minute, 2) if words_per_minute else 0
    min_long_words = math.floor(requested_minutes * words_per_minute * 0.85) if requested_minutes > 0 else 0
    max_long_words = math.ceil(requested_minutes * words_per_minute * 1.15) if requested_minutes > 0 else 0
    if all_scene_text and duration_mode in ("declared", "adapted_to_actual_narration", "adapted_voice_pace", "adapted_target_duration", "inferred_from_narration"):
        if not (min_long_words <= len(words) <= max_long_words):
            issues.append(
                f"long_narration_outside_dynamic_range:{len(words)}:"
                f"expected_{min_long_words}_{max_long_words}_words_for_"
                f"{requested_minutes}_minutes"
            )
        ngrams = {}
        for i in range(max(0, len(words) - 5)):
            gram = " ".join(words[i:i+6])
            ngrams[gram] = ngrams.get(gram, 0) + 1
        repeated_ngrams = sum(1 for v in ngrams.values() if v > 1)
        if repeated_ngrams >= 3:
            warnings.append("repeated_six_word_phrases_detected")
    if shorts_scenes:
        if not (70 <= short_words <= 110):
            issues.append(f"short_narration_outside_70_110_words:{short_words}")
        short_text = " ".join(str(scene.get("text") or scene.get("narration_chunk") or "") for scene in shorts_scenes)
        if re.search(r"(?i)\\b(?:subscribe|follow)\\b|सब्सक्राइब|फॉलो", short_text):
            issues.append("platform_specific_cta_in_reusable_short")

    filler = ("आज की इस वीडियो में", "नमस्कार दोस्तों", "स्वागत है दोस्तों", "इस वीडियो में हम जानेंगे", "आज हम जानेंगे")
    if any(x in _norm(s.get("text")) for s in scenes for x in filler):
        warnings.append("generic_intro_filler_detected")

    risky = [i for i in fact_check_items(payload) if i["risk"].startswith("HIGH")]
    if risky:
        warnings.append(f"fact_overclaim_in_scenes_{','.join(str(i['scene']) for i in risky)}")

    report = {
        "ok": not issues,
        "warnings": warnings,
        "issues": issues,
        "sceneCount": len(scenes),
        "shortSceneCount": len(shorts_scenes),
        "longNarrationWords": len(all_scene_text.split()) if all_scene_text else 0,
        "shortNarrationWords": short_words,
        "instagramShortCaptionChars": len(instagram_short),
        "instagramLongCaptionChars": len(instagram_long),
        "targetLongMinutes": [round(min_long_words / words_per_minute, 2), round(max_long_words / words_per_minute, 2)],
        "targetLongSeconds": [int(min_long_words / words_per_minute * 60), int(max_long_words / words_per_minute * 60)],
        "estimatedLongMinutes": estimated_minutes,
        "wordsPerMinute": words_per_minute,
        "requestedLongMinutes": requested_minutes or None,
        "durationMode": duration_mode,
        "originalRequestedLongMinutes": original_minutes or None,
        "originalWordsPerMinute": original_wpm,
        "dynamicWordRange": [min_long_words, max_long_words],
        "absoluteMinimumLongWords": absolute_min_long_words,
        "hasHindi": any(DEVANAGARI.search(str(s.get("text") or "")) for s in scenes),
        "entertainmentAngle": entertainment_angle,
        "festivalPriority": festival_priority,
        "funWithFactAngle": fun_with_fact_angle,
        "contentRole": content_role,
        "retentionAdaptation": retention_adaptation,
        "experimentId": experiment_id,
        "shortsFunnelHook": shorts_funnel_hook,
        "longVideoContinuation": long_video_continuation,
    }
    return report

def main():
    raw = os.environ.get("DISPATCH_PAYLOAD", "").strip()
    payload = json.loads(raw) if raw else {}
    social_changes = normalize_episode_social_metadata(payload)
    report = validate_payload(payload)
    if social_changes:
        report["warnings"].append("social_metadata_normalized:" + ",".join(social_changes))
    os.makedirs("out", exist_ok=True)
    # Persist normalized episode metadata so every downstream stage consumes
    # the exact payload that passed this preflight gate.
    replay_path = Path("out/replay_inputs.json")
    if replay_path.is_file():
        replay_doc = json.loads(replay_path.read_text(encoding="utf-8"))
        replay_doc["payload"] = json.dumps(payload, ensure_ascii=False, separators=(",", ":"))
        replay_doc["payload_sha256"] = hashlib.sha256(replay_doc["payload"].encode("utf-8")).hexdigest()
        replay_path.write_text(json.dumps(replay_doc, ensure_ascii=False), encoding="utf-8")
    with open("out/content_qc_report.json", "w", encoding="utf-8") as f:
        json.dump(report, f, ensure_ascii=False, indent=2)
    print(json.dumps(report, ensure_ascii=False, indent=2))
    if not report["ok"]:
        sys.exit(1)

if __name__ == "__main__":
    main()
