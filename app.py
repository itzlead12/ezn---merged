import sqlite3
import os
import hashlib
from functools import wraps
from flask import Flask, render_template, request, redirect, url_for, session, flash
from authlib.integrations.flask_client import OAuth
from dotenv import load_dotenv

load_dotenv()

app = Flask(__name__)
app.secret_key = os.environ.get('SECRET_KEY', 'ezn-secret-key-2026')

DATABASE = 'instance/ezn.db'
os.makedirs('instance', exist_ok=True)

google_client_id = os.environ.get('GOOGLE_CLIENT_ID')
google_client_secret = os.environ.get('GOOGLE_CLIENT_SECRET')

oauth = OAuth(app)
oauth.register(
    name='google',
    client_id=google_client_id,
    client_secret=google_client_secret,
    server_metadata_url='https://accounts.google.com/.well-known/openid-configuration',
    client_kwargs={'scope': 'openid email profile'}
)

def get_db():
    conn = sqlite3.connect(DATABASE)
    conn.row_factory = sqlite3.Row
    return conn

def init_db():
    conn = get_db()
    conn.execute('''
        CREATE TABLE IF NOT EXISTS users (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            full_name TEXT NOT NULL,
            email TEXT UNIQUE NOT NULL,
            username TEXT UNIQUE,
            password_hash TEXT DEFAULT '',
            google_id TEXT,
            profile_pic TEXT,
            phone_number TEXT,
            bio TEXT,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
    ''')
    conn.commit()
    conn.close()

def hash_password(password):
    return hashlib.sha256(password.encode()).hexdigest()

def login_required(f):
    @wraps(f)
    def decorated_function(*args, **kwargs):
        if 'user_id' not in session:
            flash('Please login first.', 'warning')
            return redirect(url_for('login'))
        conn = get_db()
        user = conn.execute('SELECT id FROM users WHERE id = ?', (session['user_id'],)).fetchone()
        conn.close()
        if not user:
            session.clear()
            flash('Session expired. Please login again.', 'warning')
            return redirect(url_for('login'))
        return f(*args, **kwargs)
    return decorated_function

def get_current_user():
    if 'user_id' in session:
        conn = get_db()
        user = conn.execute('SELECT * FROM users WHERE id = ?', (session['user_id'],)).fetchone()
        conn.close()
        return user
    return None

@app.context_processor
def inject_user():
    return {'current_user': get_current_user()}

@app.route('/')
def index():
    return render_template('public/index.html')

@app.route('/register', methods=['GET', 'POST'])
def register():
    if request.method == 'POST':
        full_name = request.form.get('full_name', '').strip()
        email = request.form.get('email', '').strip().lower()
        username = request.form.get('username', '').strip()
        phone_number = request.form.get('phone_number', '').strip()
        password = request.form.get('password', '')
        confirm_password = request.form.get('confirm_password', '')
        
        if not all([full_name, email, username, password, confirm_password]):
            flash('All fields are required.', 'error')
            return redirect(url_for('register'))
        
        if len(password) < 6:
            flash('Password must be at least 6 characters.', 'error')
            return redirect(url_for('register'))
        
        if password != confirm_password:
            flash('Passwords do not match.', 'error')
            return redirect(url_for('register'))
        
        conn = get_db()
        
        existing = conn.execute('SELECT id FROM users WHERE email = ?', (email,)).fetchone()
        if existing:
            conn.close()
            flash('Email already registered.', 'error')
            return redirect(url_for('login'))
        
        existing = conn.execute('SELECT id FROM users WHERE username = ?', (username,)).fetchone()
        if existing:
            conn.close()
            flash('Username already taken.', 'error')
            return redirect(url_for('register'))
        
        password_hash = hash_password(password)
        conn.execute(
            'INSERT INTO users (full_name, email, username, phone_number, password_hash) VALUES (?, ?, ?, ?, ?)',
            (full_name, email, username, phone_number, password_hash)
        )
        conn.commit()
        
        user = conn.execute('SELECT * FROM users WHERE email = ?', (email,)).fetchone()
        conn.close()
        
        session['user_id'] = user['id']
        session['user_name'] = user['full_name']
        session['user_email'] = user['email']
        
        flash('Registration successful! Welcome to EZN.', 'success')
        return redirect(url_for('dashboard'))
    
    return render_template('public/register.html')

@app.route('/login', methods=['GET', 'POST'])
def login():
    if request.method == 'POST':
        email = request.form.get('email', '').strip().lower()
        password = request.form.get('password', '')
        
        conn = get_db()
        user = conn.execute('SELECT * FROM users WHERE email = ?', (email,)).fetchone()
        conn.close()
        
        if user and user['password_hash'] == hash_password(password):
            session['user_id'] = user['id']
            session['user_name'] = user['full_name']
            session['user_email'] = user['email']
            if user['profile_pic']:
                session['user_avatar'] = user['profile_pic']
            flash(f'Welcome back, {user["full_name"].split()[0]}!', 'success')
            return redirect(url_for('dashboard'))
        
        flash('Invalid email or password.', 'error')
    
    return render_template('public/login.html')

