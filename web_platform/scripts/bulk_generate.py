from config import DB_PASS
"""
bulk_generate.py -- PYQNova AI Question Bank Generator
Generates NEET-style MCQs using Gemini 1.5 Pro and stores them in PostgreSQL.
Resumable: skips chapters already marked complete.
Usage:
    python scripts/bulk_generate.py           # full run
    python scripts/bulk_generate.py --test    # 1 chapter only
    python scripts/bulk_generate.py --subject physics  # one subject
    python scripts/bulk_generate.py --force   # re-generate even if complete
"""

import os, sys, json, time, re, argparse, logging
import psycopg2, psycopg2.extras
from datetime import datetime
from dotenv import load_dotenv

# Force UTF-8 output on Windows
if sys.stdout.encoding != 'utf-8':
    sys.stdout.reconfigure(encoding='utf-8')

load_dotenv(os.path.join(os.path.dirname(__file__), '..', '.env'))

try:
    from google import genai as genai_new
    from google.genai import types as genai_types
    USE_NEW_SDK = True
except ImportError:
    import google.generativeai as genai_old
    USE_NEW_SDK = False

logging.basicConfig(level=logging.INFO, format="%(levelname)s | %(message)s")
logger = logging.getLogger("bulk_gen")

# ─── Config ────────────────────────────────────────────────────────────────────

DB_PARAMS = {
    "host": "localhost", "dbname": "neet_db",
    "user": "postgres", "password": DB_PASS, "port": "5432"
}

GEMINI_API_KEY = os.getenv("GEMINI_API_KEY", "")

TARGET_COUNTS = {
    "🔥 Must Do":               {"total": 150, "high_prob": 50, "concept": 60, "advanced": 40},
    "⭐ High Priority":         {"total": 100, "high_prob": 35, "concept": 40, "advanced": 25},
    "[STAT] Medium-High Weightage": {"total": 75,  "high_prob": 25, "concept": 30, "advanced": 20},
    "[PROG] Gaining Importance":    {"total": 75,  "high_prob": 25, "concept": 30, "advanced": 20},
    "-> Standard":              {"total": 60,  "high_prob": 20, "concept": 25, "advanced": 15},
    "→ Standard":               {"total": 60,  "high_prob": 20, "concept": 25, "advanced": 15},
    "👀 Watch Out":             {"total": 50,  "high_prob": 20, "concept": 20, "advanced": 10},
    "[WARN]️ Was Important":        {"total": 50,  "high_prob": 15, "concept": 25, "advanced": 10},
    "💀 Skip for Now":          {"total": 30,  "high_prob": 10, "concept": 15, "advanced": 5},
    "DEFAULT":                  {"total": 60,  "high_prob": 20, "concept": 25, "advanced": 15},
}

BUCKET_PROMPTS = {
    "high_probability": """
Focus ONLY on concepts that appear repeatedly across multiple NEET papers.
Test the MOST FREQUENTLY ASKED concepts from this chapter.
Difficulty split: 40% easy, 45% medium, 15% hard.
A student who solves these questions must be prepared for 80% of what NEET asks from this chapter.
""",
    "concept_builder": """
Cover a WIDE range of concepts from this chapter.
Ensure comprehensive coverage of all major topics and subtopics.
Difficulty split: 25% easy, 50% medium, 25% hard.
These questions build a strong conceptual foundation.
""",
    "advanced": """
Generate CHALLENGING questions requiring multi-step reasoning, complex numericals, or tricky conceptual applications.
Difficulty split: 5% easy, 30% medium, 65% hard.
Only for students aiming for 360/360.
"""
}

PRIORITY_ORDER = {
    "🔥 Must Do": 0, "⭐ High Priority": 1,
    "[STAT] Medium-High Weightage": 2, "[PROG] Gaining Importance": 2,
    "→ Standard": 3, "-> Standard": 3,
    "👀 Watch Out": 4, "[WARN]️ Was Important": 5, "💀 Skip for Now": 6,
}

# ─── Database Setup ─────────────────────────────────────────────────────────────

