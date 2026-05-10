"""
みんなの日本語 ベトナム語学習アプリ
=========================================
- 第1課 ～ 第50課 構成
- 単語＋例文の両方をベトナム語訳付きで学習
- 音声アップロード → Whisper 文字起こし → GPT で単語・例文抽出
- 管理者ダッシュボードで学習者進捗を一覧
"""
from flask import Flask, render_template, request, session, redirect, url_for, jsonify, g
import sqlite3
import hashlib
import json
import os
import tempfile
from functools import wraps

app = Flask(__name__)
app.secret_key = os.environ.get('SECRET_KEY', 'minna-vn-secret-2026-change-me')
app.config['MAX_CONTENT_LENGTH'] = 50 * 1024 * 1024  # 50MB

# ─── Database configuration ──────────────────────────────────────────────────
DATABASE = 'minna.db'
DATABASE_URL = os.environ.get('DATABASE_URL', '')
if DATABASE_URL.startswith('postgres://'):
    DATABASE_URL = DATABASE_URL.replace('postgres://', 'postgresql://', 1)
USE_POSTGRES = DATABASE_URL.startswith('postgresql')

if USE_POSTGRES:
    import psycopg2
    import psycopg2.extras

UPLOAD_FOLDER = '/tmp' if os.environ.get('RENDER') else os.path.join(os.path.dirname(__file__), 'uploads')
os.makedirs(UPLOAD_FOLDER, exist_ok=True)

# 「みんなの日本語」は通常 1〜50 課構成。表示はここで生成。
LESSON_NUMBERS = list(range(1, 51))


# ─── DB wrapper (SQLite/PostgreSQL 両対応) ────────────────────────────────────
class _DBConnection:
    def __init__(self):
        if USE_POSTGRES:
            self._raw = psycopg2.connect(DATABASE_URL)
        else:
            self._raw = sqlite3.connect(DATABASE)
            self._raw.row_factory = sqlite3.Row

    def execute(self, query, params=()):
        if USE_POSTGRES:
            query = query.replace('?', '%s')
            cur = self._raw.cursor(cursor_factory=psycopg2.extras.DictCursor)
            cur.execute(query, params)
            return cur
        return self._raw.execute(query, params)

    def executescript(self, script):
        if USE_POSTGRES:
            script = script.replace('INTEGER PRIMARY KEY AUTOINCREMENT', 'SERIAL PRIMARY KEY')
            cur = self._raw.cursor()
            cur.execute(script)
        else:
            self._raw.executescript(script)

    def commit(self):
        self._raw.commit()

    def rollback(self):
        self._raw.rollback()

    def close(self):
        self._raw.close()


def get_db():
    db = getattr(g, '_database', None)
    if db is None:
        db = g._database = _DBConnection()
    return db


if USE_POSTGRES:
    IntegrityError = (sqlite3.IntegrityError, psycopg2.IntegrityError)
else:
    IntegrityError = sqlite3.IntegrityError


@app.teardown_appcontext
def close_connection(exception):
    db = getattr(g, '_database', None)
    if db is not None:
        db.close()


