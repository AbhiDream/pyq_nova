"""
compute_trends.py  —  Multi-metric composite scoring system
"""
import os, sys, json, time, re
from collections import Counter, defaultdict
from datetime import datetime, timezone

SCRIPT_DIR  = os.path.dirname(os.path.abspath(__file__))
BASE_DIR    = os.path.dirname(SCRIPT_DIR)
DATA_DIR    = os.path.join(BASE_DIR, "data")
OUTPUT_FILE = os.path.join(DATA_DIR, "trends.json")
sys.path.insert(0, BASE_DIR)

import psycopg2, psycopg2.extras
from config import DB_HOST, DB_NAME, DB_USER, DB_PASS, DB_PORT, DATABASE_URL

YEAR_START   = 2005
YEAR_END     = 2026
ALL_YEARS    = list(range(YEAR_START, YEAR_END + 1))
TOTAL_YEARS  = len(ALL_YEARS)   # 22
LAST_3_YRS   = [2023, 2024, 2025, 2026]
PREV_3_YRS   = [2020, 2021, 2022]
RECENT_BONUS = [2024, 2025, 2026]

STOPWORDS = {
    "the","a","an","is","are","of","in","to","from","and","or","not","by","be",
    "it","its","this","that","these","those","at","as","for","on","with","which",
    "was","were","has","have","had","been","will","would","can","could","may",
    "might","shall","should","do","does","did","if","then","when","where","how",
    "what","all","each","one","two","three","per","more","less","than","so","but",
    "he","she","they","we","you","i","me","him","her","them","us","my","your",
    "his","their","our","into","about","given","between","during","after","before",
    "both","also","only","very","any","no","yes","up","down","out","over","under",
    "through","same","such","some","other","most","either","neither",
    "correct","incorrect","following","statement","statements","below","above",
    "among","along","while","because","since","although","however","therefore",
}
DOMAIN_TERMS = {
    "force","energy","power","velocity","acceleration","momentum","torque",
    "electric","magnetic","field","charge","current","voltage","resistance",
    "capacitor","inductor","lens","mirror","refraction","reflection","wave",
    "frequency","amplitude","period","oscillation","photon","electron","proton",
    "nucleus","radioactive","decay","fission","fusion","pressure","volume",
    "temperature","entropy","enthalpy","gravity","orbit","kinetic","potential",
    "bond","molecule","atom","ion","reaction","oxidation","reduction","acid","base",
    "solution","concentration","molarity","mole","orbital","hybridization",
    "resonance","isomer","polymer","alkane","alkene","alkyne","benzene","ester",
    "alcohol","aldehyde","ketone","carboxylic","amine","coordination","crystal",
    "equilibrium","catalyst","enzyme","activation","electrolysis","galvanic",
    "cell","mitochondria","chloroplast","dna","rna","protein","membrane",
    "ribosome","chromosome","gene","allele","mutation","evolution","meiosis",
    "mitosis","photosynthesis","respiration","glycolysis","krebs","atp","hormone",
    "receptor","neural","synapse","digestion","absorption","excretion","nephron",
    "immunity","antibody","antigen","vaccine","pathogen","ecosystem",
}


def get_connection():
    if DATABASE_URL:
        return psycopg2.connect(DATABASE_URL)
    return psycopg2.connect(host=DB_HOST, dbname=DB_NAME,
                            user=DB_USER, password=DB_PASS, port=DB_PORT)


def extract_keywords(texts, top_n=5):
    words = []
    for text in texts:
        cleaned = re.sub(r"[^a-zA-Z\s]", " ", (text or "").lower())
        for w in cleaned.split():
            if len(w) >= 4 and w not in STOPWORDS:
                words.append(w)
    freq    = Counter(words)
    boosted = {w: (cnt * 3 if w in DOMAIN_TERMS else cnt) for w, cnt in freq.items()}
    return [w for w, _ in sorted(boosted.items(), key=lambda x: -x[1])[:top_n]]


def build_year_wise(rows):
    yw = {str(y): 0 for y in ALL_YEARS}
    for r in rows:
        yr = r["year"]
        if yr and YEAR_START <= int(yr) <= YEAR_END:
            yw[str(int(yr))] += 1
    return yw