def create_tables(conn):
    with conn.cursor() as cur:
        cur.execute("""
            CREATE TABLE IF NOT EXISTS ai_question_bank (
                id               SERIAL PRIMARY KEY,
                subject          TEXT NOT NULL,
                chapter          TEXT NOT NULL,
                question_text    TEXT NOT NULL,
                options          JSONB NOT NULL,
                correct_answer   TEXT NOT NULL,
                solution         TEXT DEFAULT '',
                difficulty       TEXT DEFAULT 'medium',
                concept          TEXT DEFAULT '',
                bucket           TEXT DEFAULT 'concept_builder',
                priority_score   FLOAT DEFAULT 50.0,
                generation_batch TEXT,
                requires_image   BOOLEAN DEFAULT FALSE,
                image_description TEXT DEFAULT '',
                created_at       TIMESTAMPTZ DEFAULT NOW()
            )
        """)
        cur.execute("""
            ALTER TABLE ai_question_bank
            ADD COLUMN IF NOT EXISTS requires_image BOOLEAN DEFAULT FALSE
        """)
        cur.execute("""
            ALTER TABLE ai_question_bank
            ADD COLUMN IF NOT EXISTS image_description TEXT DEFAULT ''
        """)
        cur.execute("""
            CREATE TABLE IF NOT EXISTS ai_chapter_coverage (
                id               SERIAL PRIMARY KEY,
                subject          TEXT NOT NULL,
                chapter          TEXT NOT NULL,
                chapter_label    TEXT,
                priority         TEXT,
                target_count     INTEGER DEFAULT 0,
                generated_count  INTEGER DEFAULT 0,
                high_prob_count  INTEGER DEFAULT 0,
                concept_count    INTEGER DEFAULT 0,
                advanced_count   INTEGER DEFAULT 0,
                is_complete      BOOLEAN DEFAULT FALSE,
                last_generated   TIMESTAMPTZ,
                UNIQUE(subject, chapter)
            )
        """)
        cur.execute("CREATE INDEX IF NOT EXISTS idx_aiqb_chapter ON ai_question_bank(subject, chapter)")
        cur.execute("CREATE INDEX IF NOT EXISTS idx_aiqb_bucket  ON ai_question_bank(chapter, bucket)")
        conn.commit()
    logger.info("DB tables ready.")

# ─── Helpers ────────────────────────────────────────────────────────────────────

def get_real_examples(conn, chapter, subject, limit=6):
    try:
        with conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor) as cur:
            cur.execute("""
                SELECT question_text, options::text, correct_answer, solution, year
                FROM neet_pyqs
                WHERE LOWER(chapter) = LOWER(%s) AND LOWER(subject) = LOWER(%s)
                ORDER BY year DESC LIMIT %s
            """, (chapter, subject, limit))
            rows = cur.fetchall()
        if not rows:
            return ""
        out = []
        for i, r in enumerate(rows, 1):
            out.append(f"{i}. [{r['year']}] {r['question_text']}\n   Ans: {r['correct_answer']}")
        return "\n".join(out)
    except Exception as e:
        logger.warning(f"Could not fetch examples: {e}")
        return ""


