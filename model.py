from pathlib import Path
import os
from contextlib import contextmanager
from typing import Optional

import torch
import torch.nn.functional as F
from PIL import Image
from transformers import CLIPModel, CLIPProcessor

try:
    from pillow_heif import register_heif_opener

    register_heif_opener()
except Exception:
    pass

CATEGORIES = ["animals", "landscapes", "people", "objects", "vehicles"]
DEFAULT_CATEGORY = "others"

_CATEGORY_PROMPTS = {
    "animals": [
        "a photo of an animal",
        "a close-up photo of a pet",
        "a wildlife photo",
    ],
    "landscapes": [
        "a photo of a landscape",
        "a scenic outdoor view",
        "a nature or cityscape scene",
    ],
    "people": [
        "a portrait photo of a person",
        "a photo focused on a human face",
        "a person standing or posing for a photo",
    ],
    "objects": [
        "a photo of an everyday object",
        "a product photo of an item",
        "a close-up of a household object",
    ],
    "vehicles": [
        "a photo of a vehicle",
        "a car, bike, bus, train, or truck",
        "transportation in a photo",
    ],
}
_DEVICE = "cuda" if torch.cuda.is_available() else "cpu"
_CACHE_DIR = Path(__file__).resolve().parent / ".hf_cache_live"
_CACHE_DIR.mkdir(parents=True, exist_ok=True)
Image.MAX_IMAGE_PIXELS = int(os.environ.get("MAX_IMAGE_PIXELS", "178956970"))
_PROXY_KEYS = [
    "HTTP_PROXY",
    "HTTPS_PROXY",
    "ALL_PROXY",
    "http_proxy",
    "https_proxy",
    "all_proxy",
]

_model = None
_processor = None
_load_attempted = False
_last_error = ""
_MAX_INFERENCE_DIM = int(os.environ.get("MAX_INFERENCE_DIM", "1600"))
_text_features = None


def _is_broken_proxy(value: str) -> bool:
    value = value.strip().lower()
    return "127.0.0.1:9" in value or "localhost:9" in value


@contextmanager
def _without_broken_proxy():
    removed = {}
    for key in _PROXY_KEYS:
        value = os.environ.get(key)
        if value and _is_broken_proxy(value):
            removed[key] = value
            os.environ.pop(key, None)

    try:
        yield
    finally:
        for key, value in removed.items():
            os.environ[key] = value


def _load_model() -> bool:
    global _model, _processor, _load_attempted, _last_error, _text_features

    if _model is not None and _processor is not None:
        return True
    if _load_attempted:
        return False

    _load_attempted = True

    try:
        with _without_broken_proxy():
            _model = CLIPModel.from_pretrained(
                "openai/clip-vit-base-patch32",
                cache_dir=str(_CACHE_DIR),
            ).to(_DEVICE).eval()
            _processor = CLIPProcessor.from_pretrained(
                "openai/clip-vit-base-patch32",
                cache_dir=str(_CACHE_DIR),
            )
            _text_features = _build_text_features()

        _last_error = ""
        return True
    except Exception as exc:
        _model = None
        _processor = None
        _text_features = None
        _last_error = str(exc)
        return False


def is_model_ready() -> bool:
    return _load_model()


def get_model_error() -> str:
    _load_model()
    return _last_error


def _prepare_image(image_path: str) -> Image.Image:
    with Image.open(image_path) as img:
        image = img.convert("RGB")
        image.thumbnail((_MAX_INFERENCE_DIM, _MAX_INFERENCE_DIM), Image.Resampling.LANCZOS)
        return image.copy()


def _build_text_features() -> torch.Tensor:
    prompt_texts = [prompt for category in CATEGORIES for prompt in _CATEGORY_PROMPTS[category]]
    inputs = _processor(text=prompt_texts, return_tensors="pt", padding=True)
    inputs = {key: value.to(_DEVICE) for key, value in inputs.items()}

    with torch.no_grad():
        features = _model.get_text_features(**inputs)
        features = features / features.norm(dim=-1, keepdim=True)

    grouped = []
    start = 0
    for category in CATEGORIES:
        prompts = _CATEGORY_PROMPTS[category]
        category_features = features[start : start + len(prompts)]
        averaged = category_features.mean(dim=0)
        grouped.append(averaged / averaged.norm())
        start += len(prompts)
    return torch.stack(grouped)


def _generate_candidate_views(image: Image.Image) -> list[Image.Image]:
    views = [image]
    width, height = image.size
    min_side = min(width, height)

    if min_side >= 256:
        crop_size = int(min_side * 0.85)
        left = max(0, (width - crop_size) // 2)
        top = max(0, (height - crop_size) // 2)
        center_crop = image.crop((left, top, left + crop_size, top + crop_size))
        views.append(center_crop)

        portrait_height = int(height * 0.75)
        portrait_top = max(0, (height - portrait_height) // 4)
        portrait_crop = image.crop((0, portrait_top, width, min(height, portrait_top + portrait_height)))
        views.append(portrait_crop)

    unique_views = []
    seen_sizes = set()
    for view in views:
        key = view.size
        if key in seen_sizes:
            continue
        seen_sizes.add(key)
        unique_views.append(view)
    return unique_views


def _encode_image(image: Image.Image) -> torch.Tensor:
    inputs = _processor(images=image, return_tensors="pt")
    pixel_values = inputs["pixel_values"].to(_DEVICE)

    with torch.no_grad():
        features = _model.get_image_features(pixel_values=pixel_values)
        features = features / features.norm(dim=-1, keepdim=True)

    return features[0].detach().cpu()


def classify_image(image_path: str) -> str:
    try:
        if not _load_model():
            return DEFAULT_CATEGORY

        image = _prepare_image(image_path)
        scores = []
        for view in _generate_candidate_views(image):
            image_features = _encode_image(view)
            similarity = torch.matmul(_text_features.cpu(), image_features)
            scores.append(similarity)

        combined_scores = torch.stack(scores).mean(dim=0)
        predicted_index = torch.argmax(combined_scores).item()

        return CATEGORIES[predicted_index]
    except Exception:
        return DEFAULT_CATEGORY


def get_image_embedding(image_path: str) -> Optional[torch.Tensor]:
    try:
        if not _load_model():
            return None

        image = _prepare_image(image_path)
        views = _generate_candidate_views(image)
        features = [_encode_image(view) for view in views]
        stacked = torch.stack(features)
        pooled = stacked.mean(dim=0)
        return pooled / pooled.norm()
    except Exception:
        return None


def compare_with_reference(image_path: str, reference_embedding: torch.Tensor) -> Optional[float]:
    try:
        if not _load_model():
            return None

        image = _prepare_image(image_path)
        views = _generate_candidate_views(image)
        scores = []
        normalized_reference = reference_embedding / reference_embedding.norm()

        for view in views:
            candidate_embedding = _encode_image(view)
            score = F.cosine_similarity(
                normalized_reference.unsqueeze(0),
                candidate_embedding.unsqueeze(0),
                dim=1,
            ).item()
            scores.append(float(score))

        if not scores:
            return None

        return max(scores)
    except Exception:
        return None
