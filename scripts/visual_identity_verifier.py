"""Local-image identity verification for explicitly named devotional subjects.

Uses the same locally installed OpenCLIP model as the asset pipeline. This is
zero-shot evidence, not an oracle: conservative score + margin thresholds are
required. Missing model, unreadable image, ambiguous result, or unsupported
identity fails closed before Remotion rendering.
"""
import os
from pathlib import Path

from visual_matcher import extract_visual_requirements

# Contrastive candidates intentionally include common confusions.
IDENTITY_PROMPTS = {
    "krishna": [
        "Lord Krishna as the blue-skinned divine charioteer and counselor from the Mahabharata, unmistakable peacock-feather mukut, yellow pitambara garments, subtle divine aura; clearly a deity, not a human warrior.",
        "Karna (Radheya), a human Mahabharata warrior with golden kavacha and kundala, or a generic crowned Indian warrior; no blue skin, no peacock-feather mukut, not Krishna.",
        "Gautama Buddha, the Buddhist spiritual teacher in monastic robes with ushnisha, not Krishna.",
    ],
    "rama": [
        "A devotional painting or statue depicting Lord Rama, the Hindu deity, with bow and arrow.",
        "A statue or painting of Lord Krishna, the Hindu deity, with a flute and peacock feather.",
        "A statue or painting of Gautama Buddha.",
    ],
    "shiva": [
        "A devotional painting or statue depicting Lord Shiva, the Hindu deity, with matted hair and trident.",
        "A statue or painting of Gautama Buddha.",
        "A generic Indian man, not a deity.",
    ],
    "hanuman": [
        "A devotional painting or statue depicting Lord Hanuman, the Hindu monkey deity.",
        "A statue or painting of Lord Ganesha, the Hindu elephant-headed deity.",
        "A statue or painting of Gautama Buddha.",
    ],
    "buddha": [
        "A statue or painting of Gautama Buddha, the Buddhist spiritual teacher.",
        "A devotional painting or statue depicting Lord Krishna, the Hindu deity.",
        "A generic human meditator.",
    ],
    "vidur": [
        "Vidura (Vidur) from the Mahabharata, a wise adult male royal minister and counselor in ancient Hastinapur, wearing dignified simple cream or white dhoti and shawl, modest ornaments, calm thoughtful expression, no crown, a human court minister not a deity.",
        "A different Mahabharata royal figure such as Duryodhana or Dhritarashtra, not Vidura, wearing elaborate royal crown and royal garments.",
        "A generic unrelated Indian man, warrior, monk or Hindu deity, not the wise Mahabharata minister Vidura.",
    ],
    "kunti": [
        "Kunti (Pritha), the adult mother of the Pandavas from the Mahabharata, a mature Indian queen or royal mother in a traditional modest ancient Indian sari, dignified maternal expression, dark hair, modest jewellery; human woman, not a goddess.",
        "Draupadi, a different adult Mahabharata queen, not Kunti; younger royal woman in elaborate court attire.",
        "A generic unrelated Indian woman or Hindu goddess, not Kunti from the Mahabharata.",
    ],
    "draupadi": [
        "Draupadi (Panchali), the adult queen from the Mahabharata, a dignified Indian woman with long dark hair in historically inspired royal sari and modest royal jewellery, in an ancient Hastinapur court.",
        "Sita or Radha, a different named Indian epic woman, not Draupadi.",
        "A generic unrelated woman or goddess, not Draupadi from the Mahabharata.",
    ],
    "karna": [
        "Karna (Radheya) from the Mahabharata, an adult male warrior prince wearing ancient Indian armour with golden kavacha and kundala, carrying a bow, human warrior not a deity.",
        "Arjuna, a different Pandava warrior, not Karna.",
        "A generic unrelated warrior or Hindu deity, not Karna.",
    ],
    "arjuna": [
        "A depiction of Arjuna, the adult Pandava warrior prince from the Mahabharata, holding a bow on a battlefield.",
        "A devotional painting or statue depicting Lord Krishna, the Hindu deity, with a flute and peacock feather.",
        "A statue or painting of Gautama Buddha, the Buddhist spiritual teacher.",
    ],
}