def build_prompt(subject, chapter, chapter_data, bucket_type, count, real_examples):
    trend_ctx = f"""
NEET TREND DATA:
  Weightage: {chapter_data.get('weightage_pct', 0):.1f}% of {subject} questions
  Priority label: {chapter_data.get('label', 'Standard')}
  Last 3 years: {chapter_data.get('last_3yr_count', 0)} questions
  Previous 3 years: {chapter_data.get('prev_3yr_count', 0)} questions
  Total in DB (2005-2026): {chapter_data.get('total_questions', 0)}
  Trend: {chapter_data.get('trend', 'STABLE')}
"""
    examples_section = ""
    if real_examples:
        examples_section = f"""
REAL NEET QUESTIONS FOR STYLE REFERENCE:
(Match this exact style, difficulty and format. Do NOT repeat or paraphrase them.)
{real_examples}
"""

    return f"""You are an expert NEET question setter with 20 years experience creating questions for NTA.
Your task: Generate exactly {count} NEET-style MCQ questions on "{chapter}" from {subject.capitalize()}.

{trend_ctx}

BUCKET TYPE: {bucket_type.upper().replace('_', ' ')}
{BUCKET_PROMPTS[bucket_type]}

{examples_section}

STRICT REQUIREMENTS:
1. Questions must perfectly match NEET-UG standard level. Do NOT cross into tough JEE Advanced multi-variable territory.
2. All concepts must strictly map within the standard NCERT core syllabus framework.
3. Options must be clear, non-overlapping, and completely plausible.
4. Correct answer must be scientifically accurate and indisputable.
5. Solutions must be step-by-step and provide rich explanations referencing NCERT conventions.
6. Use correct LaTeX syntax for mathematical/scientific expressions. Example: $E = mc^2$.
7. For Physics/Chemistry: Maintain a solid mix of conceptual theory questions and numerical problems in appropriate proportions for the bucket type.
8. For Biology: Questions should be heavily fact-oriented and text-book specific — directly traceable to NCERT lines, diagrams descriptions, or examples.
9. Avoid questions requiring external diagrams unless you set requires_image to true with a detailed image_description.
10. CRITICAL JSON RULE: You MUST escape all inner double quotes using backslash (\\") and all LaTeX backslashes using double backslash (\\\\) inside your JSON string values. Never break the JSON structure. The entire response must be parseable by Python's json.loads() without any modification.

IMAGE SEGREGATION PROTOCOL:
- If a question inherently becomes much better or more realistic with a diagram, circuit, or biological structure:
  1. Set "requires_image" to true.
  2. Write the question text assuming the image exists (e.g., "In the given circuit diagram...").
  3. Provide a highly detailed prompt blueprint in "image_description" so an AI image generator can recreate the exact image.
- If the question does not need any image, set "requires_image" to false and "image_description" to "".

PRIORITY SCORE: Assign 0-100 based on NEET likelihood:
  80-100: Appeared in 3+ NEET papers
  60-79:  Appeared in 1-2 recent papers
  40-59:  Core concept, likely to appear
  20-39:  Secondary concept
  0-19:   Rarely tested

OUTPUT FORMAT (ONLY valid JSON, zero markdown, no code fences):
{{
  "questions": [
    {{
      "question_text": "Complete question here...",
      "options": {{"A": "...", "B": "...", "C": "...", "D": "..."}},
      "correct_answer": "A",
      "solution": "Step by step explanation. Reference: NCERT Class X Chapter Y",
      "difficulty": "medium",
      "concept": "Specific concept name",
      "priority_score": 85.0,
      "requires_image": false,
      "image_description": ""
    }}
  ]
}}

Generate exactly {count} questions. Return ONLY the JSON. No text before or after. No markdown code blocks."""


def call_gemini(prompt, model, retries=3):
    for attempt in range(retries):
        try:
            if USE_NEW_SDK:
                response = model.models.generate_content(
                    model="gemini-1.5-flash",
                    contents=prompt,
                    config=genai_types.GenerateContentConfig(
                        temperature=0.75,
                        top_p=0.92,
                        max_output_tokens=65536,
                    )
                )
                return response.text
            else:
                response = model.generate_content(
                    prompt,
                    generation_config={
                        "temperature": 0.75,
                        "top_p": 0.92,
                        "max_output_tokens": 65536,
                    }
                )
                return response.text
        except Exception as e:
            if attempt < retries - 1:
                wait = (attempt + 1) * 15
                logger.warning(f"Gemini error: {e}. Retry in {wait}s...")
                time.sleep(wait)
            else:
                raise


def fix_latex_escaping(text):
    """Fix unescaped LaTeX backslashes inside JSON string values.
    Handles \\uparrow, \\downarrow, \\frac, \\alpha etc.
    """
    result = []
    in_string = False
    i = 0
    while i < len(text):
        c = text[i]
        if c == '"' and (i == 0 or text[i-1] != '\\'):
            in_string = not in_string
            result.append(c)
        elif in_string and c == '\\':
            next_c = text[i+1] if i + 1 < len(text) else ''
            if next_c in ('"', '\\', '/', 'n', 'r', 't', 'b', 'f'):
                # Standard JSON escape — keep
                result.append(c)
            elif next_c == 'u':
                # Only valid \uXXXX if followed by 4 hex digits
                hex_seq = text[i+2:i+6] if i + 6 <= len(text) else ''
                if len(hex_seq) == 4 and all(h in '0123456789abcdefABCDEF' for h in hex_seq):
                    result.append(c)  # valid unicode escape
                else:
                    result.append('\\\\')  # LaTeX \uparrow etc
            else:
                # LaTeX: \frac, \alpha, \downarrow, \text etc
                result.append('\\\\')
        else:
            result.append(c)
        i += 1
    return ''.join(result)