def init_db():
    with app.app_context():
        db = get_db()
        db.executescript('''
            CREATE TABLE IF NOT EXISTS users (
                id            INTEGER PRIMARY KEY AUTOINCREMENT,
                username      TEXT UNIQUE NOT NULL,
                password_hash TEXT NOT NULL,
                display_name  TEXT NOT NULL,
                is_admin      INTEGER DEFAULT 0,
                created_at    TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            );
            CREATE TABLE IF NOT EXISTS vocabulary (
                id          INTEGER PRIMARY KEY AUTOINCREMENT,
                lesson      INTEGER NOT NULL,
                japanese    TEXT NOT NULL,
                reading     TEXT NOT NULL,
                vietnamese  TEXT NOT NULL,
                source      TEXT DEFAULT 'manual',
                created_at  TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            );
            CREATE TABLE IF NOT EXISTS sentences (
                id          INTEGER PRIMARY KEY AUTOINCREMENT,
                lesson      INTEGER NOT NULL,
                japanese    TEXT NOT NULL,
                reading     TEXT,
                vietnamese  TEXT NOT NULL,
                source      TEXT DEFAULT 'manual',
                created_at  TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            );
            CREATE TABLE IF NOT EXISTS quiz_results (
                id          INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id     INTEGER NOT NULL,
                word_id     INTEGER NOT NULL,
                is_correct  INTEGER NOT NULL,
                lesson      INTEGER,
                answered_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                FOREIGN KEY (user_id) REFERENCES users(id),
                FOREIGN KEY (word_id) REFERENCES vocabulary(id)
            );
        ''')
        if not db.execute("SELECT id FROM users WHERE username='admin'").fetchone():
            pw = hashlib.sha256('admin123'.encode()).hexdigest()
            db.execute(
                "INSERT INTO users (username, password_hash, display_name, is_admin) VALUES (?,?,?,1)",
                ('admin', pw, '管理者')
            )
        db.commit()


# ─── Auth decorators ──────────────────────────────────────────────────────────
def login_required(f):
    @wraps(f)
    def decorated(*args, **kwargs):
        if 'user_id' not in session:
            return redirect(url_for('login'))
        return f(*args, **kwargs)
    return decorated


def admin_required(f):
    @wraps(f)
    def decorated(*args, **kwargs):
        if 'user_id' not in session or not session.get('is_admin'):
            return redirect(url_for('login'))
        return f(*args, **kwargs)
    return decorated


# ─── Routes: Auth ─────────────────────────────────────────────────────────────
@app.route('/')
def index():
    if 'user_id' not in session:
        return redirect(url_for('login'))
    return redirect(url_for('admin') if session.get('is_admin') else url_for('dashboard'))


@app.route('/login', methods=['GET', 'POST'])
def login():
    error = None
    if request.method == 'POST':
        username = request.form.get('username', '').strip()
        pw_hash  = hashlib.sha256(request.form.get('password', '').encode()).hexdigest()
        user = get_db().execute(
            'SELECT * FROM users WHERE username=? AND password_hash=?', (username, pw_hash)
        ).fetchone()
        if user:
            session.update(user_id=user['id'], username=user['username'],
                           display_name=user['display_name'], is_admin=bool(user['is_admin']))
            return redirect(url_for('admin') if user['is_admin'] else url_for('dashboard'))
        error = 'ユーザー名またはパスワードが間違っています。'
    return render_template('login.html', error=error)


@app.route('/register', methods=['GET', 'POST'])
def register():
    error = None
    if request.method == 'POST':
        username     = request.form.get('username', '').strip()
        password     = request.form.get('password', '')
        display_name = request.form.get('display_name', '').strip()
        if not username or not password or not display_name:
            error = 'すべての項目を入力してください。'
        elif len(password) < 4:
            error = 'パスワードは4文字以上で入力してください。'
        else:
            pw_hash = hashlib.sha256(password.encode()).hexdigest()
            try:
                db = get_db()
                db.execute(
                    'INSERT INTO users (username, password_hash, display_name) VALUES (?,?,?)',
                    (username, pw_hash, display_name)
                )
                db.commit()
                return redirect(url_for('login'))
            except IntegrityError:
                error = 'そのユーザー名はすでに使用されています。'
    return render_template('register.html', error=error)


@app.route('/logout')
def logout():
    session.clear()
    return redirect(url_for('login'))


