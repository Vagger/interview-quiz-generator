import json
import os
import random
import secrets
import sqlite3
from collections import Counter, defaultdict
from copy import deepcopy
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import RedirectResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates

from app.content import load_content
from app.progress_chart import topic_chart

ROOT = Path(__file__).resolve().parent.parent
LESSONS, QUESTIONS = load_content(ROOT / "content")
TOPICS = {x['id']: x for x in LESSONS}
PARTS = list(dict.fromkeys(lesson['part'] for lesson in LESSONS))
app = FastAPI(title='Daily Java')
app.mount('/static', StaticFiles(directory=ROOT / 'app/static'), name='static')
templates = Jinja2Templates(directory=str(ROOT / 'app/templates'))


@contextmanager
def db():
    path = Path(os.environ.get('QUIZ_DB', str(ROOT / 'data/practice.sqlite3')))
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path)
    conn.row_factory = sqlite3.Row
    conn.execute('CREATE TABLE IF NOT EXISTS sessions (id TEXT PRIMARY KEY, created TEXT NOT NULL, questions TEXT NOT NULL, answers TEXT)')
    try:
        with conn:
            yield conn
    finally:
        conn.close()


def get_session(sid):
    with db() as conn:
        row = conn.execute('SELECT * FROM sessions WHERE id = ?', (sid,)).fetchone()
    if row is None:
        raise HTTPException(404, 'Practice session not found')
    return dict(row)


def render(request, name, **context):
    return templates.TemplateResponse(request=request, name=name, context={'topics': TOPICS, 'question_count': len(QUESTIONS), **context})


def summary():
    with db() as conn:
        rows = conn.execute('SELECT * FROM sessions WHERE answers IS NOT NULL ORDER BY created DESC, rowid DESC').fetchall()
    stats = defaultdict(lambda: {'correct': 0, 'total': 0})
    attempts = []
    for row in rows:
        questions, answers = json.loads(row['questions']), json.loads(row['answers'])
        correct = sum(answers[q['id']] == q['answer'] for q in questions)
        attempts.append({**dict(row), 'correct': correct, 'total': len(questions)})
        for q in questions:
            stats[q['topic']]['total'] += 1
            stats[q['topic']]['correct'] += answers[q['id']] == q['answer']
    focus = sorted(stats.items(), key=lambda x: (x[1]['correct'] / x[1]['total'], -x[1]['total']))
    return attempts, focus


def focus_topic_ids(focus):
    """Use the same evidence threshold as the knowledge map."""
    return [topic for topic, stat in focus
            if stat['total'] >= 5 and stat['correct'] / stat['total'] < .6]


@app.get('/')
def home(request: Request):
    attempts, focus = summary()
    return render(request, 'home.html', attempts=attempts, focus=focus, chart=topic_chart(LESSONS, focus),
                  topic_counts=Counter(q['topic'] for q in QUESTIONS), parts=PARTS,
                  focus_topics=focus_topic_ids(focus))


@app.post('/practice')
async def start(request: Request):
    form = await request.form()
    topic = form.get('topic', '')
    retry = form.get('retry', '')
    if retry:
        old = get_session(retry)
        questions = json.loads(old['questions'])
        if form.get('mistakes') == 'yes':
            if old['answers'] is None:
                raise HTTPException(400, 'Complete the session first')
            answers = json.loads(old['answers'])
            questions = [q for q in questions if answers[q['id']] != q['answer']]
            if not questions:
                raise HTTPException(400, 'No mistakes to retry')
    else:
        try:
            count = int(form.get('count', '7' if topic else '10'))
        except (ValueError, TypeError):
            raise HTTPException(400, 'Chapter checks use 7 questions; other quizzes use 10, 20, or 30 questions')
        if (topic and count != 7) or (not topic and count not in (10, 20, 30)):
            raise HTTPException(400, 'Chapter checks use 7 questions; other quizzes use 10, 20, or 30 questions')
        mode = form.get('mode', 'selected' if topic or form.getlist('topics') else 'random')
        if mode not in ('random', 'selected', 'focus'):
            raise HTTPException(400, 'Unknown practice mode')
        selected = set(form.getlist('topics'))
        if topic:
            if mode != 'selected' or selected - {topic}:
                raise HTTPException(400, 'Chapter practice uses only the current chapter')
            selected.add(topic)
        if selected - TOPICS.keys():
            raise HTTPException(400, 'Unknown topic')
        if mode == 'selected' and not selected:
            raise HTTPException(400, 'Choose at least one topic')
        if mode == 'focus':
            _, focus = summary()
            selected = set(focus_topic_ids(focus))
            if not selected:
                raise HTTPException(400, 'No focus areas yet. Complete practice first; focus areas have at least 5 answers and less than 60% correct.')
        pool = [q for q in QUESTIONS if mode == 'random' or q['topic'] in selected]
        # Favor unseen/less-practiced questions; randomize ties and keep topic variety.
        # Use stable IDs so old snapshots and shuffled options do not affect exposure.
        exposure = Counter()
        topic_exposure = Counter()
        with db() as conn:
            completed = conn.execute('SELECT questions FROM sessions WHERE answers IS NOT NULL').fetchall()
        for row in completed:
            for previous in json.loads(row['questions']):
                exposure[previous['id']] += 1
                topic_exposure[previous['topic']] += 1
        groups = defaultdict(list)
        for q in random.sample(pool, len(pool)):
            groups[q['topic']].append(q)
        for group in groups.values():
            group.sort(key=lambda q: exposure[q['id']])
        questions = []
        while len(questions) < min(count, len(pool)):
            available = [key for key, group in groups.items() if group]
            random.shuffle(available)
            available.sort(key=lambda key: (exposure[groups[key][0]['id']], topic_exposure[key]))
            for key in available:
                if len(questions) >= min(count, len(pool)):
                    break
                questions.append(deepcopy(groups[key].pop(0)))
        # New sessions shuffle answer positions; exact retakes keep their snapshots.
        for q in questions:
            indices = random.sample(range(len(q['options'])), len(q['options']))
            q['options'] = [q['options'][index] for index in indices]
            q['answer'] = indices.index(q['answer'])
    sid = secrets.token_urlsafe(24)
    with db() as conn:
        conn.execute('INSERT INTO sessions VALUES (?, ?, ?, NULL)', (sid, datetime.now(timezone.utc).isoformat(timespec='seconds'), json.dumps(questions)))
    return RedirectResponse('/practice/' + sid, status_code=303)