def extract_question_objects(text):
    """Last-resort: extract individual question JSON objects via regex."""
    pattern = r'\{[^{}]*"question_text"[^{}]*"options"[^{}]*"correct_answer"[^{}]*\}'
    matches = re.findall(pattern, text, re.DOTALL)
    questions = []
    for m in matches:
        try:
            q = json.loads(m)
            questions.append(q)
        except Exception:
            try:
                q = json.loads(fix_latex_escaping(m))
                questions.append(q)
            except Exception:
                pass
    return questions


def parse_questions(raw_text, subject, chapter, bucket, batch_id):
    try:
        # Strategy 1: Strip markdown fences
        clean = re.sub(r'```json\s*', '', raw_text)
        clean = re.sub(r'```\s*', '', clean).strip()

        data = None

        # Strategy 2: Direct JSON parse
        try:
            data = json.loads(clean)
        except json.JSONDecodeError:
            pass

        # Strategy 3: Fix LaTeX escaping then parse
        if data is None:
            try:
                data = json.loads(fix_latex_escaping(clean))
            except json.JSONDecodeError:
                pass

        # Strategy 4: Extract outermost {...} block then fix + parse
        if data is None:
            match = re.search(r'\{[\s\S]*\}', clean)
            if match:
                block = match.group()
                try:
                    data = json.loads(block)
                except json.JSONDecodeError:
                    try:
                        data = json.loads(fix_latex_escaping(block))
                    except json.JSONDecodeError:
                        pass

        # Strategy 5: Extract individual question objects (last resort)
        if data is None:
            raw_qs = extract_question_objects(clean)
            logger.warning(f"  [WARN] Full JSON failed — recovered {len(raw_qs)} question(s) via object extraction")
        else:
            raw_qs = data.get("questions", [])

        if not raw_qs:
            # Dump raw response for debugging
            dump_path = f"parse_fail_{subject}_{bucket}.txt"
            try:
                with open(dump_path, 'w', encoding='utf-8') as f:
                    f.write(raw_text)  # full response
                logger.error(f"  [ERR] All parse strategies failed. Raw response dumped to: {dump_path}")
            except Exception:
                logger.error(f"  [ERR] All parse strategies failed. First 300 chars: {repr(raw_text[:300])}")
            return []

        valid = []
        for q in raw_qs:
            # Required fields
            if not all(k in q for k in ("question_text", "options", "correct_answer")):
                continue
            opts = q.get("options", {})
            if not all(k in opts for k in ("A", "B", "C", "D")):
                continue
            if q.get("correct_answer", "").strip().upper() not in ("A", "B", "C", "D"):
                continue

            difficulty = q.get("difficulty", "medium").lower()
            if difficulty not in ("easy", "medium", "hard"):
                difficulty = "medium"

            try:
                pscore = float(q.get("priority_score", 50.0))
                pscore = max(0.0, min(100.0, pscore))
            except (TypeError, ValueError):
                pscore = 50.0

            valid.append({
                "subject":           subject,
                "chapter":           chapter,
                "question_text":     str(q.get("question_text", "")).strip(),
                "options":           {k: str(v).strip() for k, v in opts.items()},
                "correct_answer":    q.get("correct_answer", "").strip().upper(),
                "solution":          str(q.get("solution", "")).strip(),
                "difficulty":        difficulty,
                "concept":           str(q.get("concept", "")).strip(),
                "bucket":            bucket,
                "priority_score":    pscore,
                "generation_batch":  batch_id,
                "requires_image":    bool(q.get("requires_image", False)),
                "image_description": str(q.get("image_description", "")).strip(),
            })

        logger.info(f"    Parsed {len(valid)}/{len(raw_qs)} valid questions")
        return valid
    except Exception as e:
        logger.error(f"Parse error: {e}")
        return []


def save_questions(conn, questions):
    if not questions:
        return
    with conn.cursor() as cur:
        psycopg2.extras.execute_batch(
            cur,
            """INSERT INTO ai_question_bank
               (subject, chapter, question_text, options, correct_answer,
                solution, difficulty, concept, bucket, priority_score,
                generation_batch, requires_image, image_description)
               VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)""",
            [(q["subject"], q["chapter"], q["question_text"],
              json.dumps(q["options"]), q["correct_answer"],
              q["solution"], q["difficulty"], q["concept"],
              q["bucket"], q["priority_score"], q["generation_batch"],
              q["requires_image"], q["image_description"])
             for q in questions],
            page_size=50
        )
        conn.commit()


