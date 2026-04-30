import os
import sys
import csv
import json
import sqlite3
import io
import socket
import threading
import webbrowser
from flask import Flask, render_template, request, jsonify, redirect, url_for

# ── Standalone exe support (PyInstaller) ─────────────────────────────────────
IS_FROZEN = getattr(sys, 'frozen', False)

if IS_FROZEN:
    BASE_DIR = os.path.dirname(sys.executable)
    _bundle = sys._MEIPASS
    app = Flask(__name__,
                template_folder=os.path.join(_bundle, 'templates'),
                static_folder=os.path.join(_bundle, 'static'))
else:
    BASE_DIR = os.path.dirname(os.path.abspath(__file__))
    app = Flask(__name__)

DATA_DIR = os.path.join(BASE_DIR, 'data')
DB_PATH = os.path.join(DATA_DIR, 'test.db')
QUESTIONS_PATH = os.path.join(DATA_DIR, 'questions.json')

os.makedirs(DATA_DIR, exist_ok=True)


def get_db():
    conn = sqlite3.connect(DB_PATH)
    return conn


def get_readonly_db():
    conn = sqlite3.connect(f'file:{DB_PATH}?mode=ro', uri=True)
    return conn


def execute_query(sql, readonly=True):
    if readonly and not os.path.exists(DB_PATH):
        return {'columns': [], 'rows': [], 'error': 'No database loaded. Set up the test first.'}
    try:
        conn = get_readonly_db() if readonly else get_db()
    except Exception as e:
        return {'columns': [], 'rows': [], 'error': str(e)}
    try:
        cursor = conn.execute(sql)
        if cursor.description:
            columns = [desc[0] for desc in cursor.description]
            rows = [list(row) for row in cursor.fetchall()]
            return {'columns': columns, 'rows': rows, 'error': None}
        conn.commit()
        return {'columns': [], 'rows': [], 'error': None}
    except Exception as e:
        return {'columns': [], 'rows': [], 'error': str(e)}
    finally:
        conn.close()


def compare_results(student_sql, expected_sql):
    student = execute_query(student_sql)
    expected = execute_query(expected_sql)

    if student['error']:
        return {
            'correct': False,
            'student': student,
            'expected': expected,
            'feedback': f"Query error: {student['error']}"
        }

    if expected['error']:
        return {
            'correct': False,
            'student': student,
            'expected': expected,
            'feedback': f"System error in expected answer: {expected['error']}"
        }

    if len(student['columns']) != len(expected['columns']):
        return {
            'correct': False,
            'student': student,
            'expected': expected,
            'feedback': f"Expected {len(expected['columns'])} column(s), but your query returned {len(student['columns'])}."
        }

    def normalize(rows):
        # Sort values within each row (column-order independent),
        # then sort all rows (row-order independent)
        return sorted(
            tuple(sorted(str(v) if v is not None else '' for v in row))
            for row in rows
        )

    if normalize(student['rows']) == normalize(expected['rows']):
        return {
            'correct': True,
            'student': student,
            'expected': expected,
            'feedback': 'Correct! Your query produces the expected results.'
        }

    return {
        'correct': False,
        'student': student,
        'expected': expected,
        'feedback': f"Results don't match. Expected {len(expected['rows'])} row(s), got {len(student['rows'])}."
    }


def parse_questions(content):
    questions = []
    for block in content.split('---'):
        block = block.strip()
        if not block:
            continue
        q_pos = block.find('Q:')
        a_pos = block.find('A:')
        if q_pos == -1 or a_pos == -1:
            continue
        question = block[q_pos + 2:a_pos].strip()
        answer = block[a_pos + 2:].strip()
        if question and answer:
            questions.append({'question': question, 'answer': answer})
    return questions


# ── Routes ──────────────────────────────────────────────────────────────────

@app.route('/')
def index():
    return render_template('index.html')


@app.route('/setup')
def setup():
    return render_template('setup.html')


@app.route('/api/reset', methods=['POST'])
def reset_db():
    for path in [DB_PATH, QUESTIONS_PATH]:
        if os.path.exists(path):
            os.remove(path)
    conn = get_db()
    conn.close()
    return jsonify({'success': True})


