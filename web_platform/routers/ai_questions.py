"""
ai_questions.py — FastAPI router for AI Practice Bank
Prefix: /api/ai
"""

import json
import os
from fastapi import APIRouter, HTTPException, Query
from database import db_cursor

router = APIRouter(prefix="/api/ai", tags=["ai"])

TRENDS_PATH = os.path.join(os.path.dirname(__file__), '..', 'data', 'trends.json')


def _load_trends():
    try:
        with open(TRENDS_PATH) as f:
            return json.load(f)
    except Exception:
        return {"subjects": {}}


def _chapter_to_slug(name: str) -> str:
    return name.lower().replace(" ", "-")


def _slug_to_chapter(slug: str) -> str:
    return slug.replace("-", " ").title()


# ─── GET /api/ai/chapters/{subject} ────────────────────────────────────────────

@router.get("/chapters/{subject}")
def get_ai_chapters(subject: str):
    subject = subject.lower()
    trends = _load_trends()
    chapters_data = trends.get("subjects", {}).get(subject, {}).get("chapters", {})
    if not chapters_data:
        raise HTTPException(status_code=404, detail=f"Subject '{subject}' not found")

    # Get coverage info from DB
    coverage_map = {}
    bucket_map   = {}
    pyq_count_map = {}
    try:
        with db_cursor() as cur:
            cur.execute("""
                SELECT chapter, generated_count, high_prob_count,
                       concept_count, advanced_count, is_complete
                FROM ai_chapter_coverage
                WHERE subject = %s
            """, (subject,))
            for r in cur.fetchall():
                coverage_map[r["chapter"]] = r

            cur.execute("""
                SELECT chapter,
                       SUM(CASE WHEN bucket='high_probability' THEN 1 ELSE 0 END) as hp,
                       SUM(CASE WHEN bucket='concept_builder'  THEN 1 ELSE 0 END) as cb,
                       SUM(CASE WHEN bucket='advanced'         THEN 1 ELSE 0 END) as adv,
                       COUNT(*) as total
                FROM ai_question_bank WHERE subject = %s
                GROUP BY chapter
            """, (subject,))
            for r in cur.fetchall():
                bucket_map[r["chapter"]] = r

            cur.execute("""
                SELECT chapter, COUNT(*) as cnt
                FROM neet_pyqs WHERE LOWER(subject) = %s
                GROUP BY chapter
            """, (subject,))
            for r in cur.fetchall():
                pyq_count_map[r["chapter"].lower()] = r["cnt"]
    except Exception:
        pass

    result = []
    for ch_name, ch_data in chapters_data.items():
        cov  = coverage_map.get(ch_name, {})
        bkt  = bucket_map.get(ch_name, {})
        ai_count = bkt.get("total", 0) if bkt else 0
        result.append({
            "name":            ch_name,
            "slug":            _chapter_to_slug(ch_name),
            "label":           ch_data.get("label", "→ Standard"),
            "priority":        ch_data.get("priority", "MEDIUM"),
            "composite_score": ch_data.get("composite_score", 0),
            "weightage_pct":   ch_data.get("weightage_pct", 0),
            "trend":           ch_data.get("trend", "STABLE"),
            "pyq_count":       pyq_count_map.get(ch_name.lower(), ch_data.get("total_questions", 0)),
            "ai_count":        ai_count,
            "is_ready":        ai_count > 0,
            "is_complete":     bool(cov.get("is_complete", False)) if cov else False,
            "bucket_counts": {
                "high_probability": bkt.get("hp", 0) if bkt else 0,
                "concept_builder":  bkt.get("cb", 0) if bkt else 0,
                "advanced":         bkt.get("adv", 0) if bkt else 0,
            },
        })

    result.sort(key=lambda x: -x["composite_score"])
    return {"subject": subject, "chapters": result, "total_chapters": len(result)}


# ─── GET /api/ai/questions/{subject}/{chapter_slug} ────────────────────────────

