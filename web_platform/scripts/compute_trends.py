"""
compute_trends.py
-----------------
Connects to the neet_db PostgreSQL database, computes chapter-level and
subject-level trend statistics, and writes the result to
web_platform/data/trends.json.

Run directly:  python scripts/compute_trends.py
"""

import os
import sys
import json
import time
import re
from collections import Counter, defaultdict
from datetime import datetime, timezone

# ── Path setup: allow imports from web_platform/ root ──────────────────────
SCRIPT_DIR  = os.path.dirname(os.path.abspath(__file__))
BASE_DIR    = os.path.dirname(SCRIPT_DIR)   # web_platform/
DATA_DIR    = os.path.join(BASE_DIR, "data")
OUTPUT_FILE = os.path.join(DATA_DIR, "trends.json")

sys.path.insert(0, BASE_DIR)

import psycopg2
import psycopg2.extras
from config import DB_HOST, DB_NAME, DB_USER, DB_PASS, DB_PORT, DATABASE_URL

# ── Year range ──────────────────────────────────────────────────────────────
YEAR_START = 2005
YEAR_END   = 2026
ALL_YEARS  = list(range(YEAR_START, YEAR_END + 1))

RECENT_5_START   = 2022   # 2022-2026 inclusive  → 5 years
PREVIOUS_5_START = 2017   # 2017-2021 inclusive   → 5 years

# ── Stopwords for keyword extraction ────────────────────────────────────────
STOPWORDS = {
    "the","a","an","is","are","of","in","to","from","and","or","not","by","be",
    "it","its","this","that","these","those","at","as","for","on","with","which",
    "was","were","has","have","had","been","will","would","can","could","may",
    "might","shall","should","do","does","did","if","then","when","where","how",
    "what","all","each","one","two","three","per","more","less","than","so","but",
    "he","she","they","we","you","i","me","him","her","them","us","my","your",
    "his","their","our","into","about","given","between","during","after","before",
    "both","also","only","very","any","no","yes","up","down","out","over","under",
    "through","same","such","some","other","most","both","either","neither",
    "correct","incorrect","following","statement","statements","below","above",
    "among","along","while","because","since","although","however","therefore",
}

# ── Domain-specific important terms to boost ────────────────────────────────
DOMAIN_TERMS = {
    # physics
    "force","energy","power","velocity","acceleration","momentum","torque",
    "electric","magnetic","field","charge","current","voltage","resistance",
    "capacitor","inductor","lens","mirror","refraction","reflection","wave",
    "frequency","amplitude","period","oscillation","photon","electron","proton",
    "nucleus","radioactive","decay","fission","fusion","pressure","volume",
    "temperature","entropy","enthalpy","gravity","orbit","escape","kinetic",
    "potential","work","impulse","friction","tension","normal","circuit","diode",
    "transistor","semiconductor","doppler","diffraction","interference","polarization",
    # chemistry
    "bond","molecule","atom","ion","reaction","oxidation","reduction","acid","base",
    "pH","buffer","solution","concentration","molarity","mole","electron","orbital",
    "hybridization","resonance","isomer","polymer","monomer","alkane","alkene",
    "alkyne","benzene","ester","ether","alcohol","aldehyde","ketone","carboxylic",
    "amine","amide","halide","coordination","complex","crystal","lattice","entropy",
    "enthalpy","gibbs","equilibrium","catalyst","enzyme","activation","exothermic",
    "endothermic","electrolysis","galvanic","periodic","table","noble",
    # biology
    "cell","nucleus","mitochondria","chloroplast","dna","rna","protein","enzyme",
    "membrane","ribosome","chromosome","gene","allele","mutation","evolution",
    "natural","selection","meiosis","mitosis","photosynthesis","respiration",
    "glycolysis","krebs","atp","hormone","receptor","neural","synapse","reflex",
    "digestion","absorption","excretion","nephron","heart","blood","immunity",
    "antibody","antigen","vaccine","pathogen","virus","bacteria","fungi","plant",
    "root","stem","leaf","flower","seed","fruit","ecosystem","population","community",
}


def get_connection():
    """Return a psycopg2 connection."""
    if DATABASE_URL:
        return psycopg2.connect(DATABASE_URL)
    return psycopg2.connect(
        host=DB_HOST, dbname=DB_NAME,
        user=DB_USER, password=DB_PASS, port=DB_PORT,
    )


def extract_keywords(texts: list[str], top_n: int = 5) -> list[str]:
    """Return the top N meaningful words from a list of question texts."""
    words = []
    for text in texts:
        cleaned = re.sub(r"[^a-zA-Z\s]", " ", text.lower())
        for w in cleaned.split():
            if len(w) >= 4 and w not in STOPWORDS:
                words.append(w)

    freq = Counter(words)
    # Boost domain terms
    boosted = {w: (cnt * 3 if w in DOMAIN_TERMS else cnt) for w, cnt in freq.items()}
    return [w for w, _ in sorted(boosted.items(), key=lambda x: -x[1])[:top_n]]


def build_year_wise(rows) -> dict:
    """Build {str(year): count} for all years 2005-2026."""
    yw = {str(y): 0 for y in ALL_YEARS}
    for r in rows:
        yr = r["year"]
        if yr and YEAR_START <= yr <= YEAR_END:
            yw[str(yr)] = yw.get(str(yr), 0) + 1
    return yw