def classify_chapter(year_wise, total_q, subj_total, num_chapters):
    """
    Multi-metric composite scoring (0-100) with subject-relative thresholds.

    FIX 1: Priority thresholds are relative to chapter count, not fixed.
    FIX 2: RISING threshold relaxed to recency_score >= 0.50 AND last_3yr >= 2.
    FIX 3: HIGH+STABLE+appeared_recently also earns 'Must Do'.
    FIX 4: M1 uses relative_weightage normalised against high_threshold.
    """
    last_3yr  = sum(year_wise.get(str(y), 0) for y in LAST_3_YRS)
    prev_3yr  = sum(year_wise.get(str(y), 0) for y in PREV_3_YRS)
    appeared_recently = any(year_wise.get(str(y), 0) > 0 for y in RECENT_BONUS)
    years_with_q = sum(1 for v in year_wise.values() if v > 0)

    # ── FIX 1: Subject-relative priority thresholds ──────────────────────────
    expected_avg     = 100.0 / max(num_chapters, 1)
    high_threshold   = round(expected_avg * 1.25, 4)
    medium_threshold = round(expected_avg * 0.65, 4)

    weightage_pct = round(total_q / subj_total * 100, 2) if subj_total else 0.0

    if weightage_pct >= high_threshold:
        priority = "HIGH"
    elif weightage_pct >= medium_threshold:
        priority = "MEDIUM"
    else:
        priority = "LOW"

    # ── FIX 2: Relaxed recency thresholds ────────────────────────────────────
    total_recent  = last_3yr + prev_3yr
    recency_score = round(last_3yr / max(total_recent, 1), 4) if total_recent > 0 else 0.0

    if not appeared_recently:
        trend = "DEAD"
    elif recency_score >= 0.50 and last_3yr >= 2:
        trend = "RISING"
    elif recency_score <= 0.30 and appeared_recently:
        trend = "FALLING"
    else:
        trend = "STABLE"

    # ── FIX 4: Relative weightage in composite score ──────────────────────────
    relative_weightage = min((weightage_pct / max(high_threshold, 0.01)) * 100, 100)
    m1 = relative_weightage * 0.50
    m2 = recency_score * 25.0
    m3 = round(years_with_q / TOTAL_YEARS, 4) * 20.0
    m4 = 5.0 if appeared_recently else 0.0
    consistency = round(years_with_q / TOTAL_YEARS, 4)

    composite_score = round(m1 + m2 + m3 + m4, 2)

    # ── FIX 3: Expanded Must Do conditions ───────────────────────────────────
    if   priority == "HIGH"   and trend == "RISING":
        label = "\U0001f525 Must Do"
    elif priority == "HIGH"   and trend == "STABLE" and appeared_recently:
        label = "\U0001f525 Must Do"
    elif priority == "HIGH"   and trend == "FALLING":
        label = "\u2b50 High Priority"
    elif priority == "HIGH"   and trend == "DEAD":
        label = "\u26a0\ufe0f Was Important"
    elif priority == "MEDIUM" and trend == "RISING":
        label = "\U0001f4ca Medium-High Weightage"
    elif priority == "MEDIUM" and trend == "STABLE":
        label = "\u2192 Standard"
    elif priority == "LOW"    and trend == "DEAD":
        label = "\U0001f480 Skip for Now"
    elif priority == "LOW"    and trend == "RISING":
        label = "\U0001f440 Watch Out"
    else:
        label = "\u2192 Standard"

    return {
        "weightage_pct":     weightage_pct,
        "high_threshold":    high_threshold,
        "medium_threshold":  medium_threshold,
        "recency_score":     recency_score,
        "consistency":       consistency,
        "composite_score":   composite_score,
        "priority":          priority,
        "trend":             trend,
        "trend_direction":   trend.lower(),
        "label":             label,
        "appeared_recently": appeared_recently,
        "last_3yr_count":    last_3yr,
        "prev_3yr_count":    prev_3yr,
    }