@app.get('/practice/{sid}')
def quiz(request: Request, sid: str):
    session = get_session(sid)
    if session['answers'] is not None:
        return RedirectResponse('/results/' + sid, status_code=303)
    return render(request, 'quiz.html', session=session, questions=json.loads(session['questions']))


@app.post('/practice/{sid}/check')
async def check_answer(request: Request, sid: str):
    session = get_session(sid)
    form = await request.form()
    question = next((q for q in json.loads(session['questions'])
                     if q['id'] == form.get('question')), None)
    try:
        choice = int(form.get('answer', ''))
        if question is None or not 0 <= choice < len(question['options']):
            raise ValueError()
    except (ValueError, TypeError):
        raise HTTPException(400, 'Choose a valid question and answer')
    return {'correct': choice == question['answer'],
            'answer': question['answer'],
            'correct_answer': question['options'][question['answer']],
            'explanation': question['explanation']}


@app.post('/practice/{sid}')
async def submit(request: Request, sid: str):
    session = get_session(sid)
    if session['answers'] is not None:
        return RedirectResponse('/results/' + sid, status_code=303)
    form = await request.form()
    answers = {}
    for q in json.loads(session['questions']):
        try:
            value = int(form[q['id']])
            if value < 0 or value >= len(q['options']):
                raise ValueError()
            answers[q['id']] = value
        except (KeyError, ValueError, TypeError):
            raise HTTPException(400, 'Please choose one valid answer for every question. Go back to finish your session.')
    with db() as conn:
        conn.execute('UPDATE sessions SET answers = ? WHERE id = ? AND answers IS NULL', (json.dumps(answers), sid))
    return RedirectResponse('/results/' + sid, status_code=303)


@app.get('/results/{sid}')
def results(request: Request, sid: str):
    session = get_session(sid)
    if session['answers'] is None:
        return RedirectResponse('/practice/' + sid, status_code=303)
    questions, answers = json.loads(session['questions']), json.loads(session['answers'])
    correct = sum(answers[q['id']] == q['answer'] for q in questions)
    stats = defaultdict(lambda: {'correct': 0, 'total': 0})
    for q in questions:
        stats[q['topic']]['total'] += 1
        stats[q['topic']]['correct'] += answers[q['id']] == q['answer']
    return render(request, 'results.html', session=session, questions=questions, answers=answers, correct=correct, stats=stats)


@app.get('/lessons')
def lessons(request: Request, q: str = '', part: str = ''):
    query = q.strip().casefold()
    filtered = [lesson for lesson in LESSONS
                if (not part or lesson['part'] == part)
                and (not query or query in ' '.join([
                    lesson['title'], lesson['body'], lesson['part'],
                    *[section['title'] + ' ' + ' '.join(section['paragraphs'] + section.get('key_points', []))
                      + ' ' + ' '.join(example['title'] + ' ' + example['code'] + ' ' + example['explanation'] for example in section['examples'])
                      for section in lesson['sections']]
                ]).casefold())]
    groups = [(name, [lesson for lesson in filtered if lesson['part'] == name]) for name in PARTS]
    return render(request, 'lessons.html', lessons=filtered, groups=groups,
                  parts=PARTS, query=q, selected_part=part, total_lessons=len(LESSONS))


@app.get('/lessons/{topic}')
def lesson(request: Request, topic: str):
    if topic not in TOPICS:
        raise HTTPException(404, 'Lesson not found')
    index = next(i for i, item in enumerate(LESSONS) if item['id'] == topic)
    return render(request, 'lesson.html', lesson=TOPICS[topic],
                  previous=LESSONS[index - 1] if index > 0 else None,
                  next_lesson=LESSONS[index + 1] if index + 1 < len(LESSONS) else None,
                  practice_count=sum(q['topic'] == topic for q in QUESTIONS))


@app.get('/progress')
def progress(request: Request):
    attempts, focus = summary()
    return render(request, 'progress.html', attempts=attempts, focus=focus, chart=topic_chart(LESSONS, focus))