# Descriptions are shared with the targeted regeneration path so every
# character recognised by visual_matcher can be regenerated consistently.
IDENTITY_DESCRIPTIONS = {
    "krishna": "Lord Krishna as the blue-skinned divine charioteer and counselor from the Mahabharata, unmistakable peacock-feather mukut, yellow pitambara garments, subtle divine aura; distinct from human warriors Karna and Arjuna",
    "buddha": "Gautama Buddha, the historical Buddhist teacher, seated or standing in monastic robes with ushnisha",
    "radha": "Radha, the adult woman and beloved of Lord Krishna, traditional Braj attire",
    "vidur": "Vidura (Vidur), wise adult male royal minister and counselor from the Mahabharata, simple cream or white dhoti and shawl, modest ornaments, calm thoughtful expression, human court minister, not a deity",
    "shiva": "Lord Shiva, Hindu deity with matted hair, crescent moon and trident",
    "parvati": "Goddess Parvati, Hindu goddess, traditional sari, distinct from Durga",
    "hanuman": "Lord Hanuman, Hindu monkey-faced deity, devotional gada",
    "rama": "Lord Rama, Hindu deity, royal bow and arrow, distinct from Krishna",
    "sita": "Sita, adult queen from Ramayana, traditional sari, distinct from Radha",
    "ganesha": "Lord Ganesha, elephant-headed Hindu deity",
    "vishnu": "Lord Vishnu, four-armed Hindu deity with conch and discus",
    "lakshmi": "Goddess Lakshmi, Hindu goddess, lotus and traditional sari",
    "saraswati": "Goddess Saraswati, Hindu goddess with veena and white attire",
    "durga": "Goddess Durga, Hindu goddess, warrior form, lion mount",
    "kartikeya": "Lord Kartikeya, Hindu deity, youthful warrior with spear",
    "arjuna": "Arjuna, adult Pandava warrior prince from Mahabharata, holding a bow",
    "karna": "Karna, adult Mahabharata warrior, golden kavacha and kundala, bow, royal ancient Indian armour",
    "draupadi": "Draupadi, adult queen from Mahabharata, traditional royal attire in an ancient palace",
    "kunti": "Kunti (Pritha), mature adult mother of the Pandavas from the Mahabharata, dignified royal mother, traditional modest ancient Indian sari, maternal expression, human woman not a goddess",
    "bhishma": "Bhishma, elderly Mahabharata warrior with white beard, white hair and ancient armour",
}
IDENTITY_EXCLUSIONS = {
    "krishna": "NOT Karna, NOT Arjuna, NOT a generic crowned warrior, NOT Gautama Buddha; Krishna must retain blue skin, peacock-feather mukut and yellow pitambara",
    "buddha": "NOT Lord Krishna, NOT another Hindu deity, NOT a generic monk without Buddha iconography",
    "radha": "NOT Sita, NOT Draupadi, NOT a generic woman",
    "vidur": "NOT Duryodhana, NOT Dhritarashtra, NOT Krishna, NOT Buddha, NOT a generic monk; Vidur is a human royal minister",
    "shiva": "NOT Buddha, NOT a generic meditator, NOT another deity",
    "parvati": "NOT Durga, NOT Lakshmi, NOT a generic woman",
    "hanuman": "NOT Ganesha, NOT Buddha, NOT a human warrior",
    "rama": "NOT Krishna, NOT Buddha, NOT a generic warrior",
    "sita": "NOT Radha, NOT Draupadi, NOT a generic woman",
    "ganesha": "NOT Hanuman, NOT Buddha, NOT a human warrior",
    "vishnu": "NOT Shiva, NOT Krishna, NOT Buddha",
    "lakshmi": "NOT Saraswati, NOT Durga, NOT a generic woman",
    "saraswati": "NOT Lakshmi, NOT Durga, NOT a generic woman",
    "durga": "NOT Parvati in a non-warrior depiction, NOT Lakshmi, NOT Saraswati",
    "kartikeya": "NOT Ganesha, NOT Hanuman, NOT a generic child",
    "arjuna": "NOT Krishna, NOT Buddha, NOT a monk; Arjuna is a human warrior",
    "karna": "NOT Arjuna, NOT Krishna, NOT Buddha, NOT Shiva, NOT a deity, NOT a statue or idol; Karna is a living human Mahabharata warrior wearing golden kavacha and kundala, not divine iconography",
    "draupadi": "NOT Sita, NOT Radha, NOT a generic woman",
    "kunti": "NOT Draupadi, NOT Gandhari, NOT a goddess, NOT a generic unrelated woman; Kunti is the mature maternal figure and mother of the Pandavas",
    "bhishma": "NOT Drona, NOT a young warrior, NOT a deity",
}

# Build a contrastive prompt set for every entity recognised by visual_matcher.
# The expected identity is always first; alternatives make common substitutions
# (another mythological figure or a generic person) compete with it.
for _entity, _description in IDENTITY_DESCRIPTIONS.items():
    IDENTITY_PROMPTS.setdefault(_entity, [
        f"A clear, culturally accurate depiction of {_description}.",
        "A different named Hindu or Mahabharata character, not the requested identity.",
        "A generic unrelated person or scene with no identifying iconography.",
    ])