def compute():
    t0 = time.time()
    os.makedirs(DATA_DIR, exist_ok=True)

    conn = get_connection()
    cur  = conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor)
    cur.execute("""
        SELECT subject, chapter, year, question_text
        FROM neet_pyqs
        WHERE subject IS NOT NULL AND chapter IS NOT NULL AND year IS NOT NULL
        ORDER BY subject, chapter, year
    """)
    all_rows = cur.fetchall()
    cur.close(); conn.close()

    by_subj_chap = defaultdict(lambda: defaultdict(list))
    for r in all_rows:
        subj = (r["subject"] or "").strip().lower()
        chap = (r["chapter"] or "").strip()
        by_subj_chap[subj][chap].append(r)

    subjects_out   = {}
    overall_top    = -1
    overall_hottest = None
    subject_totals = {}

    for subj_key in ["physics", "chemistry", "biology"]:
        chap_dict  = by_subj_chap.get(subj_key, {})
        subj_total = sum(len(v) for v in chap_dict.values())
        subject_totals[subj_key] = subj_total

        subj_yw = {str(y): 0 for y in ALL_YEARS}
        for rows in chap_dict.values():
            for r in rows:
                yr = r["year"]
                if yr and YEAR_START <= int(yr) <= YEAR_END:
                    subj_yw[str(int(yr))] += 1

        num_chapters = len(chap_dict)  # subject-relative threshold input

        chapters_out = {}
        for chap_name, rows in chap_dict.items():
            total_q   = len(rows)
            year_wise = build_year_wise(rows)

            peak_yr  = max(year_wise, key=lambda y: year_wise[y])
            peak_cnt = year_wise[peak_yr]
            active   = [int(y) for y, c in year_wise.items() if c > 0]
            span     = (max(active) - min(active) + 1) if active else 1
            avg_per_year = round(total_q / span, 2)
            keywords = extract_keywords([r["question_text"] or "" for r in rows])

            clf = classify_chapter(year_wise, total_q, subj_total, num_chapters)

            # legacy 5yr fields kept for router compatibility
            recent_5yr = sum(year_wise.get(str(y), 0) for y in range(2022, 2027))
            recent_5yr_pct = round(recent_5yr / total_q * 100, 1) if total_q else 0.0

            chapters_out[chap_name] = {
                "total_questions":  total_q,
                "year_wise":        year_wise,
                "avg_per_year":     avg_per_year,
                "peak_year":        int(peak_yr),
                "peak_year_count":  peak_cnt,
                "subject":          subj_key,
                "hot_keywords":     keywords,
                "recent_5yr_count": recent_5yr,
                "recent_5yr_pct":   recent_5yr_pct,
                **clf,
            }

            if clf["composite_score"] > overall_top:
                overall_top     = clf["composite_score"]
                overall_hottest = f"{chap_name} ({subj_key.title()})"

        must_do    = [n for n, d in chapters_out.items() if "Must Do" in d["label"]]
        top_score  = sorted(chapters_out, key=lambda c: chapters_out[c]["composite_score"], reverse=True)[:5]
        top_recent = sorted(chapters_out, key=lambda c: chapters_out[c]["recent_5yr_count"], reverse=True)[:5]

        print(f"Computing trends for {subj_key.title()}... {len(chapters_out)} chapters done  |  Must Do: {len(must_do)}")

        subjects_out[subj_key] = {
            "total":            subj_total,
            "year_wise":        subj_yw,
            "top_chapters":     top_recent,
            "top_by_score":     top_score,
            "must_do_chapters": must_do,
            "chapters":         chapters_out,
        }

    result = {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "overall": {
            "total_questions":  len(all_rows),
            "years_covered":    f"{YEAR_START}-{YEAR_END}",
            "subject_totals":   subject_totals,
            "hottest_chapter":  overall_hottest,
        },
        "subjects": subjects_out,
    }

    with open(OUTPUT_FILE, "w", encoding="utf-8") as f:
        json.dump(result, f, ensure_ascii=False, indent=2)

    elapsed = round(time.time() - t0, 2)
    print(f"\nSaved to data/trends.json — Total time: {elapsed}s\n")

    # Summary table
    print(f"{'Chapter':<38} {'Subj':<10} {'Wt%':>5}  {'Score':>6}  {'Trend':<8}  Label")
    print("-" * 92)
    for subj_key in ["physics", "chemistry", "biology"]:
        chaps = subjects_out[subj_key]["chapters"]
        for name in sorted(chaps, key=lambda c: chaps[c]["composite_score"], reverse=True)[:8]:
            d = chaps[name]
            safe_label = d['label'].encode('ascii', 'ignore').decode()
            print(f"  {name:<36} {subj_key:<10} {d['weightage_pct']:>5.1f}  "
                  f"{d['composite_score']:>6.1f}  {d['trend']:<8}  {safe_label}")
        print()

    return result


if __name__ == "__main__":
    compute()
