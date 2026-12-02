import json
import sqlite3

import pytest
from fastapi.testclient import TestClient
from app.main import app, QUESTIONS, TOPICS


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setenv('QUIZ_DB', str(tmp_path / 'practice.db'))
    with TestClient(app) as client:
        yield client


def start(client, **data):
    response = client.post('/practice', data=data, follow_redirects=False)
    assert response.status_code == 303
    return response.headers['location']


def stored(path):
    from app.main import get_session
    return get_session(path.rsplit('/', 1)[1])


def test_complete_learning_loop(client):
    assert client.get('/').status_code == 200
    path = start(client)
    session = stored(path)
    questions = json.loads(session['questions'])
    assert len(questions) == 10
    assert len({q['topic'] for q in questions}) == 10
    page = client.get(path).text
    assert 'Finish &amp; review' in page
    assert questions[0]['explanation'] not in page
    answers = {q['id']: str(q['answer']) for q in questions}
    answers[questions[0]['id']] = str((questions[0]['answer'] + 1) % 3)
    response = client.post(path, data=answers)
    assert response.status_code == 200
    assert '9 / 10 correct' in response.text
    assert questions[0]['explanation'] in response.text
    assert '/lessons/' + questions[0]['topic'] in response.text
    assert '1 completed sessions' in client.get('/progress').text
    # Duplicate submit must not overwrite the completed attempt.
    client.post(path, data={q['id']: str(q['answer']) for q in questions})
    assert json.loads(stored(path)['answers']) == {k: int(v) for k, v in answers.items()}
    retry = start(client, retry=session['id'])
    assert stored(retry)['questions'] == session['questions']
    mistakes = start(client, retry=session['id'], mistakes='yes')
    assert [q['id'] for q in json.loads(stored(mistakes)['questions'])] == [questions[0]['id']]
    # New client sees persisted history.
    with TestClient(app) as another:
        assert '9/10 correct' in another.get('/progress').text


def test_validation_and_topic_practice(client):
    path = start(client, topic='concurrency')
    questions = json.loads(stored(path)['questions'])
    assert len(questions) == 7
    assert all(q['topic'] == 'concurrency' for q in questions)
    assert client.post(path, data={}).status_code == 400
    assert stored(path)['answers'] is None
    assert client.post(path, data={q['id']: '-1' for q in questions}).status_code == 400
    assert client.post('/practice', data={'topic': 'unknown'}).status_code == 400
    assert client.get('/practice/missing').status_code == 404
    assert client.get('/lessons/missing').status_code == 404
    for topic in TOPICS:
        assert client.get('/lessons/' + topic).status_code == 200


def test_content_integrity():
    assert len({q['id'] for q in QUESTIONS}) == len(QUESTIONS)
    for q in QUESTIONS:
        assert q['topic'] in TOPICS
        assert q['revision'] >= 1
        assert len(q['options']) == len(set(q['options']))
        assert 0 <= q['answer'] < len(q['options'])
        assert q['explanation']


def test_handbook_search_navigation_and_chapter_practice(client):
    page = client.get('/lessons')
    assert page.status_code == 200
    for topic, lesson in TOPICS.items():
        assert '/lessons/' + topic in page.text
        detail = client.get('/lessons/' + topic)
        assert lesson['sections'][0]['title'] in detail.text
        path = start(client, topic=topic)
        questions = json.loads(stored(path)['questions'])
        expected = [q for q in QUESTIONS if q['topic'] == topic]
        assert len(questions) == 7
        assert len(expected) > 7
        assert {q['id'] for q in questions} < {q['id'] for q in expected}
        assert any(q.get('code') for q in expected)
        assert '42' in detail.text or 'Worked example' in detail.text
    search = client.get('/lessons', params={'q': 'deadlock'})
    assert '/lessons/locks' in search.text
    assert '/lessons/strings' not in search.text
    empty = client.get('/lessons', params={'q': 'no-such-java-concept-12345'})
    assert 'No chapters found' in empty.text
    part = TOPICS['types']['part']
    filtered = client.get('/lessons', params={'part': part})
    assert '/lessons/types' in filtered.text
    assert '/lessons/jdbc' not in filtered.text
    assert '&lt;script&gt;' in client.get('/lessons', params={'q': '<script>'}).text