# ─── Helpers ──────────────────────────────────────────────────────────────────
def _lesson_summary(db, uid=None):
    """各課の単語数・例文数・（学習者なら）正答率を集計"""
    rows = db.execute('SELECT lesson, COUNT(*) AS c FROM vocabulary GROUP BY lesson').fetchall()
    vocab_count = {r['lesson']: r['c'] for r in rows}
    rows = db.execute('SELECT lesson, COUNT(*) AS c FROM sentences GROUP BY lesson').fetchall()
    sent_count = {r['lesson']: r['c'] for r in rows}
    accuracy = {}
    if uid is not None:
        rows = db.execute('''
            SELECT v.lesson AS lesson,
                   SUM(qr.is_correct) AS c, COUNT(*) AS t
            FROM quiz_results qr JOIN vocabulary v ON qr.word_id = v.id
            WHERE qr.user_id=? GROUP BY v.lesson
        ''', (uid,)).fetchall()
        for r in rows:
            t = r['t'] or 0
            c = r['c'] or 0
            accuracy[r['lesson']] = round(c / t * 100, 1) if t else 0
    summary = []
    for n in LESSON_NUMBERS:
        summary.append({
            'number': n,
            'vocab_count': vocab_count.get(n, 0),
            'sentence_count': sent_count.get(n, 0),
            'accuracy': accuracy.get(n, None),
        })
    return summary


# ─── Routes: Student ──────────────────────────────────────────────────────────
@app.route('/dashboard')
@login_required
def dashboard():
    db  = get_db()
    uid = session['user_id']

    total   = db.execute('SELECT COUNT(*) FROM quiz_results WHERE user_id=?', (uid,)).fetchone()[0]
    correct = db.execute('SELECT COUNT(*) FROM quiz_results WHERE user_id=? AND is_correct=1', (uid,)).fetchone()[0]
    total_words = db.execute('SELECT COUNT(*) FROM vocabulary').fetchone()[0]
    total_sentences = db.execute('SELECT COUNT(*) FROM sentences').fetchone()[0]
    accuracy = round(correct / total * 100, 1) if total else 0
    lessons = _lesson_summary(db, uid)

    return render_template('dashboard.html',
        total=total, correct=correct, accuracy=accuracy,
        total_words=total_words, total_sentences=total_sentences,
        lessons=lessons
    )


@app.route('/learn/<int:lesson>')
@login_required
def learn(lesson):
    db = get_db()
    words = [dict(r) for r in db.execute(
        'SELECT * FROM vocabulary WHERE lesson=? ORDER BY id', (lesson,)
    ).fetchall()]
    sentences = [dict(r) for r in db.execute(
        'SELECT * FROM sentences WHERE lesson=? ORDER BY id', (lesson,)
    ).fetchall()]
    return render_template('learn.html',
        lesson=lesson,
        words_json=json.dumps(words, ensure_ascii=False),
        sentences_json=json.dumps(sentences, ensure_ascii=False),
        lesson_numbers=LESSON_NUMBERS,
    )


@app.route('/quiz/<int:lesson>')
@login_required
def quiz(lesson):
    db = get_db()
    rows = db.execute(
        'SELECT * FROM vocabulary WHERE lesson=? ORDER BY RANDOM()', (lesson,)
    ).fetchall()
    all_rows = db.execute('SELECT * FROM vocabulary').fetchall()
    words = [dict(r) for r in rows]
    all_words = [dict(r) for r in all_rows]
    return render_template('quiz.html',
        lesson=lesson,
        words_json=json.dumps(words, ensure_ascii=False),
        all_words_json=json.dumps(all_words, ensure_ascii=False),
        lesson_numbers=LESSON_NUMBERS,
    )


@app.route('/api/save_results', methods=['POST'])
@login_required
def save_results():
    data = request.get_json()
    if not data or 'results' not in data:
        return jsonify(error='Invalid data'), 400
    db  = get_db()
    uid = session['user_id']
    lesson = data.get('lesson')
    for r in data['results']:
        db.execute(
            'INSERT INTO quiz_results (user_id, word_id, is_correct, lesson) VALUES (?,?,?,?)',
            (uid, r['word_id'], 1 if r['is_correct'] else 0, lesson)
        )
    db.commit()
    return jsonify(success=True)


