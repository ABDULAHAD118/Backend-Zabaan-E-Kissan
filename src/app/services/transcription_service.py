"""
Audio transcription service using OpenAI Whisper API.
"""
import logging
import os
import tempfile
from typing import Optional
from openai import OpenAI
from ..core import config
logger = logging.getLogger(__name__)
def transcribe_audio(audio_bytes: bytes, filename: str, language: Optional[str] = None) -> dict:
    """
    Transcribe audio bytes using the OpenAI Whisper API.
    Args:
        audio_bytes: Raw bytes of the audio file.
        filename:    Original filename (used to derive file extension).
        language:    BCP-47 language code (e.g. "ur", "en"). If None, Whisper
                     auto-detects the language.
    Returns:
        dict with keys ``transcript`` and ``text``.
    Raises:
        ValueError:  If OPENAI_API_KEY is not configured.
        RuntimeError: On transcription failure.
    """

    if not config.OPENAI_API_KEY and config.CLOUDFLARE_API_TOKEN:
        return transcribe_audio_cloudflare(audio_bytes, language or config.WHISPER_DEFAULT_LANGUAGE)
    if not config.OPENAI_API_KEY:
        raise ValueError(
            "OPENAI_API_KEY is not set. Configure it in your environment variables."
        )
    client = OpenAI(api_key=config.OPENAI_API_KEY)
    # Derive file extension from original filename
    ext = filename.rsplit(".", 1)[-1] if "." in filename else "m4a"
    with tempfile.NamedTemporaryFile(delete=False, suffix=f".{ext}") as tmp:
        tmp.write(audio_bytes)
        tmp_path = tmp.name
    try:
        with open(tmp_path, "rb") as audio_file:
            params: dict = {
                "model": config.WHISPER_MODEL,
                "file": audio_file,
                "response_format": "json",
            }
            lang = (language or config.WHISPER_DEFAULT_LANGUAGE).strip()
            if lang:
                params["language"] = lang
            response = client.audio.transcriptions.create(**params)
        transcript_text: str = response.text
        logger.info(
            "✅ Transcription complete: %d chars, language=%s",
            len(transcript_text),
            lang,
        )
        return {"transcript": transcript_text, "text": transcript_text}
    except Exception as exc:
        logger.error("Transcription failed: %s", exc)
        raise RuntimeError(str(exc)) from exc
    finally:
        try:
            os.unlink(tmp_path)
        except OSError as exc:
            logger.warning("Could not delete temp file %s: %s", tmp_path, exc)

def transcribe_audio_cloudflare(audio_bytes: bytes, language: Optional[str] = None) -> dict:
    """Free Whisper via Cloudflare Workers AI (used when no OpenAI/Google key is set)."""
    import base64
    import requests
    payload: dict = {"audio": base64.b64encode(audio_bytes).decode()}
    lang = (language or "").split("-")[0].strip()  # Whisper wants "ur", not "ur-PK"
    if lang:
        payload["language"] = lang
    try:
        resp = requests.post(
            f"{config.CLOUDFLARE_AI_URL}/run/{config.CLOUDFLARE_WHISPER_MODEL}",
            headers={"Authorization": f"Bearer {config.CLOUDFLARE_API_TOKEN}"},
            json=payload,
            timeout=120,
        )
        resp.raise_for_status()
        text = resp.json()["result"]["text"].strip()
        logger.info("✅ Cloudflare Whisper transcription complete: %d chars", len(text))
        return {"transcript": text, "text": text}
    except Exception as exc:
        logger.error("Cloudflare transcription failed: %s", exc)
        raise RuntimeError(str(exc)) from exc
