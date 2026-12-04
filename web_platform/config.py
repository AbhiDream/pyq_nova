import os
from dotenv import load_dotenv

if not os.getenv("VERCEL"):
    load_dotenv(os.path.join(os.path.dirname(__file__), ".env"))

# ── Database (mirrors neet_scrap/db_config.py — READ-ONLY) ──────────────────
DATABASE_URL = os.getenv("DATABASE_URL")
DB_HOST = os.getenv("DB_HOST", "localhost")
DB_NAME = os.getenv("DB_NAME", "neet_db")
DB_USER = os.getenv("DB_USER", "postgres")
DB_PASS = os.getenv("DB_PASS", "")
DB_PORT = int(os.getenv("DB_PORT", "5432"))

# ── Path anchors ─────────────────────────────────────────────────────────────
# web_platform/ directory
BASE_DIR = os.path.dirname(os.path.abspath(__file__))

# PYQNova/ root
PROJECT_ROOT = os.path.dirname(BASE_DIR)

# Assets are packaged with the app so local and hosted paths match.
QUESTION_IMAGES_DIR = os.path.join(BASE_DIR, "examside_data", "images")
EXTRACTED_IMAGES_DIR = os.path.join(BASE_DIR, "extracted_images")
CHARACTERS_DIR = os.path.join(BASE_DIR, "static", "characters")

# Static / Templates dirs
STATIC_DIR  = os.path.join(BASE_DIR, "static")
TEMPLATES_DIR = os.path.join(BASE_DIR, "templates")

# ── App metadata ─────────────────────────────────────────────────────────────
APP_TITLE    = "PYQNova"
APP_VERSION  = "1.0.0"
TOTAL_QUESTIONS = 6521

# Subject display metadata
SUBJECT_META = {
    "physics": {
        "name": "Physics",
        "icon": "⚛️",
        "color": "#14B8A6",
        "bg": "rgba(20,184,166,0.08)",
    },
    "chemistry": {
        "name": "Chemistry",
        "icon": "🧪",
        "color": "#818CF8",
        "bg": "rgba(129,140,248,0.08)",
    },
    "biology": {
        "name": "Biology",
        "icon": "🌿",
        "color": "#34D399",
        "bg": "rgba(52,211,153,0.08)",
    },
}

# ── Authentication & Sessions ────────────────────────────────────────────────
GOOGLE_CLIENT_ID = os.getenv("GOOGLE_CLIENT_ID", "")
GOOGLE_CLIENT_SECRET = os.getenv("GOOGLE_CLIENT_SECRET", "")
SECRET_KEY = os.getenv("SECRET_KEY", "super-secret-pyqnova-session-key-for-local")

if os.getenv("VERCEL") and not os.getenv("SECRET_KEY"):
    raise RuntimeError("Set SECRET_KEY in the Vercel environment settings")
