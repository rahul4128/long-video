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
        "A devotional painting or statue depicting Lord Krishna, the Hindu deity, blue-skinned, with a peacock feather or flute.",
        "A statue or painting of Gautama Buddha, the Buddhist spiritual teacher.",
        "A generic Indian man or warrior, not a deity.",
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
    "arjuna": [
        "A depiction of Arjuna, the adult Pandava warrior prince from the Mahabharata, holding a bow on a battlefield.",
        "A devotional painting or statue depicting Lord Krishna, the Hindu deity, with a flute and peacock feather.",
        "A statue or painting of Gautama Buddha, the Buddhist spiritual teacher.",
    ],
}
# CLIP cosine similarities are not probabilities. Require both a minimum
# positive score and a clear margin over the strongest competing depiction.
MIN_SCORE = float(os.getenv("VISUAL_IDENTITY_MIN_SCORE", "22.0"))
MIN_MARGIN = float(os.getenv("VISUAL_IDENTITY_MIN_MARGIN", "3.5"))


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


def verify_named_identity(path, *texts, scorer=None):
    """Return a structured verdict for the image bytes at path.

    Non-named scenes are not in scope. Named identities without a supported
    contrastive prompt, model errors, and ambiguous scores are rejected.
    """
    requirements = extract_visual_requirements(*texts)
    entities = requirements.get("entities") or []
    if not entities:
        return {"required": False, "verified": True, "reason": "no_named_identity"}
    image_path = Path(path)
    if not image_path.is_file():
        return {"required": True, "verified": False, "reason": "image_missing"}
    unsupported = [entity for entity in entities if entity not in IDENTITY_PROMPTS]
    if unsupported:
        return {"required": True, "verified": False,
                "reason": "identity_not_supported_by_verifier", "entities": entities}
    score_fn = scorer or _score_image
    results = {}
    try:
        for entity in entities:
            prompts = IDENTITY_PROMPTS[entity]
            scores = [float(x) for x in score_fn(str(image_path), prompts)]
            if len(scores) != len(prompts):
                raise ValueError("verifier returned an unexpected score count")
            expected, *alternatives = scores
            rival = max(alternatives)
            results[entity] = {"expected_score": expected, "strongest_rival_score": rival,
                               "margin": expected - rival}
            if expected < MIN_SCORE:
                return {"required": True, "verified": False,
                        "reason": "identity_score_below_threshold", "entities": entities,
                        "scores": results}
            if expected - rival < MIN_MARGIN:
                return {"required": True, "verified": False,
                        "reason": "identity_ambiguous_or_mismatch", "entities": entities,
                        "scores": results}
    except Exception as exc:
        return {"required": True, "verified": False,
                "reason": "identity_verifier_unavailable", "error": str(exc),
                "entities": entities, "scores": results}
    return {"required": True, "verified": True, "reason": "contrastive_identity_match",
            "entities": entities, "scores": results}