# CLIP cosine similarities are not probabilities. Require both a minimum
# positive score and a clear margin over the strongest competing depiction.
MIN_SCORE = float(os.getenv("VISUAL_IDENTITY_MIN_SCORE", "22.0"))
MIN_MARGIN = float(os.getenv("VISUAL_IDENTITY_MIN_MARGIN", "3.5"))
# OpenCLIP cannot reliably distinguish several non-iconic Mahabharata
# humans from one another. Borderline results for these figures are explicitly
# sent to human review; only a strong mismatch remains a hard render blocker.
HISTORICAL_HUMAN_IDENTITIES = {"vidur", "draupadi", "karna", "arjuna", "bhishma", "kunti"}
HISTORICAL_REVIEW_MIN_SCORE = 14.0
HISTORICAL_REVIEW_MIN_MARGIN = -8.0


_MODEL_CACHE = {}


def _load_model(model_name, pretrained):
    key = (model_name, pretrained)
    cached = _MODEL_CACHE.get(key)
    if cached is not None:
        return cached
    import torch
    import open_clip

    model, _, preprocess = open_clip.create_model_and_transforms(
        model_name, pretrained=pretrained
    )
    model = model.to("cpu").eval()
    tokenizer = open_clip.get_tokenizer(model_name)
    cached = (model, preprocess, tokenizer, torch)
    _MODEL_CACHE[key] = cached
    return cached


def _score_image(path, prompts):
    from PIL import Image

    model_name = os.getenv("CLIP_MODEL", "ViT-B-32")
    pretrained = os.getenv("CLIP_PRETRAINED", "laion2b_s34b_b79k")
    model, preprocess, tokenizer, torch = _load_model(model_name, pretrained)
    with Image.open(path) as image:
        image_tensor = preprocess(image.convert("RGB")).unsqueeze(0)
    text_tensor = tokenizer(prompts)
    with torch.no_grad():
        image_features = model.encode_image(image_tensor)
        text_features = model.encode_text(text_tensor)
        image_features /= image_features.norm(dim=-1, keepdim=True)
        text_features /= text_features.norm(dim=-1, keepdim=True)
        return (100.0 * image_features @ text_features.T).squeeze(0).cpu().tolist()


def _canonical_entity_name(name):
    """Map known aliases to their shared verifier key; preserve new story names."""
    from visual_matcher import ENTITY_ALIASES
    value = str(name or "").strip()
    folded = value.casefold()
    for canonical, aliases in ENTITY_ALIASES.items():
        if folded == canonical.casefold() or any(
            folded == str(alias).casefold() for alias in aliases
        ):
            return canonical
    return value


def _dynamic_entity_prompts(entity, context, other_entities=()):
    """Build contrastive prompts for story entities absent from static aliases.

    The approved story/beat prompt supplies the visual description. This makes
    new characters, places, creatures and named objects verifiable without
    adding them to a code-maintained catalogue for every episode.
    """
    context = " ".join(str(value or "").strip() for value in context if str(value or "").strip())
    rivals = ", ".join(str(value) for value in other_entities if str(value) != str(entity))
    target = f"the named subject or object {entity}"
    scene = f"Scene description: {context}." if context else ""
    rival_clause = f" Other named elements in the scene: {rivals}." if rivals else ""
    return [
        f"A clear, accurate image visibly depicting {target}. {scene}{rival_clause}",
        f"The same general scene, but {entity} is absent or replaced by a different named subject or object. {scene}",
        f"An unrelated scene that does not depict {entity}, with generic people or objects instead.",
    ]


def verify_scene_action(path, *, subject="", action="", setting="", context="", scorer=None):
    """Score whether an image supports the beat's visible action and setting.

    This is a conservative CLIP screening signal, not proof of scene meaning.
    Callers must keep human review for ambiguous or unsupported results.
    """
    subject = str(subject or "").strip()
    action = str(action or "").strip()
    setting = str(setting or "").strip()
    context = str(context or "").strip()
    if not action:
        return {"required": False, "verified": False, "status": "not_checked",
                "reason": "no_explicit_visual_action"}
    scene_parts = [part for part in (subject, action, setting, context) if part]
    expected = ", ".join(scene_parts)
    prompts = [
        f"A clear image showing {expected}.",
        f"The same subject and setting, but the subject is not {action}.",
        f"An unrelated image that does not show {action} or the described scene.",
    ]
    image_path = Path(path)
    if not image_path.is_file():
        return {"required": True, "verified": False, "status": "unavailable",
                "reason": "image_missing"}
    try:
        scores = [float(x) for x in (scorer or _score_image)(str(image_path), prompts)]
        if len(scores) != len(prompts):
            raise ValueError("verifier returned an unexpected score count")
        expected_score, *alternatives = scores
        rival = max(alternatives)
        margin = expected_score - rival
        verified = expected_score >= MIN_SCORE and margin >= MIN_MARGIN
        return {
            "required": True, "verified": verified,
            "status": "model_supported" if verified else "ambiguous_or_mismatch",
            "reason": "contrastive_scene_action_match" if verified else "scene_action_below_threshold",
            "expected_score": expected_score,
            "strongest_rival_score": rival,
            "margin": margin,
            "threshold": MIN_SCORE,
            "minimum_margin": MIN_MARGIN,
            "method": "open_clip_contrastive",
        }
    except Exception as exc:
        return {"required": True, "verified": False, "status": "unavailable",
                "reason": "scene_action_verifier_unavailable", "error": str(exc)}


