import os
import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from fastapi.responses import JSONResponse, RedirectResponse
from starlette.middleware.sessions import SessionMiddleware
from starlette.middleware.base import BaseHTTPMiddleware

# ── Dev Mode ─────────────────────────────────────────────────────────────────
# Set to False when you want to re-enable the login screen
DEV_MODE = False  # Configured after local environment is loaded below.
DEV_USER = {"id": 1, "email": "dev@local.host", "name": "Dev User", "picture": ""}

from config import (
    APP_TITLE, APP_VERSION,
    STATIC_DIR, TEMPLATES_DIR,
    CHARACTERS_DIR, QUESTION_IMAGES_DIR, EXTRACTED_IMAGES_DIR,
    SUBJECT_META, TOTAL_QUESTIONS, SECRET_KEY,
)
DEV_MODE = os.getenv("DEV_MODE", "false").lower() == "true" and not os.getenv("VERCEL")
ENABLE_RAG = os.getenv("ENABLE_RAG", "false").lower() == "true" and not os.getenv("VERCEL")

from database import create_pool, close_pool, db_cursor
from routers import subjects, chapters, questions, analyze, notebooks_v2 as notebooks, auth, progress, trends, ai_questions, lectures, custom_mock

logging.basicConfig(level=logging.INFO, format="%(levelname)s | %(name)s | %(message)s")
logger = logging.getLogger("pyqnova")


@asynccontextmanager
async def lifespan(app: FastAPI):
    import os, time, asyncio, threading
    logger.info("PYQNova starting — creating DB pool...")
    create_pool()

    # Create AI tables if not exist (fast, do synchronously)
    try:
        with db_cursor() as cur:
            cur.execute("""
                CREATE TABLE IF NOT EXISTS ai_question_bank (
                    id SERIAL PRIMARY KEY, subject TEXT NOT NULL,
                    chapter TEXT NOT NULL, question_text TEXT NOT NULL,
                    options JSONB NOT NULL, correct_answer TEXT NOT NULL,
                    solution TEXT DEFAULT '', difficulty TEXT DEFAULT 'medium',
                    concept TEXT DEFAULT '', bucket TEXT DEFAULT 'concept_builder',
                    priority_score FLOAT DEFAULT 50.0, generation_batch TEXT,
                    requires_image BOOLEAN DEFAULT FALSE,
                    image_description TEXT DEFAULT '',
                    created_at TIMESTAMPTZ DEFAULT NOW()
                )
            """)
            cur.execute("""
                CREATE TABLE IF NOT EXISTS ai_chapter_coverage (
                    id SERIAL PRIMARY KEY, subject TEXT NOT NULL,
                    chapter TEXT NOT NULL, chapter_label TEXT, priority TEXT,
                    target_count INTEGER DEFAULT 0, generated_count INTEGER DEFAULT 0,
                    high_prob_count INTEGER DEFAULT 0, concept_count INTEGER DEFAULT 0,
                    advanced_count INTEGER DEFAULT 0, is_complete BOOLEAN DEFAULT FALSE,
                    last_generated TIMESTAMPTZ, UNIQUE(subject, chapter)
                )
            """)
            cur.connection.commit()
        logger.info("AI tables ready.")
    except Exception as e:
        logger.warning(f"AI tables setup: {e}")

    # Auto-compute trends in a background thread (non-blocking so health check passes fast)
    trends_file = os.path.join(os.path.dirname(__file__), "data", "trends.json")
    needs_compute = (
        not os.path.exists(trends_file) or
        (time.time() - os.path.getmtime(trends_file)) > 86400
    )
    if needs_compute and not os.getenv("VERCEL"):
        def _bg_compute():
            logger.info("Trends data missing/stale — computing in background...")
            try:
                from scripts.compute_trends import compute
                compute()
                logger.info("Trends computed successfully.")
            except Exception as e:
                logger.error(f"Trend computation failed: {e}")
        threading.Thread(target=_bg_compute, daemon=True).start()

    logger.info("PYQNova ready!")
    yield
    logger.info("PYQNova shutting down...")
    close_pool()



app = FastAPI(title=APP_TITLE, version=APP_VERSION, lifespan=lifespan)

