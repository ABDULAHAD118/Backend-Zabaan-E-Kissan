"""
Plant disease detection service.
Handles model loading, image preprocessing, and inference.
"""
import io
import json
import logging
import threading
from pathlib import Path
from typing import Dict, Optional
import numpy as np
from fastapi import HTTPException
from PIL import Image
from ..core import config
logger = logging.getLogger(__name__)
# ── Load disease metadata once at module import ────────────────────────────────
def _load_disease_info() -> Dict[str, dict]:
    try:
        with open(config.DISEASE_INFO_PATH, encoding="utf-8") as fh:
            data = json.load(fh)
        logger.info("✅ Loaded disease info (%d entries)", len(data))
        return data
    except FileNotFoundError:
        logger.error("disease_info.json not found at %s", config.DISEASE_INFO_PATH)
        return {}
    except json.JSONDecodeError as exc:
        logger.error("Invalid JSON in disease_info.json: %s", exc)
        return {}
DISEASE_INFO: Dict[str, dict] = _load_disease_info()
# ── Model loader ───────────────────────────────────────────────────────────────
class TFLiteModel:
    """TensorFlow Lite model with a Keras-like predict(); the interpreter is not thread-safe, hence the lock."""

    def __init__(self, model_path: Path):
        try:
            from ai_edge_litert.interpreter import Interpreter  # slim runtime used in production
        except ImportError:  # no LiteRT wheel for Intel macOS: fall back to full TensorFlow locally
            import tensorflow as tf
            Interpreter = tf.lite.Interpreter
        self._it = Interpreter(model_path=str(model_path))
        self._it.allocate_tensors()
        self._in = self._it.get_input_details()[0]["index"]
        self._out = self._it.get_output_details()[0]["index"]
        self._lock = threading.Lock()

    def predict(self, batch: np.ndarray) -> np.ndarray:
        with self._lock:
            out = []
            for x in batch:
                self._it.set_tensor(self._in, x[None].astype(np.float32))
                self._it.invoke()
                out.append(self._it.get_tensor(self._out)[0].copy())
            return np.stack(out)


def load_model():
    """Load and return the disease detection model."""
    model_path = config.MODEL_PATH
    if not Path(model_path).exists():
        raise RuntimeError(f"Model file not found: {model_path}")
    logger.info("Loading model from %s ...", model_path)
    model = TFLiteModel(model_path)
    logger.info("✅ Disease detection model loaded")
    return model

# ── Image utilities ────────────────────────────────────────────────────────────
def preprocess_image(image_bytes: bytes) -> np.ndarray:
    """
    Decode raw image bytes, resize to model input size, normalise to [0, 1],
    and add a batch dimension.
    Raises:
        HTTPException(400): if the bytes cannot be decoded as an image.
    """
    try:
        img = Image.open(io.BytesIO(image_bytes)).convert("RGB")
    except Exception:
        raise HTTPException(
            status_code=400,
            detail="Invalid image file. Please upload a valid PNG/JPG image.",
        )
    img = img.resize(config.IMG_SIZE)
    arr = np.array(img, dtype=np.float32) / 255.0
    return np.expand_dims(arr, axis=0)
def confidence_label(confidence: float) -> str:
    """Map a raw confidence percentage to a human-readable label."""
    if confidence >= 85:
        return "High"
    if confidence >= 70:
        return "Moderate"
    return "Low"
# ── Inference ─────────────────────────────────────────────────────────────────
def run_inference(model, image_bytes: bytes) -> dict:
    """
    Run the disease detection model on raw image bytes and return a structured
    prediction result.
    Args:
        model:        Loaded TFLiteModel instance.
        image_bytes:  Raw bytes of the uploaded image.
    Returns:
        dict matching the PredictionResponse schema fields.
    """
    img_array = preprocess_image(image_bytes)
    predictions: np.ndarray = model.predict(img_array)[0]  # shape (17,)
    predicted_idx = int(np.argmax(predictions))
    predicted_class = config.CLASS_NAMES[predicted_idx]
    confidence = float(predictions[predicted_idx]) * 100
    # Top-3 predictions
    top3_indices = np.argsort(predictions)[-3:][::-1]
    top3 = [
        {
            "class_name": config.CLASS_NAMES[i],
            "confidence": round(float(predictions[i]) * 100, 2),
        }
        for i in top3_indices
    ]
    info = DISEASE_INFO.get(predicted_class, {})
    return {
        "predicted_class": predicted_class,
        "confidence_percent": round(confidence, 2),
        "is_healthy": "Healthy" in predicted_class,
        "status": info.get("status", "Unknown"),
        "severity_range": info.get("severity_range", "Unknown"),
        "description": info.get("description", "N/A"),
        "description_ur": info.get("description_ur", "N/A"),
        "recommended_action": info.get("action", "Consult an agriculture expert"),
        "recommended_action_ur": info.get("action_ur", "زرعی ماہر سے مشورہ کریں"),
        "confidence_level": confidence_label(confidence),
        "top_3_predictions": top3,
    }


# ── Plant check ───────────────────────────────────────────────────────────────
# The classifier always answers with one of its disease classes, even for a selfie,
# so a vision model first checks that the photo actually shows a plant.
_PLANT_QUESTION = (
    "Look at this photo. Is the main subject a plant, crop, leaf, fruit or vegetable "
    "(healthy or diseased)? Answer with exactly one word: yes or no."
)


def looks_like_plant(image_bytes: bytes) -> bool:
    """False only when the vision model clearly says the photo is not a plant.
    Fails open (True) when the check can't run, so an outage never blocks a scan."""
    if not (config.CLOUDFLARE_ACCOUNT_ID and config.CLOUDFLARE_API_TOKEN):
        return True
    import base64
    import requests

    try:
        img = Image.open(io.BytesIO(image_bytes)).convert("RGB")
        img.thumbnail((512, 512))  # phone photos are large; 512px is plenty to tell a leaf from a face
        buf = io.BytesIO()
        img.save(buf, format="JPEG", quality=85)
        data_url = "data:image/jpeg;base64," + base64.b64encode(buf.getvalue()).decode()

        resp = requests.post(
            f"{config.CLOUDFLARE_AI_URL}/v1/chat/completions",
            headers={"Authorization": f"Bearer {config.CLOUDFLARE_API_TOKEN}"},
            json={
                "model": config.CLOUDFLARE_CHAT_MODEL,
                "max_tokens": 5,
                "temperature": 0,
                "chat_template_kwargs": {"enable_thinking": False},
                "messages": [{"role": "user", "content": [
                    {"type": "text", "text": _PLANT_QUESTION},
                    {"type": "image_url", "image_url": {"url": data_url}},
                ]}],
            },
            timeout=15,
        )
        resp.raise_for_status()
        answer = resp.json()["choices"][0]["message"]["content"].strip().lower()
    except Exception as exc:
        logger.warning("Plant check skipped: %s", exc)
        return True

    logger.info("Plant check answer: %r", answer)
    return not answer.startswith("no")