def update_coverage(conn, subject, chapter, chapter_data, targets, bucket_counts):
    total_gen = sum(bucket_counts.values())
    target_total = targets.get("total", 60)
    is_complete = total_gen >= int(target_total * 0.7)  # 70% threshold = complete

    with conn.cursor() as cur:
        cur.execute("""
            INSERT INTO ai_chapter_coverage
                (subject, chapter, chapter_label, priority, target_count,
                 generated_count, high_prob_count, concept_count,
                 advanced_count, is_complete, last_generated)
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, NOW())
            ON CONFLICT (subject, chapter) DO UPDATE SET
                generated_count = EXCLUDED.generated_count,
                high_prob_count = EXCLUDED.high_prob_count,
                concept_count   = EXCLUDED.concept_count,
                advanced_count  = EXCLUDED.advanced_count,
                is_complete     = EXCLUDED.is_complete,
                last_generated  = NOW()
        """, (
            subject, chapter,
            chapter_data.get("label", "Standard"),
            chapter_data.get("priority", "MEDIUM"),
            target_total, total_gen,
            bucket_counts.get("high_probability", 0),
            bucket_counts.get("concept_builder", 0),
            bucket_counts.get("advanced", 0),
            is_complete,
        ))
        conn.commit()


def generate_chapter(conn, model, subject, chapter, chapter_data, batch_id, force=False):
    # Skip if already complete
    if not force:
        with conn.cursor() as cur:
            cur.execute(
                "SELECT is_complete FROM ai_chapter_coverage WHERE subject=%s AND chapter=%s",
                (subject, chapter)
            )
            row = cur.fetchone()
            if row and row[0]:
                print(f"  [OK] Already complete -- skipping")
                return

    label = chapter_data.get("label", "DEFAULT")
    targets = TARGET_COUNTS.get(label, TARGET_COUNTS["DEFAULT"])
    examples = get_real_examples(conn, chapter, subject)

    buckets = [
        ("high_probability", targets["high_prob"]),
        ("concept_builder",  targets["concept"]),
        ("advanced",         targets["advanced"]),
    ]

    bucket_counts = {}
    BATCH_SIZE = 10  # Max questions per API call to avoid truncation
    for bucket_type, count in buckets:
        print(f"  [...] {bucket_type} -- generating {count} questions in batches of {BATCH_SIZE}...")
        all_questions = []
        remaining = count
        batch_num = 0
        try:
            while remaining > 0:
                batch_count = min(BATCH_SIZE, remaining)
                batch_num += 1
                print(f"      Batch {batch_num}: requesting {batch_count} questions...")
                prompt = build_prompt(subject, chapter, chapter_data, bucket_type, batch_count, examples)
                raw = call_gemini(prompt, model)
                questions = parse_questions(raw, subject, chapter, bucket_type, batch_id)
                if questions:
                    all_questions.extend(questions)
                    remaining -= len(questions)
                    print(f"      Batch {batch_num}: got {len(questions)} questions ({len(all_questions)}/{count} total)")
                else:
                    print(f"      Batch {batch_num}: parse failed — skipping batch")
                    remaining -= batch_count  # avoid infinite loop
                time.sleep(3)
            if all_questions:
                save_questions(conn, all_questions)
                bucket_counts[bucket_type] = len(all_questions)
                img_count = sum(1 for q in all_questions if q["requires_image"])
                print(f"  [OK] Saved {len(all_questions)}/{count} (needs image: {img_count})")
            else:
                print(f"  [ERR] Parse failed for all batches in {bucket_type}")
                bucket_counts[bucket_type] = 0
        except Exception as e:
            print(f"  [ERR] Error in {bucket_type}: {e}")
            bucket_counts[bucket_type] = len(all_questions)  # save whatever we got

        time.sleep(4)  # Rate limit

    update_coverage(conn, subject, chapter, chapter_data, targets, bucket_counts)
    total = sum(bucket_counts.values())
    print(f"  [STAT] Chapter total: {total} questions | HP:{bucket_counts.get('high_probability',0)} CB:{bucket_counts.get('concept_builder',0)} ADV:{bucket_counts.get('advanced',0)}")


# ─── Main ────────────────────────────────────────────────────────────────────────