# ─── Routes: Admin ────────────────────────────────────────────────────────────
@app.route('/admin')
@admin_required
def admin():
    db = get_db()
    students = db.execute(
        'SELECT id, username, display_name, created_at FROM users WHERE is_admin=0 ORDER BY created_at DESC'
    ).fetchall()
    student_stats = []
    for s in students:
        total   = db.execute('SELECT COUNT(*) FROM quiz_results WHERE user_id=?', (s['id'],)).fetchone()[0]
        correct = db.execute('SELECT COUNT(*) FROM quiz_results WHERE user_id=? AND is_correct=1', (s['id'],)).fetchone()[0]
        last    = db.execute('SELECT MAX(answered_at) FROM quiz_results WHERE user_id=?', (s['id'],)).fetchone()[0]
        student_stats.append({
            'id': s['id'], 'username': s['username'], 'display_name': s['display_name'],
            'total': total, 'correct': correct,
            'accuracy': round(correct / total * 100, 1) if total else 0,
            'last_activity': last
        })
    total_vocab = db.execute('SELECT COUNT(*) FROM vocabulary').fetchone()[0]
    total_sent  = db.execute('SELECT COUNT(*) FROM sentences').fetchone()[0]
    lessons = _lesson_summary(db)

    return render_template('admin.html',
        student_stats=student_stats, lessons=lessons,
        total_students=len(students),
        total_vocab=total_vocab, total_sentences=total_sent
    )


@app.route('/admin/student/<int:student_id>')
@admin_required
def admin_student(student_id):
    db = get_db()
    student = db.execute('SELECT id, username, display_name FROM users WHERE id=?', (student_id,)).fetchone()
    if not student:
        return redirect(url_for('admin'))

    rows = db.execute('''
        SELECT v.id, v.lesson, v.japanese, v.reading, v.vietnamese,
               SUM(qr.is_correct) AS c, SUM(1-qr.is_correct) AS wr, COUNT(*) AS t
        FROM vocabulary v
        JOIN quiz_results qr ON qr.word_id = v.id
        WHERE qr.user_id=?
        GROUP BY v.id, v.lesson, v.japanese, v.reading, v.vietnamese
        ORDER BY CAST(SUM(qr.is_correct) AS REAL)/COUNT(*) ASC
    ''', (student_id,)).fetchall()

    word_progress = [{'word': dict(r), 'correct': r['c'], 'wrong': r['wr'], 'total': r['t'],
                      'accuracy': round(r['c'] / r['t'] * 100, 1)} for r in rows]
    total_att = sum(x['total'] for x in word_progress)
    total_cor = sum(x['correct'] for x in word_progress)
    overall_ac = round(total_cor / total_att * 100, 1) if total_att else 0

    return render_template('admin_student.html',
        student=student, word_progress=word_progress,
        total_attempts=total_att, total_correct=total_cor, overall_accuracy=overall_ac
    )


@app.route('/admin/lesson/<int:lesson>')
@admin_required
def admin_lesson(lesson):
    """課ごとの単語・例文を表示・編集"""
    db = get_db()
    words = [dict(r) for r in db.execute(
        'SELECT * FROM vocabulary WHERE lesson=? ORDER BY id', (lesson,)
    ).fetchall()]
    sentences = [dict(r) for r in db.execute(
        'SELECT * FROM sentences WHERE lesson=? ORDER BY id', (lesson,)
    ).fetchall()]
    return render_template('admin_lesson.html',
        lesson=lesson, words=words, sentences=sentences,
        lesson_numbers=LESSON_NUMBERS,
    )