# ── Dev Auto-Login Middleware ─────────────────────────────────────────────────
# Middleware is processed LIFO: SessionMiddleware must be added AFTER
# DevAutoLoginMiddleware so it wraps the outer layer and populates the session
# before our dev middleware reads it.
if DEV_MODE:
    class DevAutoLoginMiddleware(BaseHTTPMiddleware):
        async def dispatch(self, request: Request, call_next):
            # Skip static assets
            if not request.url.path.startswith(("/static", "/characters", "/images", "/extracted_images")):
                if not request.session.get("user") and not request.session.get("signed_out"):
                    request.session["user"] = DEV_USER
            return await call_next(request)
    app.add_middleware(DevAutoLoginMiddleware)
    logger.info("\U0001f513 DEV_MODE enabled — login bypassed (set DEV_MODE=False to re-enable)")

# SessionMiddleware added last so it runs outermost (wraps everything above)
app.add_middleware(SessionMiddleware, secret_key=SECRET_KEY, https_only=bool(os.getenv("VERCEL")))
# Static mounts
app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")

if os.path.isdir(CHARACTERS_DIR):
    app.mount("/characters", StaticFiles(directory=CHARACTERS_DIR), name="characters")
    logger.info(f"Characters mounted: {CHARACTERS_DIR}")

if os.path.isdir(QUESTION_IMAGES_DIR):
    app.mount("/images/questions", StaticFiles(directory=QUESTION_IMAGES_DIR), name="question_images")
    logger.info(f"Question images mounted: {QUESTION_IMAGES_DIR}")

if os.path.isdir(EXTRACTED_IMAGES_DIR):
    app.mount("/extracted_images", StaticFiles(directory=EXTRACTED_IMAGES_DIR), name="extracted_images")
    logger.info(f"Extracted images mounted: {EXTRACTED_IMAGES_DIR}")

templates = Jinja2Templates(directory=TEMPLATES_DIR)

# API routers
app.include_router(subjects.router)
app.include_router(chapters.router)
app.include_router(questions.router)
app.include_router(analyze.router)
app.include_router(notebooks.router)
app.include_router(auth.router)
app.include_router(progress.router)
app.include_router(trends.router)
app.include_router(ai_questions.router)
app.include_router(lectures.router)
app.include_router(custom_mock.router)
if ENABLE_RAG:
    from routers import rag_router
    app.include_router(rag_router.router)

@app.get("/ai-practice")
def ai_practice_page(request: Request):
    if not request.session.get("user"):
        return RedirectResponse(url="/login")
    return templates.TemplateResponse(
        "ai_practice.html", {"request": request, "user": request.session.get("user")}
    )

@app.get("/rag-dashboard")
def rag_dashboard_page(request: Request):
    if not ENABLE_RAG:
        return JSONResponse({"detail": "RAG is disabled"}, status_code=404)
    if not request.session.get("user"):
        return RedirectResponse(url="/login")
    return templates.TemplateResponse("rag_dashboard.html", {"request": request, "user": request.session.get("user")})

@app.get("/trends")
def trends_page(request: Request):
    if not request.session.get("user"):
        return RedirectResponse(url="/login")
    return templates.TemplateResponse("trends.html", {"request": request, "user": request.session.get("user")})

@app.get("/notebooks")
def notebooks_page(request: Request):
    if not request.session.get("user"):
        return RedirectResponse(url="/login")
    return templates.TemplateResponse("notebook_space.html", {"request": request, "user": request.session.get("user")})

@app.get("/mock-tests")
def mock_tests_list_page(request: Request):
    if not request.session.get("user"):
        return RedirectResponse(url="/login")

    # Read the generated JSON files in static/mock_tests
    import glob, json
    mock_dir = os.path.join(STATIC_DIR, "mock_tests")
    mocks = []
    actual_papers = []

    if os.path.exists(mock_dir):
        # Load AI Predicted Mocks
        for file in sorted(glob.glob(os.path.join(mock_dir, "mock_*.json"))):
            try:
                with open(file, "r", encoding="utf-8") as f:
                    data = json.load(f)
                    mocks.append({
                        "id": file.split(os.sep)[-1].replace(".json", ""),
                        "title": data.get("title", "Mock Test"),
                        "total_questions": data.get("total_questions", 180),
                        "duration_minutes": data.get("duration_minutes", 200)
                    })
            except: pass

        # Load Actual Previous Year Papers
        for file in sorted(glob.glob(os.path.join(mock_dir, "actual_*.json"))):
            try:
                with open(file, "r", encoding="utf-8") as f:
                    data = json.load(f)
                    actual_papers.append({
                        "id": file.split(os.sep)[-1].replace(".json", ""),
                        "title": data.get("title", "NEET Paper"),
                        "total_questions": data.get("total_questions", 180),
                        "duration_minutes": data.get("duration_minutes", 200)
                    })
            except: pass

    return templates.TemplateResponse("mock_hub.html", {
        "request": request,
        "user": request.session.get("user"),
        "mocks": mocks,
        "actual_papers": actual_papers
    })