def main():
    parser = argparse.ArgumentParser(description="PYQNova AI Question Bank Generator")
    parser.add_argument("--test",    action="store_true", help="Run only first chapter")
    parser.add_argument("--force",   action="store_true", help="Re-generate even if complete")
    parser.add_argument("--subject", type=str, default=None, help="Only one subject (physics/chemistry/biology)")
    args = parser.parse_args()

    print("[*] PYQNova AI Question Bank Generator")
    print("=" * 55)

    if not GEMINI_API_KEY:
        print("[ERROR] GEMINI_API_KEY not set in .env -- aborting.")
        sys.exit(1)

    if USE_NEW_SDK:
        model = genai_new.Client(api_key=GEMINI_API_KEY)
        print("[OK] Gemini 1.5 Pro initialized (new SDK)")
    else:
        genai_old.configure(api_key=GEMINI_API_KEY)
        model = genai_old.GenerativeModel("gemini-1.5-flash")
        print("[OK] Gemini 1.5 Pro initialized (legacy SDK)")

    conn = psycopg2.connect(**DB_PARAMS)
    create_tables(conn)

    # Load trends
    trends_path = os.path.join(os.path.dirname(__file__), '..', 'data', 'trends.json')
    with open(trends_path) as f:
        trends = json.load(f)

    subjects_to_run = [args.subject] if args.subject else ["biology", "physics", "chemistry"]

    all_chapters = []
    for subject in subjects_to_run:
        subj_data = trends.get("subjects", {}).get(subject, {})
        chapters = subj_data.get("chapters", {})
        for ch_name, ch_data in chapters.items():
            all_chapters.append({
                "subject": subject,
                "chapter": ch_name,
                "data":    ch_data,
                "score":   ch_data.get("composite_score", 0),
                "label":   ch_data.get("label", "DEFAULT"),
            })

    # Sort: Must Do first, then by composite_score
    all_chapters.sort(key=lambda x: (
        PRIORITY_ORDER.get(x["label"], 7),
        -x["score"]
    ))

    if args.test:
        all_chapters = all_chapters[:1]
        print(f"[TEST] TEST MODE -- running 1 chapter only")

    batch_id = datetime.now().strftime("%Y%m%d_%H%M")
    total = len(all_chapters)
    print(f"[STAT] Chapters to process: {total}")
    print(f"[TAG]️  Batch: {batch_id}\n")

    for idx, ch in enumerate(all_chapters, 1):
        print(f"\n[{idx}/{total}] {ch['subject'].upper()} → {ch['chapter']} ({ch['label']})")
        try:
            generate_chapter(conn, model, ch["subject"], ch["chapter"], ch["data"], batch_id, force=args.force)
        except Exception as e:
            print(f"  [ERR] FATAL ERROR: {e} -- skipping chapter")
            continue

        # Progress summary every 10 chapters
        if idx % 10 == 0 and not args.test:
            with conn.cursor() as cur:
                cur.execute("""
                    SELECT subject, COUNT(*) as done, SUM(generated_count) as qs
                    FROM ai_chapter_coverage WHERE is_complete = TRUE
                    GROUP BY subject
                """)
                print(f"\n[PROG] PROGRESS:")
                for r in cur.fetchall():
                    print(f"   {r[0]}: {r[1]} chapters done, {r[2]} questions")

    # Final summary
    print("\n" + "=" * 55)
    print("[OK] GENERATION COMPLETE!")
    with conn.cursor() as cur:
        cur.execute("""
            SELECT subject,
                   COUNT(DISTINCT chapter) as chapters,
                   COUNT(*) as questions,
                   SUM(CASE WHEN bucket='high_probability' THEN 1 ELSE 0 END) as hp,
                   SUM(CASE WHEN bucket='concept_builder'  THEN 1 ELSE 0 END) as cb,
                   SUM(CASE WHEN bucket='advanced'         THEN 1 ELSE 0 END) as adv,
                   SUM(CASE WHEN requires_image            THEN 1 ELSE 0 END) as img
            FROM ai_question_bank WHERE generation_batch = %s
            GROUP BY subject
        """, (batch_id,))
        rows = cur.fetchall()
        print(f"\n{'Subject':<12} {'Chapters':<10} {'Total':<8} {'HP':<6} {'CB':<6} {'Adv':<6} {'ImgNeeded':<10}")
        print("-" * 65)
        for r in rows:
            print(f"{r[0]:<12} {r[1]:<10} {r[2]:<8} {r[3]:<6} {r[4]:<6} {r[5]:<6} {r[6]:<10}")

    conn.close()


if __name__ == "__main__":
    main()