def compute():
    t0 = time.time()
    os.makedirs(DATA_DIR, exist_ok=True)

    conn = get_connection()
    cur  = conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor)

    # ── Fetch all questions ─────────────────────────────────────────────────
    cur.execute("""
        SELECT subject, chapter, year, question_text
        FROM neet_pyqs
        WHERE subject IS NOT NULL AND chapter IS NOT NULL AND year IS NOT NULL
        ORDER BY subject, chapter, year
    """)
    all_rows = cur.fetchall()
    cur.close()
    conn.close()

    # ── Group by subject → chapter ──────────────────────────────────────────
    by_subj_chap: dict[str, dict[str, list]] = defaultdict(lambda: defaultdict(list))
    for r in all_rows:
        subj  = (r["subject"] or "").strip().lower()
        chap  = (r["chapter"] or "").strip()
        by_subj_chap[subj][chap].append(r)

    subjects_out = {}
    overall_most_asked_chap = None
    overall_most_asked_cnt  = 0
    hottest_chapter         = None
    hottest_score           = -1
    subject_totals          = {}

    for subj_key in ["physics", "chemistry", "biology"]:
        chap_dict   = by_subj_chap.get(subj_key, {})
        subj_total  = sum(len(v) for v in chap_dict.values())
        subject_totals[subj_key] = subj_total

        # Subject-level year_wise
        subj_year_wise = {str(y): 0 for y in ALL_YEARS}
        for rows in chap_dict.values():
            for r in rows:
                yr = r["year"]
                if yr and YEAR_START <= yr <= YEAR_END:
                    subj_year_wise[str(yr)] += 1

        chapters_out = {}
        for chap_name, rows in chap_dict.items():
            total_q     = len(rows)
            year_wise   = build_year_wise(rows)

            recent_5yr  = sum(
                cnt for yr, cnt in year_wise.items()
                if int(yr) >= RECENT_5_START
            )
            prev_5yr    = sum(
                cnt for yr, cnt in year_wise.items()
                if PREVIOUS_5_START <= int(yr) < RECENT_5_START
            )

            recent_pct  = round((recent_5yr / total_q * 100), 1) if total_q else 0.0

            if recent_5yr > prev_5yr:
                trend = "rising"
            elif recent_5yr < prev_5yr:
                trend = "falling"
            else:
                trend = "stable"

            # Years that actually had questions
            active_years = [int(yr) for yr, cnt in year_wise.items() if cnt > 0]
            span         = (max(active_years) - min(active_years) + 1) if active_years else 1
            avg_per_year = round(total_q / span, 2)

            # Peak year
            peak_yr    = max(year_wise, key=lambda y: year_wise[y]) if year_wise else str(YEAR_END)
            peak_cnt   = year_wise[peak_yr]

            # Weightage % within subject
            wt_pct = round((total_q / subj_total * 100), 1) if subj_total else 0.0

            # Hot keywords
            texts    = [r["question_text"] or "" for r in rows]
            keywords = extract_keywords(texts)

            # Overall most asked
            if total_q > overall_most_asked_cnt:
                overall_most_asked_cnt  = total_q
                overall_most_asked_chap = f"{chap_name} ({subj_key.title()})"

            # Hottest chapter: rising + high recent count
            hot_score = recent_5yr * (2 if trend == "rising" else 1)
            if hot_score > hottest_score:
                hottest_score   = hot_score
                hottest_chapter = f"{chap_name} ({subj_key.title()})"

            chapters_out[chap_name] = {
                "total_questions":  total_q,
                "year_wise":        year_wise,
                "recent_5yr_count": recent_5yr,
                "recent_5yr_pct":   recent_pct,
                "prev_5yr_count":   prev_5yr,
                "trend_direction":  trend,
                "avg_per_year":     avg_per_year,
                "peak_year":        int(peak_yr),
                "peak_year_count":  peak_cnt,
                "subject":          subj_key,
                "weightage_pct":    wt_pct,
                "hot_keywords":     keywords,
            }

        # Top 5 chapters by recent_5yr_count
        top_chapters = sorted(
            chapters_out.keys(),
            key=lambda c: chapters_out[c]["recent_5yr_count"],
            reverse=True,
        )[:5]

        display_name = subj_key.title()
        print(f"Computing trends for {display_name}... {len(chapters_out)} chapters done")

        subjects_out[subj_key] = {
            "total":        subj_total,
            "year_wise":    subj_year_wise,
            "top_chapters": top_chapters,
            "chapters":     chapters_out,
        }

    # ── Overall stats ───────────────────────────────────────────────────────
    overall = {
        "total_questions":    len(all_rows),
        "years_covered":      f"{YEAR_START}-{YEAR_END}",
        "subject_totals":     subject_totals,
        "most_asked_chapter": overall_most_asked_chap,
        "hottest_chapter":    hottest_chapter,
    }

    result = {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "overall":      overall,
        "subjects":     subjects_out,
    }

    with open(OUTPUT_FILE, "w", encoding="utf-8") as f:
        json.dump(result, f, ensure_ascii=False, indent=2)

    elapsed = round(time.time() - t0, 2)
    print(f"Saved to data/trends.json — Total time: {elapsed}s")
    return result


if __name__ == "__main__":
    compute()
