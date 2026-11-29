"""
Application-level configuration.
All settings are read from environment variables (with sensible defaults).
"""
import os
from pathlib import Path
from dotenv import load_dotenv
load_dotenv()
# ── Paths ─────────────────────────────────────────────────────────────────────
APP_DIR = Path(__file__).resolve().parent.parent          # src/app/
MODEL_PATH = APP_DIR / "model" / "disease_detection_model.tflite"
DISEASE_INFO_PATH = APP_DIR / "data" / "disease_info.json"
# ── Server ─────────────────────────────────────────────────────────────────────
HOST: str = os.getenv("HOST", "0.0.0.0")
PORT: int = int(os.getenv("PORT", "8000"))
LOG_LEVEL: str = os.getenv("LOG_LEVEL", "INFO").upper()
# ── CORS ───────────────────────────────────────────────────────────────────────
_raw_origins = os.getenv("ALLOW_ORIGINS", "*")
ALLOW_ORIGINS: list[str] = (
    ["*"] if _raw_origins == "*"
    else [o.strip() for o in _raw_origins.split(",") if o.strip()]
)
# ── MongoDB ────────────────────────────────────────────────────────────────────
MONGODB_CONNECTION_STRING: str = os.getenv("MONGODB_CONNECTION_STRING", "")
MONGODB_DB_NAME: str = os.getenv("MONGODB_DB_NAME", "crop_prices_db")
MONGO_SERVER_SELECTION_TIMEOUT_MS: int = int(os.getenv("MONGO_SERVER_SELECTION_TIMEOUT_MS", "5000"))
MONGO_SOCKET_TIMEOUT_MS: int = int(os.getenv("MONGO_SOCKET_TIMEOUT_MS", "10000"))
MONGO_CONNECT_TIMEOUT_MS: int = int(os.getenv("MONGO_CONNECT_TIMEOUT_MS", "5000"))
# ── OpenAI ─────────────────────────────────────────────────────────────────────
OPENAI_API_KEY: str = os.getenv("OPENAI_API_KEY", "")
WHISPER_MODEL: str = os.getenv("WHISPER_MODEL", "whisper-1")
WHISPER_DEFAULT_LANGUAGE: str = os.getenv("WHISPER_DEFAULT_LANGUAGE", "ur")
# ── Google Cloud Speech-to-Text ────────────────────────────────────────────────
GOOGLE_APPLICATION_CREDENTIALS: str = os.getenv("GOOGLE_APPLICATION_CREDENTIALS", "")
GOOGLE_SPEECH_MODEL: str = os.getenv("GOOGLE_SPEECH_MODEL", "latest")
GOOGLE_SPEECH_DEFAULT_LANGUAGE: str = os.getenv("GOOGLE_SPEECH_DEFAULT_LANGUAGE", "ur-PK")
# ── Cloudflare Workers AI (free daily tier: chatbot + Whisper) ─────────────────
CLOUDFLARE_ACCOUNT_ID: str = os.getenv("CLOUDFLARE_ACCOUNT_ID", "")
CLOUDFLARE_API_TOKEN: str = os.getenv("CLOUDFLARE_API_TOKEN", "")
CLOUDFLARE_AI_URL: str = f"https://api.cloudflare.com/client/v4/accounts/{CLOUDFLARE_ACCOUNT_ID}/ai"
CLOUDFLARE_CHAT_MODEL: str = os.getenv("CLOUDFLARE_CHAT_MODEL", "@cf/google/gemma-4-26b-a4b-it")
CLOUDFLARE_WHISPER_MODEL: str = os.getenv("CLOUDFLARE_WHISPER_MODEL", "@cf/openai/whisper-large-v3-turbo")
# ── OpenRouter (free ":free" models; chatbot backup) ───────────────────────────
OPENROUTER_API_KEY: str = os.getenv("OPENROUTER_API_KEY", "")
# Comma-separated; OpenRouter tries them in order (free models are often rate-limited)
OPENROUTER_CHAT_MODELS: list[str] = [m.strip() for m in os.getenv(
    "OPENROUTER_CHAT_MODELS",
    "nvidia/nemotron-3-ultra-550b-a55b:free,google/gemma-4-31b-it:free,google/gemma-4-26b-a4b-it:free",
).split(",") if m.strip()]
# ── Auth ───────────────────────────────────────────────────────────────────────
JWT_SECRET: str = os.getenv("JWT_SECRET", "")
JWT_EXPIRE_DAYS: int = int(os.getenv("JWT_EXPIRE_DAYS", "30"))
# Guests (no account) get this many uses in total, per device; accounts are unlimited
GUEST_SCAN_LIMIT: int = int(os.getenv("GUEST_SCAN_LIMIT", "3"))
GUEST_CHAT_LIMIT: int = int(os.getenv("GUEST_CHAT_LIMIT", "10"))

# Email verification (Gmail: smtp.gmail.com + an App Password)
SMTP_HOST: str = os.getenv("SMTP_HOST", "smtp.gmail.com")
SMTP_PORT: int = int(os.getenv("SMTP_PORT", "587"))
SMTP_USER: str = os.getenv("SMTP_USER", "")
SMTP_PASSWORD: str = os.getenv("SMTP_PASSWORD", "")
MAIL_FROM: str = os.getenv("MAIL_FROM", "")
# Base URL the verification link points at; must be reachable from the user's phone
PUBLIC_BASE_URL: str = (os.getenv("PUBLIC_BASE_URL") or os.getenv("RENDER_EXTERNAL_URL") or "http://localhost:8000").rstrip("/")
VERIFY_EXPIRE_HOURS: int = int(os.getenv("VERIFY_EXPIRE_HOURS", "24"))
# ── Disease Detection ──────────────────────────────────────────────────────────
IMG_SIZE: tuple[int, int] = (224, 224)
CLASS_NAMES: list[str] = [
    "Corn_Common_Rust", "Corn_Gray_Leaf_Spot", "Corn_Healthy", "Corn_Northern_Leaf_Blight",
    "Potato_Early_Blight", "Potato_Healthy", "Potato_Late_Blight",
    "Rice_Brown_Spot", "Rice_Healthy", "Rice_Leaf_Blast", "Rice_Neck_Blast",
    "Sugarcane_Bacterial_Blight", "Sugarcane_Healthy", "Sugarcane_Red_Rot",
    "Wheat_Brown_rust", "Wheat_Healthy", "Wheat_Yellow_Rust",
]