@app.route('/admin/lesson/<int:lesson>/vocab/add', methods=['POST'])
@admin_required
def admin_vocab_add(lesson):
    japanese   = request.form.get('japanese', '').strip()
    reading    = request.form.get('reading', '').strip()
    vietnamese = request.form.get('vietnamese', '').strip()
    if japanese and reading and vietnamese:
        db = get_db()
        db.execute(
            'INSERT INTO vocabulary (lesson, japanese, reading, vietnamese) VALUES (?,?,?,?)',
            (lesson, japanese, reading, vietnamese)
        )
        db.commit()
    return redirect(url_for('admin_lesson', lesson=lesson))


@app.route('/admin/lesson/<int:lesson>/sentence/add', methods=['POST'])
@admin_required
def admin_sentence_add(lesson):
    japanese   = request.form.get('japanese', '').strip()
    reading    = request.form.get('reading', '').strip()
    vietnamese = request.form.get('vietnamese', '').strip()
    if japanese and vietnamese:
        db = get_db()
        db.execute(
            'INSERT INTO sentences (lesson, japanese, reading, vietnamese) VALUES (?,?,?,?)',
            (lesson, japanese, reading, vietnamese)
        )
        db.commit()
    return redirect(url_for('admin_lesson', lesson=lesson))


@app.route('/admin/vocab/delete/<int:word_id>', methods=['POST'])
@admin_required
def admin_vocab_delete(word_id):
    db = get_db()
    row = db.execute('SELECT lesson FROM vocabulary WHERE id=?', (word_id,)).fetchone()
    lesson = row['lesson'] if row else None
    db.execute('DELETE FROM quiz_results WHERE word_id=?', (word_id,))
    db.execute('DELETE FROM vocabulary WHERE id=?', (word_id,))
    db.commit()
    return redirect(url_for('admin_lesson', lesson=lesson) if lesson else url_for('admin'))


@app.route('/admin/sentence/delete/<int:sent_id>', methods=['POST'])
@admin_required
def admin_sentence_delete(sent_id):
    db = get_db()
    row = db.execute('SELECT lesson FROM sentences WHERE id=?', (sent_id,)).fetchone()
    lesson = row['lesson'] if row else None
    db.execute('DELETE FROM sentences WHERE id=?', (sent_id,))
    db.commit()
    return redirect(url_for('admin_lesson', lesson=lesson) if lesson else url_for('admin'))


# ─── Routes: Audio Upload & Transcription ─────────────────────────────────────
@app.route('/admin/upload')
@admin_required
def admin_upload():
    api_key_set = bool(os.environ.get('OPENAI_API_KEY'))
    return render_template('admin_upload.html',
        api_key_set=api_key_set, lesson_numbers=LESSON_NUMBERS)


