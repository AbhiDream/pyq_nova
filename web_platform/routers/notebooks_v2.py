"""Private notebook operations for the signed-in account."""
import re
from typing import List
from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field
from database import db_cursor
from routers.questions import format_question

router = APIRouter(prefix='/api/notebooks', tags=['notebooks'])

class NotebookData(BaseModel):
    name: str = Field(min_length=1, max_length=80)
    color: str = '#21866b'

class SaveQuestion(BaseModel):
    question_id: str = Field(min_length=1, max_length=200)
    notebook_ids: List[int] = Field(max_length=100)
    note: str = Field(default='', max_length=5000)
    tags: List[str] = Field(default_factory=list, max_length=20)

class EntryData(BaseModel):
    note: str = Field(default='', max_length=5000)
    tags: List[str] = Field(default_factory=list, max_length=20)

def owner(request):
    user = request.session.get('user')
    if not user:
        raise HTTPException(status_code=401, detail='Please sign in')
    return str(user['id'])

def check_notebook(cur, notebook_id, user_id):
    cur.execute('SELECT id FROM notebooks WHERE id = %s AND user_id = %s', (notebook_id, user_id))
    if not cur.fetchone():
        raise HTTPException(status_code=404, detail='Notebook not found')

def clean_notebook(data):
    name = data.name.strip()
    if not name or not re.fullmatch(r'#[0-9a-fA-F]{6}', data.color):
        raise HTTPException(status_code=400, detail='Enter a name and a valid colour')
    return name, data.color

def clean_tags(tags):
    if any(len(t) > 50 for t in tags):
        raise HTTPException(status_code=400, detail='Tags must be 50 characters or fewer')
    return list(dict.fromkeys(t.strip() for t in tags if t.strip()))

@router.get('/')
def get_notebooks(request: Request):
    with db_cursor() as cur:
        cur.execute('''SELECT n.id, n.name, n.color, n.created_at, COUNT(q.id) AS question_count
                       FROM notebooks n LEFT JOIN notebook_questions q ON q.notebook_id=n.id
                       WHERE n.user_id=%s GROUP BY n.id ORDER BY n.created_at DESC''', (owner(request),))
        return {'notebooks': [dict(r) for r in cur.fetchall()]}

@router.post('/')
def create_notebook(request: Request, data: NotebookData):
    name, color = clean_notebook(data)
    with db_cursor() as cur:
        cur.execute('INSERT INTO notebooks (user_id, name, color) VALUES (%s,%s,%s) RETURNING *',
                    (owner(request), name, color))
        return dict(cur.fetchone())

@router.patch('/{notebook_id}')
def update_notebook(request: Request, notebook_id: int, data: NotebookData):
    name, color = clean_notebook(data)
    with db_cursor() as cur:
        cur.execute('UPDATE notebooks SET name=%s, color=%s WHERE id=%s AND user_id=%s RETURNING *',
                    (name, color, notebook_id, owner(request)))
        result = cur.fetchone()
        if not result:
            raise HTTPException(status_code=404, detail='Notebook not found')
        return dict(result)

@router.delete('/{notebook_id}')
def delete_notebook(request: Request, notebook_id: int):
    user_id = owner(request)
    with db_cursor() as cur:
        check_notebook(cur, notebook_id, user_id)
        cur.execute('DELETE FROM notebook_questions WHERE notebook_id=%s', (notebook_id,))
        cur.execute('DELETE FROM notebooks WHERE id=%s AND user_id=%s', (notebook_id, user_id))
    return {'ok': True}

@router.post('/save-question')
def save_question(request: Request, data: SaveQuestion):
    user_id = owner(request)
    ids = list(dict.fromkeys(data.notebook_ids))
    tags = clean_tags(data.tags)
    with db_cursor() as cur:
        if ids:
            cur.execute('SELECT id FROM notebooks WHERE user_id=%s AND id=ANY(%s)', (user_id, ids))
            if {r['id'] for r in cur.fetchall()} != set(ids):
                raise HTTPException(status_code=404, detail='Notebook not found')
        cur.execute('SELECT id FROM neet_pyqs WHERE id=%s', (data.question_id,))
        if not cur.fetchone():
            raise HTTPException(status_code=404, detail='Question not found')
        cur.execute('''DELETE FROM notebook_questions WHERE question_id=%s AND notebook_id IN
                       (SELECT id FROM notebooks WHERE user_id=%s)''', (data.question_id, user_id))
        for notebook_id in ids:
            cur.execute('''INSERT INTO notebook_questions (notebook_id, question_id, note, tags)
                           VALUES (%s,%s,%s,%s)''', (notebook_id, data.question_id, data.note, tags))
    return {'ok': True, 'saved_to': len(ids)}

@router.get('/question/{question_id}')
def get_question_save_state(request: Request, question_id: str):
    with db_cursor() as cur:
        cur.execute('''SELECT nq.*, n.name AS notebook_name, n.color FROM notebook_questions nq
                       JOIN notebooks n ON n.id=nq.notebook_id
                       WHERE nq.question_id=%s AND n.user_id=%s''', (question_id, owner(request)))
        rows = cur.fetchall()
    return {'saved': bool(rows), 'entries': [dict(r) for r in rows]}

@router.get('/{notebook_id}/questions')
def get_notebook_questions(request: Request, notebook_id: int):
    user_id = owner(request)
    with db_cursor() as cur:
        check_notebook(cur, notebook_id, user_id)
        cur.execute('''WITH ordered_qs AS (
                         SELECT id, row_number() OVER (PARTITION BY chapter ORDER BY year DESC, id)-1 AS global_index FROM neet_pyqs
                       ) SELECT p.id, p.question_text, p.subject, p.chapter, p.year, p.paper,
                                p.correct_answer, p.options, p.solution, p.image_path, p.solution_image_path,
                                p.data_quality, p.options_image, nq.note, nq.tags, nq.saved_at, oq.global_index
                         FROM notebook_questions nq JOIN neet_pyqs p ON p.id=nq.question_id
                         JOIN ordered_qs oq ON oq.id=p.id
                         WHERE nq.notebook_id=%s ORDER BY nq.saved_at DESC''', (notebook_id,))
        rows = cur.fetchall()
    questions = []
    for r in rows:
        q = format_question(r)
        q.update(note=r['note'], tags=r['tags'], saved_at=r['saved_at'], global_index=r['global_index'])
        questions.append(q)
    return {'questions': questions}

@router.patch('/{notebook_id}/questions/{question_id}')
def update_entry(request: Request, notebook_id: int, question_id: str, data: EntryData):
    with db_cursor() as cur:
        check_notebook(cur, notebook_id, owner(request))
        cur.execute('UPDATE notebook_questions SET note=%s,tags=%s WHERE notebook_id=%s AND question_id=%s RETURNING id',
                    (data.note, clean_tags(data.tags), notebook_id, question_id))
        if not cur.fetchone():
            raise HTTPException(status_code=404, detail='Saved question not found')
    return {'ok': True}

@router.delete('/{notebook_id}/questions/{question_id}')
def remove_entry(request: Request, notebook_id: int, question_id: str):
    with db_cursor() as cur:
        check_notebook(cur, notebook_id, owner(request))
        cur.execute('DELETE FROM notebook_questions WHERE notebook_id=%s AND question_id=%s RETURNING id',
                    (notebook_id, question_id))
        if not cur.fetchone():
            raise HTTPException(status_code=404, detail='Saved question not found')
    return {'ok': True}