@app.route('/api/upload-csv', methods=['POST'])
def upload_csv():
    file = request.files.get('file')
    table_name = request.form.get('table_name', '').strip()

    if not file or not table_name:
        return jsonify({'error': 'File and table name are required.'}), 400

    if not all(c.isalnum() or c == '_' for c in table_name):
        return jsonify({'error': 'Table name: letters, numbers, and underscores only.'}), 400

    if table_name[0].isdigit():
        return jsonify({'error': 'Table name cannot start with a number.'}), 400

    try:
        content = file.read().decode('utf-8-sig')
        reader = csv.reader(io.StringIO(content))
        headers = next(reader)
        rows = [r for r in reader if any(cell.strip() for cell in r)]

        columns = []
        for h in headers:
            clean = h.strip().replace(' ', '_').replace('-', '_')
            clean = ''.join(c for c in clean if c.isalnum() or c == '_')
            columns.append(clean or f'col_{len(columns)}')

        col_types = []
        for i in range(len(columns)):
            is_int, is_float = True, True
            for row in rows:
                val = row[i].strip() if i < len(row) else ''
                if not val:
                    continue
                try:
                    int(val)
                except ValueError:
                    is_int = False
                try:
                    float(val)
                except ValueError:
                    is_float = False
            col_types.append('INTEGER' if is_int else ('REAL' if is_float else 'TEXT'))

        conn = get_db()
        col_defs = ', '.join(f'[{c}] {t}' for c, t in zip(columns, col_types))
        conn.execute(f'DROP TABLE IF EXISTS [{table_name}]')
        conn.execute(f'CREATE TABLE [{table_name}] ({col_defs})')

        placeholders = ', '.join(['?'] * len(columns))
        for row in rows:
            padded = row + [''] * (len(columns) - len(row))
            values = []
            for i, val in enumerate(padded[:len(columns)]):
                v = val.strip()
                if not v:
                    values.append(None)
                elif col_types[i] == 'INTEGER':
                    values.append(int(v))
                elif col_types[i] == 'REAL':
                    values.append(float(v))
                else:
                    values.append(v)
            conn.execute(f'INSERT INTO [{table_name}] VALUES ({placeholders})', values)

        conn.commit()
        conn.close()

        return jsonify({
            'success': True,
            'table_name': table_name,
            'columns': [{'name': c, 'type': t} for c, t in zip(columns, col_types)],
            'row_count': len(rows)
        })

    except Exception as e:
        return jsonify({'error': str(e)}), 400


@app.route('/api/upload-questions', methods=['POST'])
def upload_questions():
    file = request.files.get('file')
    if not file:
        return jsonify({'error': 'File is required.'}), 400

    try:
        content = file.read().decode('utf-8-sig')
        questions = parse_questions(content)

        if not questions:
            return jsonify({
                'error': 'No valid questions found. Expected format:\nQ: question text\nA: SELECT ...\n---'
            }), 400

        with open(QUESTIONS_PATH, 'w') as f:
            json.dump(questions, f, indent=2)

        return jsonify({'success': True, 'count': len(questions)})
    except Exception as e:
        return jsonify({'error': str(e)}), 400


@app.route('/api/tables')
def list_tables():
    if not os.path.exists(DB_PATH):
        return jsonify({'tables': []})
    conn = get_db()
    try:
        cursor = conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table' ORDER BY name"
        )
        tables = []
        for (name,) in cursor:
            info = conn.execute(f'PRAGMA table_info([{name}])').fetchall()
            count = conn.execute(f'SELECT COUNT(*) FROM [{name}]').fetchone()[0]
            tables.append({
                'name': name,
                'columns': [{'name': r[1], 'type': r[2]} for r in info],
                'row_count': count
            })
        return jsonify({'tables': tables})
    finally:
        conn.close()


@app.route('/api/questions')
def get_questions():
    if not os.path.exists(QUESTIONS_PATH):
        return jsonify({'questions': [], 'total': 0})
    with open(QUESTIONS_PATH) as f:
        questions = json.load(f)
    return jsonify({
        'questions': [
            {'question': q['question'], 'index': i}
            for i, q in enumerate(questions)
        ],
        'total': len(questions)
    })


@app.route('/test')
def test_page():
    if not os.path.exists(QUESTIONS_PATH):
        return redirect(url_for('setup'))
    return render_template('test.html')


@app.route('/api/run-query', methods=['POST'])
def run_practice_query():
    sql = request.json.get('sql', '').strip()
    if not sql:
        return jsonify({'error': 'Query is required.'}), 400
    result = execute_query(sql, readonly=True)
    return jsonify(result)


@app.route('/api/submit', methods=['POST'])
def submit_answer():
    data = request.json
    sql = data.get('sql', '').strip()
    idx = data.get('question_index')

    if not sql or idx is None:
        return jsonify({'error': 'Query and question index are required.'}), 400

    if not os.path.exists(QUESTIONS_PATH):
        return jsonify({'error': 'No questions loaded.'}), 400

    with open(QUESTIONS_PATH) as f:
        questions = json.load(f)

    if idx < 0 or idx >= len(questions):
        return jsonify({'error': 'Invalid question index.'}), 400

    return jsonify(compare_results(sql, questions[idx]['answer']))


def _find_free_port(preferred=5000):
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            s.bind(('127.0.0.1', preferred))
        return preferred
    except OSError:
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            s.bind(('127.0.0.1', 0))
            return s.getsockname()[1]


if __name__ == '__main__':
    os.makedirs(DATA_DIR, exist_ok=True)
    port = _find_free_port(5000)
    url = f'http://127.0.0.1:{port}'

    def _open_browser():
        import time
        time.sleep(1.5)
        webbrowser.open(url)

    threading.Thread(target=_open_browser, daemon=True).start()
    print(f'\n  SQL Skills Tester running at: {url}\n')
    app.run(host='127.0.0.1', port=port, debug=False)