@app.route('/logout')
def logout():
    session.clear()
    flash('Logged out successfully.', 'info')
    return redirect(url_for('login'))

@app.route('/auth/google')
def google_auth():
    redirect_uri = url_for('google_auth_callback', _external=True)
    return oauth.google.authorize_redirect(redirect_uri)

@app.route('/auth/google/callback')
def google_auth_callback():
    try:
        token = oauth.google.authorize_access_token()
        userinfo = token.get('userinfo')
        
        if not userinfo:
            flash('Could not retrieve user info from Google.', 'error')
            return redirect(url_for('login'))
        
        google_id = userinfo.get('sub')
        email = userinfo.get('email', '').strip().lower()
        full_name = userinfo.get('name', '').strip()
        picture = userinfo.get('picture', '')
        
        if not email or not google_id:
            flash('Could not retrieve user info from Google.', 'error')
            return redirect(url_for('login'))
        
        conn = get_db()
        user = conn.execute('SELECT * FROM users WHERE google_id = ?', (google_id,)).fetchone()
        
        if user:
            if picture and user['profile_pic'] != picture:
                conn.execute('UPDATE users SET profile_pic = ? WHERE id = ?', (picture, user['id']))
                conn.commit()
            
            session['user_id'] = user['id']
            session['user_name'] = user['full_name']
            session['user_email'] = user['email']
            session['user_avatar'] = picture or user['profile_pic']
            conn.close()
            flash(f'Welcome back, {user["full_name"].split()[0]}!', 'success')
            return redirect(url_for('dashboard'))
        
        user_by_email = conn.execute('SELECT * FROM users WHERE email = ?', (email,)).fetchone()
        if user_by_email:
            conn.execute('UPDATE users SET google_id = ?, profile_pic = ? WHERE id = ?',
                        (google_id, picture or user_by_email['profile_pic'], user_by_email['id']))
            conn.commit()
            session['user_id'] = user_by_email['id']
            session['user_name'] = user_by_email['full_name']
            session['user_email'] = user_by_email['email']
            session['user_avatar'] = picture or user_by_email['profile_pic']
            conn.close()
            flash('Google account linked! Welcome back!', 'success')
            return redirect(url_for('dashboard'))
        
        conn.execute(
            'INSERT INTO users (full_name, email, password_hash, google_id, profile_pic) VALUES (?, ?, ?, ?, ?)',
            (full_name, email, '', google_id, picture)
        )
        conn.commit()
        
        new_user = conn.execute('SELECT * FROM users WHERE google_id = ?', (google_id,)).fetchone()
        conn.close()
        
        session['user_id'] = new_user['id']
        session['user_name'] = full_name
        session['user_email'] = email
        session['user_avatar'] = picture
        
        flash('Registered with Google! Welcome to EZN.', 'success')
        return redirect(url_for('dashboard'))
        
    except Exception as e:
        print(f"Google Auth Error: {e}")
        flash('Google authentication failed.', 'error')
        return redirect(url_for('login'))

@app.route('/dashboard')
@login_required
def dashboard():
    user = get_current_user()
    return render_template('user/dashboard.html', user=user)

@app.route('/profile')
@login_required
def profile():
    user = get_current_user()
    return render_template('user/profile.html', user=user)

@app.route('/profile/edit', methods=['GET', 'POST'])
@login_required
def edit_profile():
    user = get_current_user()
    
    if request.method == 'POST':
        full_name = request.form.get('full_name', '').strip()
        phone_number = request.form.get('phone_number', '').strip()
        username = request.form.get('username', '').strip()
        bio = request.form.get('bio', '').strip()
        
        if not full_name:
            flash('Name is required.', 'error')
            return redirect(url_for('edit_profile'))
        
        conn = get_db()
        
        if username:
            existing = conn.execute('SELECT id FROM users WHERE username = ? AND id != ?', (username, user['id'])).fetchone()
            if existing:
                conn.close()
                flash('Username already taken.', 'error')
                return redirect(url_for('edit_profile'))
        
        conn.execute(
            'UPDATE users SET full_name=?, phone_number=?, username=?, bio=?, updated_at=CURRENT_TIMESTAMP WHERE id=?',
            (full_name, phone_number, username, bio, user['id'])
        )
        conn.commit()
        conn.close()
        
        session['user_name'] = full_name
        flash('Profile updated successfully!', 'success')
        return redirect(url_for('profile'))
    
    return render_template('user/edit_profile.html', user=user)

with app.app_context():
    init_db()

if __name__ == '__main__':
    app.run(debug=True, host='0.0.0.0', port=5000)