@app.route('/admin/transcribe', methods=['POST'])
@admin_required
def admin_transcribe():
    """
    管理者がアップロードした音声ファイルを Whisper で文字起こし、
    GPT に渡して 単語+例文 をベトナム語訳付き JSON で抽出する。
    """
    api_key = os.environ.get('OPENAI_API_KEY')
    if not api_key:
        return jsonify(error='OpenAI APIキーが設定されていません。環境変数 OPENAI_API_KEY を設定してください。'), 400

    if 'audio' not in request.files:
        return jsonify(error='音声ファイルが見つかりません。'), 400

    try:
        lesson = int(request.form.get('lesson', '0'))
    except ValueError:
        lesson = 0
    if lesson < 1 or lesson > 50:
        return jsonify(error='課の番号（1〜50）を指定してください。'), 400

    audio_file = request.files['audio']
    if not audio_file.filename:
        return jsonify(error='ファイルが選択されていません。'), 400

    allowed_ext = {'.mp3', '.mp4', '.wav', '.m4a', '.webm', '.ogg', '.flac'}
    ext = os.path.splitext(audio_file.filename)[1].lower()
    if ext not in allowed_ext:
        return jsonify(error=f'対応形式: {", ".join(allowed_ext)}'), 400

    tmp_path = None
    try:
        from openai import OpenAI
        client = OpenAI(api_key=api_key)

        fd, tmp_path = tempfile.mkstemp(suffix=ext, dir=UPLOAD_FOLDER)
        os.close(fd)
        audio_file.save(tmp_path)

        # Whisper
        with open(tmp_path, 'rb') as f:
            transcript = client.audio.transcriptions.create(
                model='whisper-1', file=f, language='ja'
            )
        transcribed_text = transcript.text

        # GPT: 単語と例文の両方を抽出
        prompt = f"""以下は「みんなの日本語」第{lesson}課の音声を文字起こししたテキストです。
このテキストから (1) 学習に重要な単語 と (2) 文型練習に役立つ例文 を抽出してください。
すべてベトナム語訳をつけ、以下の JSON 形式のみで返答してください（解説不要）。

テキスト:
{transcribed_text}

返答形式:
{{
  "vocabulary": [
    {{"japanese": "単語", "reading": "よみかた", "vietnamese": "nghĩa tiếng Việt"}}
  ],
  "sentences": [
    {{"japanese": "例文", "reading": "ふりがな", "vietnamese": "câu dịch tiếng Việt"}}
  ]
}}"""

        response = client.chat.completions.create(
            model='gpt-4o-mini',
            messages=[{'role': 'user', 'content': prompt}],
            temperature=0.3,
        )
        raw = response.choices[0].message.content.strip()
        if '```' in raw:
            raw = raw.split('```')[1]
            if raw.startswith('json'):
                raw = raw[4:]
        extracted = json.loads(raw)

        return jsonify(
            success=True,
            lesson=lesson,
            transcription=transcribed_text,
            vocabulary=extracted.get('vocabulary', []),
            sentences=extracted.get('sentences', []),
        )

    except json.JSONDecodeError:
        return jsonify(error='GPTの返答をJSONとして解析できませんでした。再試行してください。'), 500
    except Exception as e:
        return jsonify(error=f'エラーが発生しました: {str(e)}'), 500
    finally:
        if tmp_path and os.path.exists(tmp_path):
            try: os.remove(tmp_path)
            except OSError: pass


@app.route('/admin/import', methods=['POST'])
@admin_required
def admin_import():
    """音声から抽出された単語/例文を、レビュー後にDBへインポート"""
    data = request.get_json()
    if not data or 'lesson' not in data:
        return jsonify(error='Invalid data'), 400
    lesson = int(data['lesson'])
    vocab_list = data.get('vocabulary', [])
    sentence_list = data.get('sentences', [])
    db = get_db()
    v_ins, s_ins = 0, 0
    for w in vocab_list:
        japanese   = str(w.get('japanese', '')).strip()
        reading    = str(w.get('reading', '')).strip()
        vietnamese = str(w.get('vietnamese', '')).strip()
        if japanese and reading and vietnamese:
            db.execute(
                'INSERT INTO vocabulary (lesson, japanese, reading, vietnamese, source) VALUES (?,?,?,?,?)',
                (lesson, japanese, reading, vietnamese, 'audio')
            ); v_ins += 1
    for s in sentence_list:
        japanese   = str(s.get('japanese', '')).strip()
        reading    = str(s.get('reading', '')).strip()
        vietnamese = str(s.get('vietnamese', '')).strip()
        if japanese and vietnamese:
            db.execute(
                'INSERT INTO sentences (lesson, japanese, reading, vietnamese, source) VALUES (?,?,?,?,?)',
                (lesson, japanese, reading, vietnamese, 'audio')
            ); s_ins += 1
    db.commit()
    return jsonify(success=True, vocab_imported=v_ins, sentences_imported=s_ins)


# モジュールロード時にDB初期化（gunicorn 対応）
init_db()


if __name__ == '__main__':
    port = int(os.environ.get('PORT', 5001))  # JLPT N3 と被らないよう 5001
    debug = os.environ.get('FLASK_DEBUG', '1') == '1'
    app.run(host='0.0.0.0', port=port, debug=debug)