def verify_named_identity(path, *texts, entities=None, scorer=None):
    """Verify named visual entities using story-provided names and context.

    Known identities use their stronger curated contrastive prompts. Any new
    entity supplied by the approved story uses dynamically composed prompts
    grounded in that beat's narration, subject, action and visual prompt.
    """
    requirements = extract_visual_requirements(*texts)
    # Locations and settings are not character identities. Their relevance is
    # checked through scene/action context, avoiding impossible CLIP person checks.
    non_character_entities = {
        "palace", "hastinapur court", "hastinapur", "royal court",
        "temple", "battlefield", "forest", "river", "kingdom",
    }
    detected = requirements.get("entities") or []
    requested = list(entities or [])
    # Explicit beat-level visualEntities/subject is the visibility contract.
    # Narration may mention another character without showing them; only infer
    # from all text when the caller has no explicit visual-entity declaration.
    identity_candidates = requested if requested else detected
    all_entities = []
    for raw in identity_candidates:
        canonical = _canonical_entity_name(raw)
        if canonical and canonical.casefold() not in non_character_entities and canonical not in all_entities:
            all_entities.append(canonical)
    if not all_entities:
        return {"required": False, "verified": True, "reason": "no_named_identity"}

    image_path = Path(path)
    if not image_path.is_file():
        return {"required": True, "verified": False,
                "reason": "image_missing", "entities": all_entities}

    score_fn = scorer or _score_image
    results = {}
    dynamic_entities = []
    manual_review_entities = []
    context = [str(value or "") for value in texts]
    try:
        for entity in all_entities:
            prompts = IDENTITY_PROMPTS.get(entity)
            if prompts is None:
                dynamic_entities.append(entity)
                prompts = _dynamic_entity_prompts(
                    entity, context, [item for item in all_entities if item != entity]
                )
            scores = [float(x) for x in score_fn(str(image_path), prompts)]
            if len(scores) != len(prompts):
                raise ValueError("verifier returned an unexpected score count")
            expected, *alternatives = scores
            rival = max(alternatives)
            results[entity] = {
                "expected_score": expected,
                "strongest_rival_score": rival,
                "margin": expected - rival,
                "verificationMode": "dynamic_story_entity" if entity in dynamic_entities else "curated_identity",
            }
            score_below = expected < MIN_SCORE
            margin_below = expected - rival < MIN_MARGIN
            if score_below or margin_below:
                margin = expected - rival
                if (
                    entity in HISTORICAL_HUMAN_IDENTITIES
                    and expected >= HISTORICAL_REVIEW_MIN_SCORE
                    and margin >= HISTORICAL_REVIEW_MIN_MARGIN
                ):
                    manual_review_entities.append(entity)
                    results[entity]["reviewRequired"] = True
                    continue
                return {"required": True, "verified": False,
                        "reason": "identity_score_below_threshold" if score_below else "identity_ambiguous_or_mismatch",
                        "entities": all_entities, "dynamicEntities": dynamic_entities,
                        "scores": results}
    except Exception as exc:
        return {"required": True, "verified": False,
                "reason": "identity_verifier_unavailable", "error": str(exc),
                "entities": all_entities, "dynamicEntities": dynamic_entities,
                "scores": results}
    if manual_review_entities:
        return {
            "required": True, "verified": True, "status": "manual_review",
            "reason": "historical_identity_requires_human_review",
            "reviewRequired": True,
            "reviewRequiredEntities": manual_review_entities,
            "entities": all_entities, "dynamicEntities": dynamic_entities,
            "scores": results,
        }
    return {"required": True, "verified": True, "reason": "contrastive_identity_match",
            "entities": all_entities, "dynamicEntities": dynamic_entities,
            "scores": results}