@app.get("/mock-tests/{test_id}")
def mock_test_cbt_page(request: Request, test_id: str):
    if not request.session.get("user"):
        return RedirectResponse(url="/login")

    # Ensure test exists
    if not os.path.exists(os.path.join(STATIC_DIR, "mock_tests", f"{test_id}.json")):
        return RedirectResponse(url="/mock-tests")

    return templates.TemplateResponse("mock_test_cbt.html", {
        "request": request,
        "user": request.session.get("user"),
        "test_id": test_id
    })

@app.get("/mock-tests/custom/run")
def custom_mock_run(request: Request):
    if not request.session.get("user"):
        return RedirectResponse(url="/login")
    return templates.TemplateResponse("mock_test_cbt.html", {
        "request": request, "user": request.session.get("user"), "test_id": "custom"
    })

@app.get("/")
def dashboard(request: Request):
    if not request.session.get("user"):
        return RedirectResponse(url="/login")
    try:
        with db_cursor() as cur:
            cur.execute("SELECT subject, COUNT(*) AS count FROM neet_pyqs GROUP BY subject ORDER BY subject")
            rows = cur.fetchall()
        subject_counts = {r["subject"].lower(): r["count"] for r in rows}
    except Exception:
        subject_counts = {}

    subjects_data = [
        {**meta, "slug": slug, "count": subject_counts.get(slug, 0)}
        for slug, meta in SUBJECT_META.items()
    ]

    return templates.TemplateResponse("dashboard.html", {
        "request":        request,
        "subjects":       subjects_data,
        "total_questions": TOTAL_QUESTIONS,
        "total_in_db":    sum(subject_counts.values()) or TOTAL_QUESTIONS,
        "user":           request.session.get("user"),
    })


@app.get("/nova-tv")
def nova_tv(request: Request):
    if not request.session.get("user"):
        return RedirectResponse(url="/login")
    return templates.TemplateResponse("nova_tv.html", {
        "request": request,
        "user": request.session.get("user"),
    })


@app.get("/progress")
def progress_page(request: Request):
    if not request.session.get("user"):
        return RedirectResponse(url="/login")
    return templates.TemplateResponse("progress.html", {
        "request": request, "user": request.session.get("user"),
    })


@app.get("/subject/{subject}")
def subject_page(request: Request, subject: str):
    if not request.session.get("user"):
        return RedirectResponse(url="/login")
    subject = subject.lower()
    meta = SUBJECT_META.get(subject, {"name": subject.title(), "icon": "📚", "color": "#94A3B8"})
    return templates.TemplateResponse("chapters.html", {
        "request":       request,
        "subject":       subject,
        "subject_name":  meta["name"],
        "subject_icon":  meta["icon"],
        "subject_color": meta["color"],
        "user":          request.session.get("user"),
    })


@app.get("/practice/{chapter}")
def practice_page(request: Request, chapter: str):
    if not request.session.get("user"):
        return RedirectResponse(url="/login")
    subject = "biology"  # default fallback
    try:
        with db_cursor() as cur:
            cur.execute("SELECT subject FROM neet_pyqs WHERE chapter = %s LIMIT 1", (chapter,))
            row = cur.fetchone()
            if row and row["subject"]:
                subject = row["subject"].lower()
    except Exception as e:
        logger.error(f"Error fetching subject for chapter {chapter}: {e}")

    return templates.TemplateResponse("practice.html", {
        "request":      request,
        "chapter":      chapter,
        "chapter_name": chapter.replace("-", " ").title(),
        "subject":      subject,
        "user":         request.session.get("user"),
    })


@app.get("/health")
def health():
    return JSONResponse({"status": "ok", "app": APP_TITLE, "version": APP_VERSION})
