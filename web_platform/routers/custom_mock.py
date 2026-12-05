"""Create a practice mock from the user's selected PYQ chapters."""
from fastapi import APIRouter, Body, HTTPException, Request
from database import db_cursor
from routers.questions import format_question

router = APIRouter(prefix="/api/mock-tests", tags=["mock tests"])

@router.post('/custom')
def custom_mock(request: Request, data: dict = Body(...)):
    user = request.session.get('user')
    if not user:
        raise HTTPException(status_code=401, detail='Please sign in')
    chapters = data.get('chapters')
    count, duration = data.get('count'), data.get('duration')
    if not isinstance(chapters, list) or not 1 <= len(chapters) <= 150 or not all(
        isinstance(c, dict) and c.get('subject') in ('physics', 'chemistry', 'biology')
        and isinstance(c.get('chapter'), str) and 0 < len(c['chapter']) <= 200 for c in chapters
    ):
        raise HTTPException(status_code=400, detail='Select at least one valid chapter')
    if type(count) is not int or not 1 <= count <= 180 or type(duration) is not int or not 5 <= duration <= 240:
        raise HTTPException(status_code=400, detail='Choose 1–180 questions and 5–240 minutes')
    choices = list(dict.fromkeys((c['subject'], c['chapter']) for c in chapters))
    conditions = ' OR '.join('(LOWER(q.subject) = %s AND q.chapter = %s)' for _ in choices)
    params = [value for pair in choices for value in pair]
    try:
        with db_cursor() as cur:
            cur.execute(f"""
                SELECT q.id, q.subject, q.chapter, q.year, q.paper, q.question_text,
                       q.options, q.correct_answer, q.solution, q.image_path,
                       q.solution_image_path, q.data_quality, q.options_image,
                       CASE WHEN p.question_id IS NULL OR p.status NOT IN ('correct', 'wrong') THEN 0 ELSE 1 END AS seen
                FROM neet_pyqs q
                LEFT JOIN user_progress p ON p.question_id = q.id AND p.user_id = %s
                WHERE ({conditions})
                ORDER BY seen, random()
            """, (user['id'], *params))
            rows = cur.fetchall()
    except Exception:
        raise HTTPException(status_code=500, detail='Could not load questions')
    picked = []
    for row in rows:
        q = format_question(row)
        opts = q.get('options') or {}
        if not all(isinstance(opts.get(k), str) and opts[k].strip() and opts[k] not in ('N/A', 'Missing', 'Parse Error') for k in 'ABCD'):
            continue
        answer = str(q.get('correct_answer') or '').strip().upper()
        if answer not in 'ABCD' or len(answer) != 1:
            continue
        picked.append({'id': q['id'], 'chapter': q['chapter'], 'year': q['year'],
                       'question_text': q['question_text'], 'match_list_parsed': q['match_list_parsed'],
                       'image_path': q['image_url'], 'options': [opts[k] for k in 'ABCD'],
                       'correct_answer': answer, 'subject': q['subject'].title()})
        if len(picked) == count:
            break
    if len(picked) < count:
        raise HTTPException(status_code=400, detail=f'Only {len(picked)} answerable questions are available in these chapters. Reduce the question count or pick more chapters.')
    sections = {}
    for q in picked:
        subject = q.pop('subject')
        sections.setdefault(subject, []).append(q)
    return {'title': 'Your custom mock', 'duration_minutes': duration,
            'total_questions': len(picked), 'sections': sections}