@router.get("/questions/{subject}/{chapter_slug}")
def get_ai_questions(
    subject: str,
    chapter_slug: str,
    bucket: str = Query("all", description="all|high_probability|concept_builder|advanced"),
    limit:  int = Query(50,  ge=1, le=200),
    offset: int = Query(0,   ge=0),
):
    subject = subject.lower()
    chapter = _slug_to_chapter(chapter_slug)

    bucket_filter_val = bucket  # used in query

    try:
        with db_cursor() as cur:
            # Total count
            cur.execute("""
                SELECT COUNT(*) as cnt
                FROM ai_question_bank
                WHERE subject = %s
                  AND LOWER(chapter) = LOWER(%s)
                  AND (%s = 'all' OR bucket = %s)
            """, (subject, chapter, bucket_filter_val, bucket_filter_val))
            total = cur.fetchone()["cnt"]

            # Bucket counts
            cur.execute("""
                SELECT
                    SUM(CASE WHEN bucket='high_probability' THEN 1 ELSE 0 END) as hp,
                    SUM(CASE WHEN bucket='concept_builder'  THEN 1 ELSE 0 END) as cb,
                    SUM(CASE WHEN bucket='advanced'         THEN 1 ELSE 0 END) as adv,
                    COUNT(*) as total_all
                FROM ai_question_bank
                WHERE subject = %s AND LOWER(chapter) = LOWER(%s)
            """, (subject, chapter))
            bc = cur.fetchone()

            # Questions
            cur.execute("""
                SELECT id, question_text, options, correct_answer, solution,
                       difficulty, concept, bucket, priority_score,
                       requires_image, image_description
                FROM ai_question_bank
                WHERE subject = %s
                  AND LOWER(chapter) = LOWER(%s)
                  AND (%s = 'all' OR bucket = %s)
                ORDER BY
                    CASE bucket
                        WHEN 'high_probability' THEN 1
                        WHEN 'concept_builder'  THEN 2
                        WHEN 'advanced'         THEN 3
                        ELSE 4
                    END,
                    priority_score DESC
                LIMIT %s OFFSET %s
            """, (subject, chapter, bucket_filter_val, bucket_filter_val, limit, offset))
            rows = cur.fetchall()

        questions = []
        for r in rows:
            opts = r["options"]
            if isinstance(opts, str):
                opts = json.loads(opts)
            questions.append({
                "id":                r["id"],
                "question_text":     r["question_text"],
                "options":           opts,
                "correct_answer":    r["correct_answer"],
                "solution":          r["solution"],
                "difficulty":        r["difficulty"],
                "concept":           r["concept"],
                "bucket":            r["bucket"],
                "priority_score":    r["priority_score"],
                "requires_image":    r["requires_image"],
                "image_description": r["image_description"],
            })

        return {
            "chapter":  chapter,
            "subject":  subject,
            "bucket":   bucket,
            "total":    total,
            "offset":   offset,
            "questions": questions,
            "bucket_counts": {
                "high_probability": bc["hp"]        if bc else 0,
                "concept_builder":  bc["cb"]        if bc else 0,
                "advanced":         bc["adv"]       if bc else 0,
                "total":            bc["total_all"] if bc else 0,
            },
        }
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


# ─── GET /api/ai/coverage ──────────────────────────────────────────────────────

@router.get("/coverage")
def get_coverage():
    try:
        with db_cursor() as cur:
            cur.execute("""
                SELECT subject, chapter, chapter_label, priority,
                       target_count, generated_count, is_complete,
                       high_prob_count, concept_count, advanced_count,
                       last_generated
                FROM ai_chapter_coverage
                ORDER BY
                    CASE priority WHEN 'HIGH' THEN 1 WHEN 'MEDIUM' THEN 2 ELSE 3 END,
                    generated_count DESC
            """)
            rows = cur.fetchall()
        return {"coverage": [dict(r) for r in rows], "total": len(rows)}
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


# ─── GET /api/ai/stats ─────────────────────────────────────────────────────────

@router.get("/stats")
def get_stats():
    try:
        with db_cursor() as cur:
            cur.execute("SELECT COUNT(*) as cnt FROM ai_question_bank")
            total_qs = cur.fetchone()["cnt"]

            cur.execute("SELECT COUNT(*) as cnt FROM ai_chapter_coverage WHERE is_complete = TRUE")
            chapters_complete = cur.fetchone()["cnt"]

            cur.execute("""
                SELECT subject,
                       COUNT(DISTINCT chapter) as chapters,
                       COUNT(*) as questions
                FROM ai_question_bank GROUP BY subject
            """)
            by_subject = {r["subject"]: {"chapters": r["chapters"], "questions": r["questions"]}
                          for r in cur.fetchall()}

            cur.execute("""
                SELECT
                    SUM(CASE WHEN bucket='high_probability' THEN 1 ELSE 0 END) as hp,
                    SUM(CASE WHEN bucket='concept_builder'  THEN 1 ELSE 0 END) as cb,
                    SUM(CASE WHEN bucket='advanced'         THEN 1 ELSE 0 END) as adv,
                    SUM(CASE WHEN requires_image            THEN 1 ELSE 0 END) as img_needed
                FROM ai_question_bank
            """)
            bkt = cur.fetchone()

            cur.execute("SELECT MAX(created_at) as lu FROM ai_question_bank")
            lu = cur.fetchone()["lu"]

        return {
            "total_questions":   total_qs,
            "chapters_complete": chapters_complete,
            "by_subject":        by_subject,
            "by_bucket": {
                "high_probability": bkt["hp"]  if bkt else 0,
                "concept_builder":  bkt["cb"]  if bkt else 0,
                "advanced":         bkt["adv"] if bkt else 0,
            },
            "images_needed": bkt["img_needed"] if bkt else 0,
            "last_updated":  lu.isoformat() if lu else None,
        }
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))
