"""
routers/trends.py
-----------------
FastAPI router for the Trend Analysis API.

Prefix: /api/trends
"""

import os
import json
import subprocess
import sys
import time
import re
import logging
from typing import Optional
from fastapi import APIRouter, HTTPException
from fastapi.responses import JSONResponse

logger = logging.getLogger("pyqnova.trends")

router = APIRouter(prefix="/api/trends", tags=["trends"])

# ── Paths ───────────────────────────────────────────────────────────────────
BASE_DIR    = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA_FILE   = os.path.join(BASE_DIR, "data", "trends.json")
SCRIPT_FILE = os.path.join(BASE_DIR, "scripts", "compute_trends.py")

# ── In-memory cache (1 hour) ────────────────────────────────────────────────
_CACHE: Optional[dict] = None
_CACHE_TIME: float = 0.0
CACHE_TTL   = 3600  # seconds


def _load_trends() -> dict:
    """Load trends from cache or file; auto-compute if missing."""
    global _CACHE, _CACHE_TIME

    now = time.time()
    if _CACHE and (now - _CACHE_TIME) < CACHE_TTL:
        return _CACHE

    if not os.path.exists(DATA_FILE):
        logger.info("trends.json not found — computing now...")
        _run_compute()

    try:
        with open(DATA_FILE, "r", encoding="utf-8") as f:
            data = json.load(f)
        _CACHE      = data
        _CACHE_TIME = now
        return data
    except Exception as e:
        logger.error(f"Failed to load trends.json: {e}")
        if _CACHE:
            logger.warning("Returning stale cached data due to load error.")
            return _CACHE
        raise HTTPException(status_code=503, detail="Trend data unavailable. Please try again later.")


def _run_compute():
    """Run compute_trends.py as a subprocess."""
    global _CACHE, _CACHE_TIME
    try:
        result = subprocess.run(
            [sys.executable, SCRIPT_FILE],
            capture_output=True, text=True, timeout=120,
        )
        if result.returncode != 0:
            logger.error(f"compute_trends.py failed:\n{result.stderr}")
            raise RuntimeError(result.stderr)
        logger.info(result.stdout.strip())
        # Invalidate cache
        _CACHE      = None
        _CACHE_TIME = 0.0
    except subprocess.TimeoutExpired:
        raise RuntimeError("compute_trends.py timed out after 120 seconds.")


def _slug_to_chapter(subject_data: dict, chapter_slug: str) -> Optional[str]:
    """Match a hyphenated slug back to the actual chapter name (fuzzy)."""
    slug_clean = chapter_slug.lower().replace("-", " ")
    for chap_name in subject_data.get("chapters", {}).keys():
        if chap_name.lower() == slug_clean:
            return chap_name
    # Partial match fallback
    for chap_name in subject_data.get("chapters", {}).keys():
        if slug_clean in chap_name.lower() or chap_name.lower() in slug_clean:
            return chap_name
    return None


# ── Routes ───────────────────────────────────────────────────────────────────

@router.get("/")
def get_all_trends():
    """Return full trends data (all subjects)."""
    return JSONResponse(_load_trends())


@router.get("/summary")
def get_summary():
    """Return overall + subject-level summary (lightweight)."""
    data = _load_trends()
    summary = {
        "generated_at": data.get("generated_at"),
        "overall":      data.get("overall"),
        "subjects": {
            subj: {
                "total":        sdata.get("total"),
                "top_chapters": sdata.get("top_chapters"),
            }
            for subj, sdata in data.get("subjects", {}).items()
        },
    }
    return JSONResponse(summary)


@router.get("/{subject}")
def get_subject_trends(subject: str):
    """Return all trend data for a single subject."""
    subject = subject.lower()
    if subject not in ("physics", "chemistry", "biology"):
        raise HTTPException(status_code=404, detail=f"Unknown subject: {subject}")

    data = _load_trends()
    subj_data = data.get("subjects", {}).get(subject)
    if not subj_data:
        raise HTTPException(status_code=404, detail=f"No trend data for subject: {subject}")

    return JSONResponse({
        "generated_at": data.get("generated_at"),
        "subject":      subject,
        **subj_data,
    })


@router.get("/{subject}/{chapter_slug}")
def get_chapter_trends(subject: str, chapter_slug: str):
    """Return detailed trends for a single chapter."""
    subject = subject.lower()
    if subject not in ("physics", "chemistry", "biology"):
        raise HTTPException(status_code=404, detail=f"Unknown subject: {subject}")

    data      = _load_trends()
    subj_data = data.get("subjects", {}).get(subject, {})
    chap_name = _slug_to_chapter(subj_data, chapter_slug)

    if not chap_name:
        raise HTTPException(
            status_code=404,
            detail=f"Chapter '{chapter_slug}' not found in {subject}",
        )

    chap = subj_data["chapters"][chap_name]

    # Compare to subject average
    all_chaps      = subj_data.get("chapters", {})
    avg_recent     = (
        sum(c["recent_5yr_count"] for c in all_chaps.values()) / len(all_chaps)
        if all_chaps else 0
    )
    avg_total      = (
        sum(c["total_questions"] for c in all_chaps.values()) / len(all_chaps)
        if all_chaps else 0
    )

    is_hot = (
        chap["trend_direction"] == "rising"
        and chap["recent_5yr_count"] > avg_recent
    )

    return JSONResponse({
        "generated_at":       data.get("generated_at"),
        "subject":            subject,
        "chapter":            chap_name,
        "chapter_slug":       chapter_slug,
        "is_hot":             is_hot,
        "subject_avg_recent": round(avg_recent, 2),
        "subject_avg_total":  round(avg_total, 2),
        **chap,
    })


@router.post("/refresh")
def refresh_trends():
    """Re-run compute_trends.py and reload data."""
    try:
        _run_compute()
        data = _load_trends()
        return JSONResponse({
            "status":       "refreshed",
            "generated_at": data.get("generated_at"),
            "overall":      data.get("overall"),
        })
    except Exception as e:
        logger.error(f"Refresh failed: {e}")
        raise HTTPException(status_code=500, detail=str(e))