def test_freshness_and_shuffled_answer_integrity(client):
    canonical = {q['id']: q for q in QUESTIONS}
    seen = set()
    # Prefer unseen questions until the entire bank has been covered.
    for _ in range(len(QUESTIONS) // 10):
        path = start(client)
        questions = json.loads(stored(path)['questions'])
        assert len({q['topic'] for q in questions}) == 10
        ids = {q['id'] for q in questions}
        assert len(ids) == 10
        assert not seen.intersection(ids)
        seen.update(ids)
        for q in questions:
            original = canonical[q['id']]
            assert q['options'][q['answer']] == original['options'][original['answer']]
            assert set(q['options']) == set(original['options'])
        response = client.post(path, data={q['id']: str(q['answer']) for q in questions})
        assert '10 / 10 correct' in response.text
    # Exhausting unseen questions still produces a full, nonduplicated session.
    path = start(client)
    questions = json.loads(stored(path)['questions'])
    assert len({q['id'] for q in questions}) == 10
    assert set(canonical) - seen <= {q['id'] for q in questions}


def test_invalid_content_rejected(tmp_path):
    from app.content import load_content
    from app.main import ROOT
    lessons = json.loads((ROOT / 'content/lessons.json').read_text())
    questions = json.loads((ROOT / 'content/questions.json').read_text())
    (tmp_path / 'lessons.json').write_text(json.dumps(lessons))
    questions[0]['topic'] = 'missing'
    (tmp_path / 'questions.json').write_text(json.dumps(questions))
    with pytest.raises(ValueError, match='Unknown lesson'):
        load_content(tmp_path)


def test_topic_chart_signals_and_lesson_links(client):
    from app.main import LESSONS
    from app.progress_chart import topic_chart
    signals = [('types', {'correct': 4, 'total': 5}),
               ('strings', {'correct': 3, 'total': 5}),
               ('runtime', {'correct': 0, 'total': 5}),
               ('generics', {'correct': 1, 'total': 1})]
    chart = topic_chart(LESSONS, signals)
    by_id = {item['id']: item for item in chart['items']}
    assert by_id['types']['state'] == 'strength'
    assert by_id['strings']['state'] == 'building'
    assert by_id['runtime']['state'] == 'focus'
    assert by_id['generics']['state'] == 'early'
    assert by_id['jdbc']['state'] == 'unpracticed'
    assert chart['practiced'] == 4
    assert sum(len(group['items']) for group in chart['groups']) == len(LESSONS)
    empty = client.get('/progress')
    assert empty.status_code == 200
    assert 'Complete a quiz' in empty.text
    assert empty.text.count('class="topic-sector ') == len(LESSONS)
    for topic in TOPICS:
        assert 'href="/lessons/' + topic + '"' in empty.text
    path = start(client, topic='types')
    questions = json.loads(stored(path)['questions'])
    client.post(path, data={q['id']: str(q['answer']) for q in questions})
    page = client.get('/progress')
    assert 'Strengths · 7/7 correct · 100%' in page.text
    assert '1/32' in page.text


def test_immediate_feedback_and_companion_reading(client):
    path = start(client)
    question = json.loads(stored(path)['questions'])[0]
    page = client.get(path).text
    assert 'data-reading' in page
    assert 'id="reading-panel"' in page
    for choice in range(len(question['options'])):
        result = client.post(path + '/check', data={'question': question['id'], 'answer': choice})
        assert result.status_code == 200
        assert result.json()['correct'] == (choice == question['answer'])
        assert result.json()['correct_answer'] == question['options'][question['answer']]
        assert result.json()['explanation'] == question['explanation']
    assert stored(path)['answers'] is None
    assert client.post(path + '/check', data={'question': 'missing', 'answer': 0}).status_code == 400
    assert client.post(path + '/check', data={'question': question['id'], 'answer': -1}).status_code == 400
    assert client.post(path + '/check', data={'question': question['id'], 'answer': 'bad'}).status_code == 400


@pytest.mark.parametrize('count', [10, 20, 30])
def test_configurable_random_quiz(client, count):
    path = start(client, count=str(count), mode='random', topics=['types'])
    questions = json.loads(stored(path)['questions'])
    assert len(questions) == count
    assert len({q['id'] for q in questions}) == count
    assert len({q['topic'] for q in questions}) == count
    response = client.post(path, data={q['id']: q['answer'] for q in questions})
    assert f'{count} / {count} correct' in response.text
    retake = start(client, retry=stored(path)['id'])
    assert stored(retake)['questions'] == stored(path)['questions']


@pytest.mark.parametrize('count', [10, 20, 30])
def test_selected_topics_quiz(client, count):
    selected = ['types', 'strings', 'generics', 'collections', 'streams']
    path = start(client, count=str(count), mode='selected', topics=selected)
    questions = json.loads(stored(path)['questions'])
    assert len(questions) == count
    assert {q['topic'] for q in questions} == set(selected)
    assert len({q['id'] for q in questions}) == count
    canonical = {q['id']: q for q in QUESTIONS}
    for q in questions:
        original = canonical[q['id']]
        assert q['options'][q['answer']] == original['options'][original['answer']]


def test_small_topic_pool_and_invalid_practice_options(client):
    path = start(client, count='30', mode='selected', topics=['types', 'types', 'strings'])
    questions = json.loads(stored(path)['questions'])
    expected = {q['id'] for q in QUESTIONS if q['topic'] in {'types', 'strings'}}
    assert {q['id'] for q in questions} == expected
    assert len(questions) == len(expected)
    for data in [dict(count='0'), dict(count='15'), dict(count='bad'),
                 dict(mode='selected'), dict(mode='invalid'),
                 dict(mode='selected', topics=['types', 'missing'])]:
        assert client.post('/practice', data=data).status_code == 400
    page = client.get('/').text
    assert 'name="count"' in page
    assert 'value="30"' in page
    assert page.count('name="topics"') == len(TOPICS)



def test_random_chapter_subset_and_exact_retake(client, monkeypatch):
    import app.main as main
    original_sample = main.random.sample
    pool = [q for q in QUESTIONS if q['topic'] == 'types']
    def ordered_sample(population, size):
        if population and isinstance(population[0], dict):
            return list(population)
        return original_sample(population, size)
    monkeypatch.setattr(main.random, 'sample', ordered_sample)
    first = start(client, topic='types', count='7')
    first_questions = json.loads(stored(first)['questions'])
    assert {q['id'] for q in first_questions} == {q['id'] for q in pool[:7]}
    def reversed_sample(population, size):
        if population and isinstance(population[0], dict):
            return list(reversed(population))
        return original_sample(population, size)
    monkeypatch.setattr(main.random, 'sample', reversed_sample)
    second = start(client, topic='types', count='7')
    assert {q['id'] for q in json.loads(stored(second)['questions'])} == {q['id'] for q in pool[-7:]}
    assert stored(first)['questions'] != stored(second)['questions']
    retake = start(client, retry=stored(first)['id'])
    assert stored(retake)['questions'] == stored(first)['questions']
    assert client.post('/practice', data={'topic': 'types', 'count': 30}).status_code == 400
    assert client.post('/practice', data={'topic': 'types', 'mode': 'random'}).status_code == 400
    assert client.post('/practice', data={'topic': 'types', 'topics': ['strings']}).status_code == 400
    assert client.post('/practice', data={'count': 7}).status_code == 400


def test_focus_mode_uses_knowledge_map_threshold(client):
    assert client.post('/practice', data={'mode': 'focus'}).status_code == 400
    assert 'No focus areas yet' in client.get('/').text
    # Wrong answers in one chapter and correct answers in another.
    for topic, correct in [('types', False), ('strings', True)]:
        path = start(client, topic=topic)
        questions = json.loads(stored(path)['questions'])
        client.post(path, data={q['id']: q['answer'] if correct else (q['answer'] + 1) % len(q['options'])
                                for q in questions})
    page = client.get('/').text
    assert 'value="focus"' in page
    assert 'data-focus="yes" data-title="Types' in page
    for count in (10, 20, 30):
        path = start(client, mode='focus', count=str(count), topics=['strings'])
        questions = json.loads(stored(path)['questions'])
        assert len(questions) == 10  # One focus chapter has ten authored questions.
        assert {q['topic'] for q in questions} == {'types'}
    from app.main import focus_topic_ids
    assert focus_topic_ids([('types', {'correct': 2, 'total': 5}),
                            ('strings', {'correct': 3, 'total': 5}),
                            ('jdbc', {'correct': 0, 'total': 4})]) == ['types']


def test_all_question_concepts_have_reading_and_examples(client):
    from html import unescape
    from collections import Counter
    counts = Counter(q['topic'] for q in QUESTIONS)
    assert all(count > 7 for count in counts.values())
    for topic, lesson in TOPICS.items():
        sections = {s['id']: s for s in lesson['sections']}
        page = client.get('/lessons/' + topic).text
        assert 'Practice 7 questions' in page
        for section in sections.values():
            assert section['examples']
            for example in section['examples']:
                assert example['code'] in unescape(page)
                assert example['explanation']
        for q in [q for q in QUESTIONS if q['topic'] == topic]:
            section = sections[q['lesson_section']]
            taught = section['key_points'] + [e['explanation'] for e in section['examples']]
            assert q['explanation'] in taught
    path = start(client, topic='types')
    questions = json.loads(stored(path)['questions'])
    for q in questions:
        assert f'/lessons/{q["topic"]}#{q["lesson_section"]}' in client.get(path).text
    review = client.post(path, data={q['id']: q['answer'] for q in questions}).text
    assert '/lessons/types#section-' in review
    assert '/lessons/types' in client.get('/lessons', params={'q': 'ArithmeticException'}).text


@pytest.mark.parametrize('fault, message', [('section', 'Unknown lesson section'),
                                          ('example', 'Missing section example'),
                                          ('pool', 'more than 7')])
def test_alignment_validation(tmp_path, fault, message):
    from app.content import load_content
    from app.main import ROOT
    lessons = json.loads((ROOT / 'content/lessons.json').read_text())
    questions = json.loads((ROOT / 'content/questions.json').read_text())
    if fault == 'section':
        questions[0]['lesson_section'] = 'missing'
    elif fault == 'example':
        lessons[0]['sections'][0]['examples'] = []
    else:
        topic = lessons[0]['id']
        keep = {q['id'] for q in questions if q['topic'] == topic}
        keep = set(sorted(keep)[:7])
        questions = [q for q in questions if q['topic'] != topic or q['id'] in keep]
    (tmp_path / 'lessons.json').write_text(json.dumps(lessons))
    (tmp_path / 'questions.json').write_text(json.dumps(questions))
    with pytest.raises(ValueError, match=message):
        load_content(tmp_path)
