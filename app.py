from auth import generate_otp, send_otp_email, check_password
from flask import (
    Flask,
    request,
    send_file,
    abort,
    session,
    redirect,
    url_for,
    jsonify,
)
import io
import os
import tempfile
import requests
import markdown as md
from datetime import datetime
import time
from functools import wraps



from flask_mysqldb import MySQL
import MySQLdb.cursors
import hashlib



from pdf2docx import Converter  # PDF -> DOCX [web:147]
from pypdf import PdfReader, PdfWriter  # merge/split/encrypt [web:185][web:186][web:187]

app = Flask(__name__)
app.secret_key = "super-secret-key-change-this"


API_KEY = "c85cNDY3MTk6NDM5MzY6azlyYmJhSmFTSU5wcUtWeQ="


# ---------- MySQL CONFIG ----------


app.config["MYSQL_HOST"] = "127.0.0.1"
app.config["MYSQL_USER"] = "root"
app.config["MYSQL_PASSWORD"] = "Swati@2511"
app.config["MYSQL_DB"] = "mdpdf_db"


mysql = MySQL(app)



# ---------- HELPERS ----------



def hash_password(password: str) -> str:
    return hashlib.sha256(password.encode("utf-8")).hexdigest()



def login_required(fn):
    @wraps(fn)
    def wrapper(*args, **kwargs):
        if not session.get("loggedin"):
            return redirect(url_for("login"))
        return fn(*args, **kwargs)


    return wrapper



def generate_pdf_from_html(html_body: str, css: str) -> bytes:
    url = "https://rest.apitemplate.io/v2/create-pdf-from-html"
    payload = {
        "body": html_body,
        "css": f"<style>{css}</style>",
        "settings": {"paper_size": "A4", "orientation": "1"},
    }
    headers = {"Content-Type": "application/json", "X-API-KEY": API_KEY}
    r = requests.post(url, json=payload, headers=headers)
    if r.status_code != 200:
        abort(500, description="Failed to create PDF")
    data = r.json()
    download_url = data.get("download_url")
    if not download_url:
        abort(500, description="Invalid PDF API response")
    pdf_response = requests.get(download_url)
    if pdf_response.status_code != 200:
        abort(500, description="Failed to download PDF")
    return pdf_response.content



def convert_pdf_to_docx_bytes(pdf_bytes: bytes) -> bytes:
    """
    PDF -> DOCX using pdf2docx. [web:147][web:154]
    """
    with tempfile.TemporaryDirectory() as tmpdir:
        pdf_path = os.path.join(tmpdir, "input.pdf")
        docx_path = os.path.join(tmpdir, "output.docx")


        with open(pdf_path, "wb") as f:
            f.write(pdf_bytes)


        cv = Converter(pdf_path)
        cv.convert(docx_path, start=0, end=None)
        cv.close()


        with open(docx_path, "rb") as f:
            docx_bytes = f.read()


    return docx_bytes



def convert_docx_to_pdf_bytes(docx_bytes: bytes) -> bytes:
    """
    DOCX -> PDF using external API (ConvertAPI / Cloudmersive / Zamzar, etc.). [web:173][web:178][web:182]
    Tu yaha apna provider ka URL + API key daal:
      - ConvertAPI: https://www.convertapi.com/docx-to-pdf/python [web:173]
      - Cloudmersive: https://cloudmersive.com/convert/docx-to-pdf-api [web:178]
      - Zamzar: https://developers.zamzar.com/api/docx-to-pdf [web:182]
    Neeche Zamzar-jaisa example:
    """
    files = {
        "source_file": (
            "document.docx",
            docx_bytes,
            "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        )
    }
    data = {"target_format": "pdf"}
    api_key = "YOUR_ZAMZAR_API_KEY"  # <-- apna key rakh


    resp = requests.post(
        "https://api.zamzar.com/v1/jobs",
        files=files,
        data=data,
        auth=(api_key, ""),
        timeout=60,
    )
    if resp.status_code not in (200, 201):
        abort(500, description="DOCX to PDF conversion failed")


    job = resp.json()
    target_files = job.get("target_files") or []
    if not target_files:
        abort(500, description="DOCX to PDF: invalid API response")
    file_id = target_files[0].get("id")
    if not file_id:
        abort(500, description="DOCX to PDF: invalid API response")


    file_resp = requests.get(
        f"https://api.zamzar.com/v1/files/{file_id}/content",
        auth=(api_key, ""),
        timeout=60,
    )
    if file_resp.status_code != 200:
        abort(500, description="DOCX to PDF download failed")
    return file_resp.content



def merge_pdfs_streams(file_storages) -> bytes:
    """
    Multiple uploaded PDFs -> single merged PDF using PdfWriter.
    """
    writer = PdfWriter()
    for fs in file_storages:
        if fs and fs.filename and fs.filename.lower().endswith(".pdf"):
            reader = PdfReader(fs)
            for page in reader.pages:
                writer.add_page(page)
    out = io.BytesIO()
    writer.write(out)
    out.seek(0)
    return out.read()




def split_pdf_pages(pdf_bytes: bytes, start: int, end: int) -> bytes:
    """
    Single PDF -> new PDF with pages [start,end] (0-based, inclusive end). [web:185][web:187]
    """
    reader = PdfReader(io.BytesIO(pdf_bytes))
    writer = PdfWriter()
    n = len(reader.pages)
    start = max(0, start)
    end = min(end, n - 1)
    for i in range(start, end + 1):
        writer.add_page(reader.pages[i])
    out = io.BytesIO()
    writer.write(out)
    out.seek(0)
    return out.read()



def compress_pdf_basic(pdf_bytes: bytes) -> bytes:
    """
    Simple recompress: write pages into new PdfWriter (images not deeply recompressed
    but size thoda kam ho sakta). [web:183][web:185]
    """
    reader = PdfReader(io.BytesIO(pdf_bytes))
    writer = PdfWriter()
    for page in reader.pages:
        writer.add_page(page)
    out = io.BytesIO()
    writer.write(out)
    out.seek(0)
    return out.read()



def protect_pdf(pdf_bytes: bytes, password: str) -> bytes:
    """
    Encrypt PDF with user password using pypdf. [web:185][web:186]
    """
    reader = PdfReader(io.BytesIO(pdf_bytes))
    writer = PdfWriter()
    for page in reader.pages:
        writer.add_page(page)
    writer.encrypt(password)
    out = io.BytesIO()
    writer.write(out)
    out.seek(0)
    return out.read()



def unlock_pdf(pdf_bytes: bytes, password: str) -> bytes:
    """
    Try to decrypt PDF using password and write unencrypted copy. [web:185][web:186]
    """
    reader = PdfReader(io.BytesIO(pdf_bytes))
    if reader.is_encrypted:
        if not reader.decrypt(password):
            abort(400, description="Wrong password or unsupported encryption")
    writer = PdfWriter()
    for page in reader.pages:
        writer.add_page(page)
    out = io.BytesIO()
    writer.write(out)
    out.seek(0)
    return out.read()



def reorder_pdf_pages(pdf_bytes: bytes, new_order: list[int]) -> bytes:
    """
    Reorder pages by index list new_order. [web:185][web:191]
    """
    reader = PdfReader(io.BytesIO(pdf_bytes))
    writer = PdfWriter()
    n = len(reader.pages)
    for idx in new_order:
        if 0 <= idx < n:
            writer.add_page(reader.pages[idx])
    out = io.BytesIO()
    writer.write(out)
    out.seek(0)
    return out.read()





# --------- STEP 1: EMAIL VERIFICATION ---------
@app.route("/register/step1", methods=["GET", "POST"])
def register_step1():
    msg = ""
    if request.method == "POST":
        email = request.form.get("email", "").strip()
        
        if not email:
            msg = "Email required"
        else:
            cursor = mysql.connection.cursor(MySQLdb.cursors.DictCursor)
            cursor.execute("SELECT id FROM users WHERE email = %s", (email,))
            account = cursor.fetchone()
            cursor.close()
            
            if account:
                msg = "Email already registered"
            else:
                otp = generate_otp()
                if send_otp_email(email, otp):
                    session["register_email"] = email
                    session["register_otp"] = otp
                    session["otp_time"] = time.time()
                    return redirect(url_for("register_step2"))
                else:
                    msg = "Failed to send OTP. Try again."
    
    return f"""
<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8">
  <title>Register • Docverse Studio</title>
  <link href="https://cdn.jsdelivr.net/npm/bootstrap@5.3.3/dist/css/bootstrap.min.css" rel="stylesheet">
  <link rel="icon" href="/static/img/saturn-favicon.png" type="image/png">


  <style>
    body {{
      margin: 0;
      font-family: system-ui, -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif;
      background: #020617;
      color: #e5e7eb;
    }}
    .center {{
      min-height: 100vh;
      display: flex;
      align-items: center;
      justify-content: center;
    }}
    .card {{
      background: #020617;
      border: 1px solid #1f2937;
      border-radius: 16px;
      padding: 24px 28px;
      width: 340px;
      box-shadow: 0 18px 45px rgba(15,23,42,.9);
    }}
    h2 {{
      color: #60a5fa;
      font-size: 20px;
      margin: 0 0 6px;
    }}
    .step-info {{
      font-size: 13px;
      color: #9ca3af;
      margin: 0 0 16px;
    }}
    label {{
      display: block;
      font-size: 12px;
      font-weight: 600;
      margin: 12px 0 6px;
      color: #d1d5db;
    }}
    input {{
      width: 100%;
      padding: 8px 10px;
      border-radius: 8px;
      border: 1px solid #374151;
      background: #020617;
      color: #e5e7eb;
      font-size: 14px;
    }}
    input:focus {{
      outline: none;
      border-color: #2563eb;
      box-shadow: 0 0 0 2px rgba(37,99,235,0.1);
    }}
    button {{
      width: 100%;
      padding: 9px 10px;
      margin-top: 12px;
      border-radius: 8px;
      border: none;
      background: #2563eb;
      color: white;
      font-weight: 600;
      cursor: pointer;
    }}
    button:hover {{
      background: #1d4ed8;
    }}
    a {{
      color: #60a5fa;
      text-decoration: none;
      font-size: 13px;
    }}
    .msg {{
      color: #f97373;
      font-size: 12px;
      margin: 0 0 12px;
    }}
  </style>
</head>
<body>


  <div class="center">
    <div class="card">
      <h2>Create Account</h2>
      <p class="step-info">Step 1 of 3 • Email Verification</p>
      <div class="msg">{msg}</div>
      
      <form method="post">
        <label>Email Address</label>
        <input type="email" name="email" placeholder="your@email.com" required autofocus>
        <button type="submit">Send OTP</button>
      </form>
      
      <p style="margin-top:12px;font-size:13px;text-align:center;">
        Already have an account? <a href="{url_for('login')}">Login</a>
      </p>
    </div>
  </div>
</body>
</html>
"""


# --------- STEP 2: OTP VERIFICATION ---------
@app.route("/register/step2", methods=["GET", "POST"])
def register_step2():
    if "register_email" not in session:
        return redirect(url_for("register_step1"))
    
    msg = ""
    if request.method == "POST":
        otp_entered = request.form.get("otp", "").strip()
        
        if time.time() - session.get("otp_time", 0) > 600:
            msg = "OTP expired. Request new one."
            session.clear()
            return redirect(url_for("register_step1"))
        
        if otp_entered == session.get("register_otp"):
            return redirect(url_for("register_step3"))
        else:
            msg = "Invalid OTP"
    
    email_masked = session["register_email"][:3] + "****" + session["register_email"].split("@")[0][-1:] + "@" + session["register_email"].split("@")[1]
    
    return f"""
<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8">
  <title>Verify OTP • Docverse Studio</title>
  <link href="https://cdn.jsdelivr.net/npm/bootstrap@5.3.3/dist/css/bootstrap.min.css" rel="stylesheet">
  <link rel="icon" href="/static/img/saturn-favicon.png" type="image/png">
  

  <style>
    body {{
      margin: 0;
      font-family: system-ui, -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif;
      background: #020617;
      color: #e5e7eb;
    }}
    .center {{
      min-height: 100vh;
      display: flex;
      align-items: center;
      justify-content: center;
    }}
    .card {{
      background: #020617;
      border: 1px solid #1f2937;
      border-radius: 16px;
      padding: 24px 28px;
      width: 340px;
      box-shadow: 0 18px 45px rgba(15,23,42,.9);
    }}
    h2 {{
      color: #60a5fa;
      font-size: 20px;
      margin: 0 0 6px;
    }}
    .step-info {{
      font-size: 13px;
      color: #9ca3af;
      margin: 0 0 12px;
    }}
    .email-display {{
      background: #111827;
      padding: 10px;
      border-radius: 8px;
      font-size: 13px;
      margin: 12px 0;
      border-left: 3px solid #2563eb;
    }}
    label {{
      display: block;
      font-size: 12px;
      font-weight: 600;
      margin: 12px 0 6px;
      color: #d1d5db;
    }}
    input {{
      width: 100%;
      padding: 12px 10px;
      border-radius: 8px;
      border: 1px solid #374151;
      background: #020617;
      color: #e5e7eb;
      font-size: 16px;
      letter-spacing: 4px;
      text-align: center;
    }}
    input:focus {{
      outline: none;
      border-color: #2563eb;
      box-shadow: 0 0 0 2px rgba(37,99,235,0.1);
    }}
    button {{
      width: 100%;
      padding: 9px 10px;
      margin-top: 12px;
      border-radius: 8px;
      border: none;
      background: #2563eb;
      color: white;
      font-weight: 600;
      cursor: pointer;
    }}
    button:hover {{
      background: #1d4ed8;
    }}
    a {{
      color: #60a5fa;
      text-decoration: none;
      font-size: 13px;
    }}
    .msg {{
      color: #f97373;
      font-size: 12px;
      margin: 0 0 12px;
    }}
  </style>
</head>
<body>


  <div class="center">
    <div class="card">
      <h2>Verify Email</h2>
      <p class="step-info">Step 2 of 3 • OTP Verification</p>
      <div class="email-display">Sent to {email_masked}</div>
      <div class="msg">{msg}</div>
      
      <form method="post">
        <label>Enter OTP (6 digits)</label>
        <input type="text" name="otp" placeholder="000000" maxlength="6" inputmode="numeric" required autofocus>
        <button type="submit">Verify OTP</button>
      </form>
      
      <p style="margin-top:12px;font-size:13px;text-align:center;">
        Didn't receive OTP? <a href="{url_for('register_step1')}">Request new email</a>
      </p>
    </div>
  </div>
</body>
</html>
"""


# --------- STEP 3: SET PASSWORD ---------
@app.route("/register/step3", methods=["GET", "POST"])
def register_step3():
    if "register_email" not in session:
        return redirect(url_for("register_step1"))
    
    msg = ""
    if request.method == "POST":
        password = request.form.get("password", "").strip()
        confirm_password = request.form.get("confirm_password", "").strip()
        
        if not password or not confirm_password:
            msg = "All fields required"
        elif len(password) < 8:
            msg = "Password must be at least 8 characters"
        elif password != confirm_password:
            msg = "Passwords do not match"
        else:
            email = session["register_email"]
            cursor = mysql.connection.cursor(MySQLdb.cursors.DictCursor)
            
            try:
                # Insert new user
                cursor.execute(
                    "INSERT INTO users (email, password_hash, is_verified) VALUES (%s, %s, 1)",
                    (email, hash_password(password))
                )
                mysql.connection.commit()
                
                # ✅ Fetch user ID (नया addition)
                cursor.execute("SELECT id FROM users WHERE email = %s", (email,))
                user = cursor.fetchone()
                cursor.close()
                
                # ✅ Auto-login session set (नया addition)
                session["loggedin"] = True
                session["user_id"] = user["id"]
                session["email"] = email
                
                # Clear register session
                session.pop("register_email", None)
                session.pop("register_otp", None)
                session.pop("otp_time", None)
                
                return redirect(url_for("register_success"))
            except Exception as e:
                msg = "Registration failed. Try again."
                print(f"Error: {e}")
                cursor.close()
    
    return f"""
<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8">
  <title>Set Password • Docverse Studio</title>
  <link href="https://cdn.jsdelivr.net/npm/bootstrap@5.3.3/dist/css/bootstrap.min.css" rel="stylesheet">
  <link rel="icon" href="/static/img/saturn-favicon.png" type="image/png">


  <style>
    body {{
      margin: 0;
      font-family: system-ui, -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif;
      background: #020617;
      color: #e5e7eb;
    }}
    .center {{
      min-height: 100vh;
      display: flex;
      align-items: center;
      justify-content: center;
    }}
    .card {{
      background: #020617;
      border: 1px solid #1f2937;
      border-radius: 16px;
      padding: 24px 28px;
      width: 340px;
      box-shadow: 0 18px 45px rgba(15,23,42,.9);
    }}
    h2 {{
      color: #60a5fa;
      font-size: 20px;
      margin: 0 0 6px;
    }}
    .step-info {{
      font-size: 13px;
      color: #9ca3af;
      margin: 0 0 16px;
    }}
    label {{
      display: block;
      font-size: 12px;
      font-weight: 600;
      margin: 12px 0 6px;
      color: #d1d5db;
    }}
    input {{
      width: 100%;
      padding: 8px 10px;
      border-radius: 8px;
      border: 1px solid #374151;
      background: #020617;
      color: #e5e7eb;
      font-size: 14px;
      margin-bottom: 2px;
    }}
    input:focus {{
      outline: none;
      border-color: #2563eb;
      box-shadow: 0 0 0 2px rgba(37,99,235,0.1);
    }}
    .password-hint {{
      font-size: 11px;
      color: #9ca3af;
      margin: 0 0 12px;
    }}
    button {{
      width: 100%;
      padding: 9px 10px;
      margin-top: 12px;
      border-radius: 8px;
      border: none;
      background: #2563eb;
      color: white;
      font-weight: 600;
      cursor: pointer;
    }}
    button:hover {{
      background: #1d4ed8;
    }}
    a {{
      color: #60a5fa;
      text-decoration: none;
      font-size: 13px;
    }}
    .msg {{
      color: #f97373;
      font-size: 12px;
      margin: 0 0 12px;
    }}
  </style>
</head>
<body>


  <div class="center">
    <div class="card">
      <h2>Set Password</h2>
      <p class="step-info">Step 3 of 3 • Create Strong Password</p>
      <div class="msg">{msg}</div>
      
      <form method="post">
        <label>Password</label>
        <input type="password" name="password" placeholder="••••••••" required autofocus>
        <p class="password-hint">🔒 Min 8 characters, mix letters, numbers, symbols</p>
        
        <label>Confirm Password</label>
        <input type="password" name="confirm_password" placeholder="••••••••" required>
        
        <button type="submit">Create Account</button>
      </form>
      
      <p style="margin-top:12px;font-size:13px;text-align:center;">
        Already have an account? <a href="{url_for('welcome')}">Login</a>
      </p>
    </div>
  </div>
</body>
</html>
"""


# --------- REGISTRATION SUCCESS ---------
@app.route("/register/success")
def register_success():
    return f"""
<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8">
  <title>Account Created • Docverse Studio</title>
  <link href="https://cdn.jsdelivr.net/npm/bootstrap@5.3.3/dist/css/bootstrap.min.css" rel="stylesheet">
  <link rel="icon" href="/static/img/saturn-favicon.png" type="image/png">
 

  <style>
    body {{
      margin: 0;
      font-family: system-ui, -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif;
      background: #020617;
      color: #e5e7eb;
    }}
    .center {{
      min-height: 100vh;
      display: flex;
      align-items: center;
      justify-content: center;
    }}
    .card {{
      background: #020617;
      border: 1px solid #1f2937;
      border-radius: 16px;
      padding: 32px 28px;
      width: 340px;
      box-shadow: 0 18px 45px rgba(15,23,42,.9);
      text-align: center;
    }}
    .success-icon {{
      width: 60px;
      height: 60px;
      background: #10b981;
      border-radius: 50%;
      display: flex;
      align-items: center;
      justify-content: center;
      margin: 0 auto 16px;
      font-size: 32px;
    }}
    h2 {{
      color: #10b981;
      font-size: 20px;
      margin: 0 0 6px;
    }}
    .info {{
      font-size: 13px;
      color: #9ca3af;
      margin: 0 0 20px;
    }}
    a {{
      display: inline-block;
      background: #2563eb;
      color: white;
      padding: 9px 20px;
      border-radius: 8px;
      text-decoration: none;
      font-weight: 600;
      font-size: 13px;
    }}
    a:hover {{
      background: #1d4ed8;
    }}
  </style>
</head>
<body>

  <div class="center">
    <div class="card">
      <div class="success-icon">✓</div>
      <h2>Account Created!</h2>
      <p class="info">Your account is ready. Login to start using Docverse Studio.</p>
      <a href="{url_for('welcome')}">Go to Login</a>
    </div>
  </div>
</body>
</html>
"""


# --------- UPDATED LOGIN ROUTE ---------
@app.route("/login", methods=["GET", "POST"])
def login():
    msg = ""
    if request.method == "POST":
        email = request.form.get("email", "").strip()
        password = request.form.get("password", "").strip()
        
        if not email or not password:
            msg = "Email and password required"
        else:
            cursor = mysql.connection.cursor(MySQLdb.cursors.DictCursor)
            cursor.execute("SELECT * FROM users WHERE email = %s AND is_verified = 1", (email,))
            account = cursor.fetchone()
            cursor.close()
            
            if account and check_password(password, account["password_hash"]):
                session["loggedin"] = True
                session["user_id"] = account["id"]
                session["email"] = account["email"]
                return redirect(url_for("welcome"))
            else:
                msg = "Invalid email or password"
    
    return f"""
<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8">
  <title>Login • Docverse Studio</title>
  <link href="https://cdn.jsdelivr.net/npm/bootstrap@5.3.3/dist/css/bootstrap.min.css" rel="stylesheet">
  <link rel="icon" href="/static/img/saturn-favicon.png" type="image/png">
  
  <style>
    body {{
      margin: 0;
      font-family: system-ui, -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif;
      background: #020617;
      color: #e5e7eb;
    }}
    .center {{
      min-height: 100vh;
      display: flex;
      align-items: center;
      justify-content: center;
    }}
    .card {{
      background: #020617;
      border: 1px solid #1f2937;
      border-radius: 16px;
      padding: 24px 28px;
      width: 340px;
      box-shadow: 0 18px 45px rgba(15,23,42,.9);
    }}
    h2 {{
      color: #60a5fa;
      font-size: 20px;
      margin: 0 0 6px;
    }}
    label {{
      display: block;
      font-size: 12px;
      font-weight: 600;
      margin: 12px 0 6px;
      color: #d1d5db;
    }}
    input {{
      width: 100%;
      padding: 8px 10px;
      border-radius: 8px;
      border: 1px solid #374151;
      background: #020617;
      color: #e5e7eb;
      font-size: 14px;
    }}
    input:focus {{
      outline: none;
      border-color: #2563eb;
      box-shadow: 0 0 0 2px rgba(37,99,235,0.1);
    }}
    button {{
      width: 100%;
      padding: 9px 10px;
      margin-top: 12px;
      border-radius: 8px;
      border: none;
      background: #2563eb;
      color: white;
      font-weight: 600;
      cursor: pointer;
    }}
    button:hover {{
      background: #1d4ed8;
    }}
    a {{
      color: #60a5fa;
      text-decoration: none;
      font-size: 13px;
    }}
    .msg {{
      color: #f97373;
      font-size: 12px;
      margin: 0 0 12px;
    }}
    .links {{
      margin-top: 12px;
      font-size: 13px;
      display: flex;
      flex-direction: column;
      gap: 6px;
    }}
    .links a {{
      text-align: center;
    }}
  </style>
</head>
<body>


  <div class="center">
    <div class="card">
      <h2>Login</h2>
      <p style="margin:0 0 12px;font-size:13px;color:#9ca3af;">Docverse Studio</p>
      <div class="msg">{msg}</div>
      
      <form method="post">
        <label>Email</label>
        <input type="email" name="email" required autofocus>
        <label>Password</label>
        <input type="password" name="password" required>
        <button type="submit">Login</button>
      </form>
      
      <div class="links">
        <a href="{url_for('register_step1')}">Don't have an account? Register</a>
        <a href="{url_for('forgot_password')}">Forgot password? Reset here</a>
      </div>
    </div>
  </div>
</body>
</html>
"""


@app.route("/logout")
def logout():
    session.clear()
    return redirect(url_for("login"))



# --------- FORGOT PASSWORD ---------
@app.route("/forgot-password", methods=["GET", "POST"])
def forgot_password():
    msg = ""
    if request.method == "POST":
        email = request.form.get("email", "").strip()
        
        if not email:
            msg = "Email required"
        else:
            cursor = mysql.connection.cursor(MySQLdb.cursors.DictCursor)
            cursor.execute("SELECT id FROM users WHERE email = %s", (email,))
            account = cursor.fetchone()
            cursor.close()
            
            if not account:
                msg = "Email not registered"
            else:
                otp = generate_otp()
                if send_otp_email(email, otp):
                    session["forgot_email"] = email
                    session["forgot_otp"] = otp
                    session["otp_time"] = time.time()
                    return redirect(url_for("forgot_password_verify"))
                else:
                    msg = "Failed to send OTP. Try again."
    
    return f"""
<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8">
  <title>Forgot Password • Docverse Studio</title>
  <link href="https://cdn.jsdelivr.net/npm/bootstrap@5.3.3/dist/css/bootstrap.min.css" rel="stylesheet">
  <link rel="icon" href="/static/img/saturn-favicon.png" type="image/png">
  

  <style>
    body {{
      margin: 0;
      font-family: system-ui, -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif;
      background: #020617;
      color: #e5e7eb;
    }}
    .center {{
      min-height: 100vh;
      display: flex;
      align-items: center;
      justify-content: center;
    }}
    .card {{
      background: #020617;
      border: 1px solid #1f2937;
      border-radius: 16px;
      padding: 24px 28px;
      width: 340px;
      box-shadow: 0 18px 45px rgba(15,23,42,.9);
    }}
    h2 {{
      color: #60a5fa;
      font-size: 20px;
      margin: 0 0 6px;
    }}
    label {{
      display: block;
      font-size: 12px;
      font-weight: 600;
      margin: 12px 0 6px;
      color: #d1d5db;
    }}
    input {{
      width: 100%;
      padding: 8px 10px;
      border-radius: 8px;
      border: 1px solid #374151;
      background: #020617;
      color: #e5e7eb;
      font-size: 14px;
    }}
    input:focus {{
      outline: none;
      border-color: #2563eb;
      box-shadow: 0 0 0 2px rgba(37,99,235,0.1);
    }}
    button {{
      width: 100%;
      padding: 9px 10px;
      margin-top: 12px;
      border-radius: 8px;
      border: none;
      background: #2563eb;
      color: white;
      font-weight: 600;
      cursor: pointer;
    }}
    button:hover {{
      background: #1d4ed8;
    }}
    a {{
      color: #60a5fa;
      text-decoration: none;
      font-size: 13px;
    }}
    .msg {{
      color: #f97373;
      font-size: 12px;
      margin: 0 0 12px;
    }}
  </style>
</head>
<body>


  <div class="center">
    <div class="card">
      <h2>Forgot Password?</h2>
      <p style="margin:0 0 12px;font-size:13px;color:#9ca3af;">Enter your email to reset password</p>
      <div class="msg">{msg}</div>
      
      <form method="post">
        <label>Email Address</label>
        <input type="email" name="email" placeholder="your@email.com" required autofocus>
        <button type="submit">Send OTP</button>
      </form>
      
      <p style="margin-top:12px;font-size:13px;text-align:center;">
        Remember password? <a href="{url_for('login')}">Login</a>
      </p>
    </div>
  </div>
</body>
</html>
"""


@app.route("/forgot-password/verify", methods=["GET", "POST"])
def forgot_password_verify():
    if "forgot_email" not in session:
        return redirect(url_for("forgot_password"))
    
    msg = ""
    if request.method == "POST":
        otp_entered = request.form.get("otp", "").strip()
        
        if time.time() - session.get("otp_time", 0) > 600:
            msg = "OTP expired. Request new one."
            session.clear()
            return redirect(url_for("forgot_password"))
        
        if otp_entered == session.get("forgot_otp"):
            return redirect(url_for("forgot_password_reset"))
        else:
            msg = "Invalid OTP"
    
    email_masked = session["forgot_email"][:3] + "****" + session["forgot_email"].split("@")[0][-1:] + "@" + session["forgot_email"].split("@")[1]
    
    return f"""
<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8">
  <title>Verify OTP • Docverse Studio</title>
  <link href="https://cdn.jsdelivr.net/npm/bootstrap@5.3.3/dist/css/bootstrap.min.css" rel="stylesheet">
  <link rel="icon" href="/static/img/saturn-favicon.png" type="image/png">

  <style>
    body {{
      margin: 0;
      font-family: system-ui, -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif;
      background: #020617;
      color: #e5e7eb;
    }}
    .center {{
      min-height: 100vh;
      display: flex;
      align-items: center;
      justify-content: center;
    }}
    .card {{
      background: #020617;
      border: 1px solid #1f2937;
      border-radius: 16px;
      padding: 24px 28px;
      width: 340px;
      box-shadow: 0 18px 45px rgba(15,23,42,.9);
    }}
    h2 {{
      color: #60a5fa;
      font-size: 20px;
      margin: 0 0 6px;
    }}
    .email-display {{
      background: #111827;
      padding: 10px;
      border-radius: 8px;
      font-size: 13px;
      margin: 12px 0;
      border-left: 3px solid #2563eb;
    }}
    label {{
      display: block;
      font-size: 12px;
      font-weight: 600;
      margin: 12px 0 6px;
      color: #d1d5db;
    }}
    input {{
      width: 100%;
      padding: 12px 10px;
      border-radius: 8px;
      border: 1px solid #374151;
      background: #020617;
      color: #e5e7eb;
      font-size: 16px;
      letter-spacing: 4px;
      text-align: center;
    }}
    input:focus {{
      outline: none;
      border-color: #2563eb;
      box-shadow: 0 0 0 2px rgba(37,99,235,0.1);
    }}
    button {{
      width: 100%;
      padding: 9px 10px;
      margin-top: 12px;
      border-radius: 8px;
      border: none;
      background: #2563eb;
      color: white;
      font-weight: 600;
      cursor: pointer;
    }}
    button:hover {{
      background: #1d4ed8;
    }}
    a {{
      color: #60a5fa;
      text-decoration: none;
      font-size: 13px;
    }}
    .msg {{
      color: #f97373;
      font-size: 12px;
      margin: 0 0 12px;
    }}
  </style>
</head>
<body>


  <div class="center">
    <div class="card">
      <h2>Verify OTP</h2>
      <div class="email-display">Sent to {email_masked}</div>
      <div class="msg">{msg}</div>
      
      <form method="post">
        <label>Enter OTP (6 digits)</label>
        <input type="text" name="otp" placeholder="000000" maxlength="6" inputmode="numeric" required autofocus>
        <button type="submit">Verify</button>
      </form>
      
      <p style="margin-top:12px;font-size:13px;text-align:center;">
        Didn't receive? <a href="{url_for('forgot_password')}">Request new OTP</a>
      </p>
    </div>
  </div>
</body>
</html>
"""


@app.route("/forgot-password/reset", methods=["GET", "POST"])
def forgot_password_reset():
    if "forgot_email" not in session:
        return redirect(url_for("forgot_password"))
    
    msg = ""
    if request.method == "POST":
        password = request.form.get("password", "").strip()
        confirm_password = request.form.get("confirm_password", "").strip()
        
        if not password or not confirm_password:
            msg = "All fields required"
        elif len(password) < 8:
            msg = "Password must be at least 8 characters"
        elif password != confirm_password:
            msg = "Passwords do not match"
        else:
            email = session["forgot_email"]
            cursor = mysql.connection.cursor(MySQLdb.cursors.DictCursor)
            
            try:
                # Update password
                cursor.execute(
                    "UPDATE users SET password_hash = %s WHERE email = %s",
                    (hash_password(password), email)
                )
                mysql.connection.commit()
                
                # Fetch user ID for auto-login
                cursor.execute("SELECT id FROM users WHERE email = %s", (email,))
                user = cursor.fetchone()
                cursor.close()
                
                # Auto-login - Session set करो
                session["loggedin"] = True
                session["user_id"] = user["id"]
                session["email"] = email
                
                # Clear forgot password session
                session.pop("forgot_email", None)
                session.pop("forgot_otp", None)
                session.pop("otp_time", None)
                
                return redirect(url_for("forgot_password_success"))
            except Exception as e:
                msg = "Password reset failed. Try again."
                print(f"Error: {e}")
                cursor.close()
    
    return f"""
<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8">
  <title>Reset Password • Docverse Studio</title>
  <link href="https://cdn.jsdelivr.net/npm/bootstrap@5.3.3/dist/css/bootstrap.min.css" rel="stylesheet">
  <link rel="icon" href="/static/img/saturn-favicon.png" type="image/png">

  <style>
    body {{
      margin: 0;
      font-family: system-ui, -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif;
      background: #020617;
      color: #e5e7eb;
    }}
    .center {{
      min-height: 100vh;
      display: flex;
      align-items: center;
      justify-content: center;
    }}
    .card {{
      background: #020617;
      border: 1px solid #1f2937;
      border-radius: 16px;
      padding: 24px 28px;
      width: 340px;
      box-shadow: 0 18px 45px rgba(15,23,42,.9);
    }}
    h2 {{
      color: #60a5fa;
      font-size: 20px;
      margin: 0 0 6px;
    }}
    label {{
      display: block;
      font-size: 12px;
      font-weight: 600;
      margin: 12px 0 6px;
      color: #d1d5db;
    }}
    input {{
      width: 100%;
      padding: 8px 10px;
      border-radius: 8px;
      border: 1px solid #374151;
      background: #020617;
      color: #e5e7eb;
      font-size: 14px;
      margin-bottom: 2px;
    }}
    input:focus {{
      outline: none;
      border-color: #2563eb;
      box-shadow: 0 0 0 2px rgba(37,99,235,0.1);
    }}
    .password-hint {{
      font-size: 11px;
      color: #9ca3af;
      margin: 0 0 12px;
    }}
    button {{
      width: 100%;
      padding: 9px 10px;
      margin-top: 12px;
      border-radius: 8px;
      border: none;
      background: #2563eb;
      color: white;
      font-weight: 600;
      cursor: pointer;
    }}
    button:hover {{
      background: #1d4ed8;
    }}
    a {{
      color: #60a5fa;
      text-decoration: none;
      font-size: 13px;
    }}
    .msg {{
      color: #f97373;
      font-size: 12px;
      margin: 0 0 12px;
    }}
  </style>
</head>
<body>


  <div class="center">
    <div class="card">
       <h2>Set New Password</h2>
      <p style="margin:0 0 12px;font-size:13px;color:#9ca3af;">Create a strong password</p>
      <div class="msg">{msg}</div>
      
      <form method="post">
        <label>New Password</label>
        <input type="password" name="password" placeholder="••••••••" required autofocus>
        <p class="password-hint">🔒 Min 8 characters</p>
        
        <label>Confirm Password</label>
        <input type="password" name="confirm_password" placeholder="••••••••" required>
        
        <button type="submit">Reset Password</button>
      </form>
      
      <p style="margin-top:12px;font-size:13px;text-align:center;">
        <a href="{url_for('login')}">Back to Login</a>
      </p>
    </div>
  </div>
</body>
</html>
"""

@app.route("/forgot-password/success")
def forgot_password_success():
    return f"""
<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8">
  <title>Password Reset • Docverse Studio</title>
  <link href="https://cdn.jsdelivr.net/npm/bootstrap@5.3.3/dist/css/bootstrap.min.css" rel="stylesheet">
  <link rel="icon" href="/static/img/saturn-favicon.png" type="image/png">
   
  <style>
    body {{
      margin: 0;
      font-family: system-ui, -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif;
      background: #020617;
      color: #e5e7eb;
    }}
    .center {{
      min-height: 100vh;
      display: flex;
      align-items: center;
      justify-content: center;
    }}
    .card {{
      background: #020617;
      border: 1px solid #1f2937;
      border-radius: 16px;
      padding: 32px 28px;
      width: 340px;
      box-shadow: 0 18px 45px rgba(15,23,42,.9);
      text-align: center;
    }}
    .success-icon {{
      width: 60px;
      height: 60px;
      background: #10b981;
      border-radius: 50%;
      display: flex;
      align-items: center;
      justify-content: center;
      margin: 0 auto 16px;
      font-size: 32px;
    }}
    h2 {{
      color: #10b981;
      font-size: 20px;
      margin: 0 0 6px;
    }}
    .info {{
      font-size: 13px;
      color: #9ca3af;
      margin: 0 0 20px;
    }}
    a {{
      display: inline-block;
      background: #2563eb;
      color: white;
      padding: 9px 20px;
      border-radius: 8px;
      text-decoration: none;
      font-weight: 600;
      font-size: 13px;
    }}
    a:hover {{
      background: #1d4ed8;
    }}
  </style>
</head>
<body>

  <div class="center">
    <div class="card">
      <div class="success-icon">✓</div>
      <h2>Password Reset!</h2>
      <p class="info">Your password has been successfully updated. Login with your new password.</p>
      <a href="{url_for('welcome')}">Go to Login</a>
    </div>
  </div>
</body>
</html>
"""


# ---------- DB TEST ----------



@app.route("/db-test")
def db_test():
    cursor = mysql.connection.cursor(MySQLdb.cursors.DictCursor)
    cursor.execute("SELECT 1 AS ok")
    row = cursor.fetchone()
    cursor.close()
    return f"DB OK: {row['ok']}"



# ---------- CINEMATIC OPENING PAGE ----------

@app.route("/")
def root():
    if session.get("loggedin"):
        return redirect(url_for("welcome"))
    return redirect(url_for("login"))


@app.route("/welcome")
@login_required
def welcome():
    now = datetime.now().strftime("%Y-%m-%d %H:%M")
    email = session.get("email", "")
    return f"""
<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8">
  <title>Universe • Docverse Studio</title>
  <link href="https://cdn.jsdelivr.net/npm/bootstrap@5.3.3/dist/css/bootstrap.min.css" rel="stylesheet">
  <link rel="stylesheet" href="https://cdn.jsdelivr.net/npm/bootstrap-icons@1.11.3/font/bootstrap-icons.css">
  <link rel="icon" href="/static/img/saturn-favicon.png" type="image/png">
 

  <style>
    * {{ box-sizing:border-box; }}
    body {{
      margin:0;
      height:100vh;
      overflow:hidden;
      font-family: system-ui, -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif;
      background:
        radial-gradient(circle at 15% 0%, #22c55e22 0, transparent 40%),
        radial-gradient(circle at 80% 0%, #38bdf833 0, transparent 45%),
        radial-gradient(circle at top, #1e293b 0, #020617 45%, #000 100%);
      color:#e5e7eb;
    }}
    .nav-top {{
      position:absolute;
      top:0;
      left:0;
      right:0;
      height:56px;
      display:flex;
      align-items:center;
      justify-content:space-between;
      padding:0 16px;
      font-size:13px;
      z-index:3;
      background:linear-gradient(to bottom, rgba(2,6,23,.95), transparent);
      border-bottom:1px solid rgba(15,23,42,0.7);
    }}
    .nav-left {{
      display:flex;
      align-items:center;
      gap:10px;
    }}
    .logo-wrap {{
      display:flex;
      align-items:center;
      justify-content:center;
      width:32px;
      height:32px;
      border-radius:999px;
      background:radial-gradient(circle at 30% 20%, #38bdf8, #4f46e5);
      box-shadow:0 0 18px rgba(56,189,248,0.7);
    }}
    .logo-wrap img {{
      width:20px;
      height:20px;
    }}
    .brand-text {{
      display:flex;
      flex-direction:column;
      line-height:1.1;
    }}
    .brand-name {{
      font-weight:600;
      letter-spacing:.08em;
      text-transform:uppercase;
      font-size:11px;
    }}
    .brand-sub {{
      font-size:10px;
      color:#9ca3af;
    }}
    .nav-right {{
      display:flex;
      align-items:center;
      gap:8px;
    }}
    .nav-right span.user {{
      font-size:12px;
      color:#9ca3af;
    }}
    .nav-right a.btn-sm {{
      padding:4px 10px;
      border-radius:999px;
      border:1px solid #374151;
      color:#9ca3af;
      text-decoration:none;
      font-size:12px;
    }}
    .nav-right a.btn-sm:hover {{
      border-color:#2563eb;
      color:#e5e7eb;
    }}
    .universe {{
      position:absolute;
      inset:0;
      overflow:hidden;
    }}
    .stars {{
      position:absolute;
      inset:0;
      background:
        radial-gradient(2px 2px at 20% 30%, #fbbf24 0, transparent 50%),
        radial-gradient(2px 2px at 80% 70%, #60a5fa 0, transparent 50%),
        radial-gradient(1px 1px at 50% 50%, #a5b4fc 0, transparent 50%),
        radial-gradient(2px 2px at 10% 80%, #22d3ee 0, transparent 50%),
        radial-gradient(1px 1px at 70% 20%, #f87171 0, transparent 50%);
      opacity:.6;
      animation: drift 40s linear infinite;
    }}
    @keyframes drift {{
      0% {{ transform:translate3d(0,0,0); }}
      100% {{ transform:translate3d(-40px,-40px,0); }}
    }}
    .planet {{
      position:absolute;
      width:420px;
      height:420px;
      border-radius:50%;
      background:radial-gradient(circle at 30% 20%, #4ade80, #22c55e, #0f172a);
      top:52%;
      left:14%;
      transform:translate(-50%,-50%);
      box-shadow:0 0 90px rgba(34,197,94,0.45);
      filter:blur(.2px);
    }}
    .ring {{
      position:absolute;
      width:600px;
      height:200px;
      border-radius:50%;
      border:2px solid rgba(129,140,248,0.4);
      top:52%;
      left:14%;
      transform:translate(-50%,-50%) rotate(-18deg);
      box-shadow:0 0 40px rgba(129,140,248,0.5);
    }}
    .core {{
      position:absolute;
      right:12%;
      top:52%;
      transform:translateY(-50%);
      max-width:450px;
      z-index:2;
    }}
    .core-kicker {{
      font-size:11px;
      letter-spacing:.15em;
      text-transform:uppercase;
      color:#60a5fa;
      margin-bottom:6px;
    }}
    .core-title {{
      font-size:30px;
      font-weight:700;
      margin-bottom:8px;
    }}
    .core-sub {{
      font-size:13px;
      color:#9ca3af;
      margin-bottom:16px;
    }}
    .tool-grid {{
      display:grid;
      grid-template-columns:repeat(2,minmax(0,1fr));
      gap:8px;
    }}
    .chip {{
      border-radius:999px;
      border:1px solid #1f2937;
      padding:7px 10px;
      display:flex;
      align-items:center;
      justify-content:space-between;
      cursor:pointer;
      background:rgba(15,23,42,0.9);
      transition:background .15s,border-color .15s,transform .1s;
      font-size:12px;
    }}
    .chip:hover {{
      background:#02081f;
      border-color:#2563eb;
      transform:translateY(-1px);
    }}
    .chip span.label {{
      display:flex;
      align-items:center;
      gap:6px;
    }}
    .chip span.label i.icon {{
      display:inline-flex;
      align-items:center;
      justify-content:center;
      width:20px;
      height:20px;
      border-radius:999px;
      background:#111827;
      color:#60a5fa;
      font-size:12px;
    }}
    .chip span.badge {{
      font-size:10px;
      color:#fbbf24;
    }}
    .chip small {{
      font-size:11px;
      color:#9ca3af;
    }}
    .bottom-hint {{
      position:absolute;
      bottom:10px;
      left:50%;
      transform:translateX(-50%);
      font-size:11px;
      color:#6b7280;
      text-align:center;
    }}
    .bottom-hint span {{
      color:#e5e7eb;
    }}
    @media (max-width:900px) {{
      .planet,.ring {{ display:none; }}
      .core {{
        right:50%;
        transform:translate(50%,-50%);
        padding:0 16px;
      }}
      .tool-grid {{
        grid-template-columns:1fr;
      }}
    }}
  </style>
</head>
<body>

<div class="nav-top">
  <div class="nav-left">
    <div class="logo-wrap">
      <img src="{url_for('static', filename='img/docverse-logo.svg')}" alt="Docverse">
    </div>
    <div class="brand-text">
      <span class="brand-name">DOCVERSE STUDIO</span>
      <span class="brand-sub">{now}</span>
    </div>
  </div>
  <div class="nav-right">
    <span class="user">{email}</span>
    <a href="{url_for('tools')}" class="btn-sm">
      <i class="bi bi-grid-3x3-gap-fill me-1"></i> All tools
    </a>
    <a href="{url_for('logout')}" class="btn-sm">
      <i class="bi bi-box-arrow-right me-1"></i> Logout
    </a>
  </div>
</div>
<div class="universe">
  <div class="stars"></div>
  <div class="planet"></div>
  <div class="ring"></div>
  <div class="core">
    <div class="core-kicker">WELCOME TO YOUR DOCUMENT UNIVERSE</div>
    <div class="core-title">Choose your next move.</div>
    <div class="core-sub">
      Start in the Markdown editor, or jump straight into fast conversions like Word→PDF, PDF→Word, merge, split and more.
    </div>
    <div class="tool-grid">
      <div class="chip" onclick="window.location='{url_for('index')}'">
        <span class="label">
          <i class="icon bi bi-markdown"></i>
          <span>Markdown Studio</span>
        </span>
        <small>Live CSS + PDF</small>
      </div>
      <div class="chip" onclick="window.location='{url_for('docx_to_pdf_page')}'">
        <span class="label">
          <i class="icon bi bi-filetype-docx"></i>
          <span>Word → PDF</span>
        </span>
        <span class="badge">New</span>
      </div>
      <div class="chip" onclick="window.location='{url_for('pdf_to_docx_page')}'">
        <span class="label">
          <i class="icon bi bi-filetype-pdf"></i>
          <span>PDF → Word</span>
        </span>
        <small>Editable DOCX</small>
      </div>
      <div class="chip" onclick="window.location='{url_for('merge_pdf_page')}'">
        <span class="label">
          <i class="icon bi bi-layers"></i>
          <span>Merge PDFs</span>
        </span>
        <small>Combine files</small>
      </div>
      <div class="chip" onclick="window.location='{url_for('split_pdf_page')}'">
        <span class="label">
          <i class="icon bi bi-scissors"></i>
          <span>Split / Extract</span>
        </span>
        <small>Pick pages</small>
      </div>
      <div class="chip" onclick="window.location='{url_for('compress_pdf_page')}'">
        <span class="label">
          <i class="icon bi bi-arrow-down-circle"></i>
          <span>Compress PDF</span>
        </span>
        <small>Smaller size</small>
      </div>
      <div class="chip" onclick="window.location='{url_for('protect_pdf_page')}'">
        <span class="label">
          <i class="icon bi bi-shield-lock"></i>
          <span>Protect / Unlock</span>
        </span>
        <small>Password</small>
      </div>
      <div class="chip" onclick="window.location='{url_for('reorder_pdf_page')}'">
        <span class="label">
          <i class="icon bi bi-arrows-move"></i>
          <span>Reorder pages</span>
        </span>
        <small>Change order</small>
      </div>
    </div>
  </div>
  <div class="bottom-hint">
    <span>Tip:</span> Use this universe as a command center. No ads, no distractions — just your documents.
  </div>
</div>
</body>
</html>
"""







# ---------- MARKDOWN EDITOR (MULTI DOC + LAST SAVED) ----------

@app.route("/editor")
@login_required
def index():
    now = datetime.now().strftime("%Y-%m-%d %H:%M")
    user_id = session["user_id"]

    cursor = mysql.connection.cursor(MySQLdb.cursors.DictCursor)
    cursor.execute(
        "SELECT id, title, updated_at FROM documents WHERE user_id = %s ORDER BY updated_at DESC",
        (user_id,),
    )
    docs = cursor.fetchall()

    current_id = request.args.get("doc_id", type=int)
    if current_id:
        cursor.execute(
            "SELECT * FROM documents WHERE id = %s AND user_id = %s",
            (current_id, user_id),
        )
        doc = cursor.fetchone()
    else:
        cursor.execute(
            "SELECT * FROM documents WHERE user_id = %s ORDER BY updated_at DESC LIMIT 1",
            (user_id,),
        )
        doc = cursor.fetchone()
    cursor.close()

    if doc:
        markdown_text = doc["markdown"]
        css_text = doc["css"]
        last_saved = doc["updated_at"].strftime("%Y-%m-%d %H:%M")
        current_doc_id = doc["id"]
    else:
        markdown_text = """# Welcome to Docverse Studio

- Live markdown preview
- Custom CSS per document
- Dark & light mode
- Watermark in PDF

```python
print("Hello, world!")
```"""
        css_text = """body {
  font-family: system-ui, -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif;
  padding: 24px;
  color: #e5e7eb;
  background:#020617;
}
.document-container {
  max-width: 800px;
  margin: 0 auto;
  line-height: 1.6;
}
.watermark {
  position: fixed;
  bottom: 20px;
  right: 20px;
  opacity: 0.2;
  font-size: 12px;
}"""
        last_saved = "Never"
        current_doc_id = None

    docs_list_html = ""
    for d in docs:
        active = "style='background: var(--accent-soft);'" if d["id"] == current_doc_id else ""
        docs_list_html += f"""
        <button class="doc-item" {active} onclick="window.location='/editor?doc_id={d['id']}'">
          <div class="doc-title">{d['title']}</div>
          <div class="doc-meta">{d['updated_at'].strftime("%b %d, %H:%M")}</div>
        </button>
        """

    now_safe = now
    user_email = session.get("email", "")

    return f"""<!DOCTYPE html>
<html lang="en" data-theme="dark">
<head>
  <meta charset="UTF-8">
 <title>Markdown Studio • Docverse Studio</title>
  <link href="https://cdn.jsdelivr.net/npm/bootstrap@5.3.3/dist/css/bootstrap.min.css" rel="stylesheet">
  <link rel="stylesheet" href="https://cdn.jsdelivr.net/npm/bootstrap-icons@1.11.3/font/bootstrap-icons.css">
<link rel="icon" href="/static/img/saturn-favicon.png" type="image/png">

  <style>
  :root {{
    --bg: #020617;
    --bg-alt: #020617;
    --fg: #e5e7eb;
    --fg-muted: #9ca3af;
    --border: #1f2937;
    --accent: #2563eb;
    --accent-soft: #0b1120;
  }}
   .logo-icon {{
  width: 24px;
  height: 24px;
  border-radius: 999px;
  display: flex;
  align-items: center;
  justify-content: center;
  background: radial-gradient(circle at 30% 20%, #38bdf8, #4f46e5);
  box-shadow: 0 0 12px rgba(56,189,248,0.5);
  font-size: 13px;
}}
  * {{ box-sizing: border-box; }}
  body {{
    margin: 0;
    font-family: system-ui, -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif;
    background: var(--bg);
    color: var(--fg);
  }}
  .topbar {{
    height: 56px;
    display: flex;
    align-items: center;
    justify-content: space-between;
    padding: 0 16px;
    border-bottom: 1px solid var(--border);
    background: var(--bg-alt);
    position: sticky;
    top: 0;
    z-index: 10;
  }}
  .logo {{
    display: flex;
    align-items: center;
    gap: 8px;
    font-weight: 600;
  }}
  .subbar {{
    height: 32px;
    display: flex;
    align-items: center;
    justify-content: space-between;
    padding: 0 16px;
    border-bottom: 1px solid var(--border);
    background: #020617;
    font-size: 12px;
    color: var(--fg-muted);
  }}
  .main-content {{
    display: flex;
    min-height: calc(100vh - 96px);
  }}
  .footer {{
    height: 40px;
    display: flex;
    align-items: center;
    justify-content: center;
    font-size: 12px;
    color: var(--fg-muted);
    border-top: 1px solid var(--border);
    background: var(--bg-alt);
  }}
  .btn-sm-pill {{
    border-radius: 999px;
    border: 1px solid var(--border);
    padding: 4px 10px;
    font-size: 12px;
    color: var(--fg);
    background: transparent;
    text-decoration: none;
  }}
  .btn-sm-pill:hover {{
    border-color: var(--accent);
    color: var(--accent);
  }}
  .editor-wrapper {{
    display: flex;
    flex: 1;
  }}
  .sidebar {{
    width: 260px;
    padding: 12px 12px 16px;
    border-right: 1px solid var(--border);
    background: #020617;
    display: flex;
    flex-direction: column;
    gap: 10px;
  }}
  .sidebar h3 {{
    margin: 0 0 8px;
    font-size: 14px;
  }}
  .docs-list {{
    margin-top: 4px;
    border-top: 1px solid var(--border);
    padding-top: 8px;
    max-height: 220px;
    overflow-y: auto;
  }}
  .doc-item {{
    width: 100%;
    text-align: left;
    border-radius: 8px;
    border: 1px solid transparent;
    padding: 6px 8px;
    margin-bottom: 4px;
    background: transparent;
    cursor: pointer;
  }}
  .doc-item:hover {{
    border-color: var(--accent-soft);
    background: #0b1120;
  }}
  .doc-title {{
    font-size: 13px;
    font-weight: 500;
  }}
  .doc-meta {{
    font-size: 11px;
    color: var(--fg-muted);
  }}
  .option-group {{
    margin-top: 12px;
    display: flex;
    flex-direction: column;
    gap: 6px;
  }}
  .checkbox-label {{
    display: flex;
    align-items: center;
    gap: 6px;
    font-size: 13px;
    color: var(--fg-muted);
  }}
  .input-sm {{
    padding: 4px 8px;
    border-radius: 6px;
    border: 1px solid var(--border);
    background: #020617;
    color: var(--fg);
    font-size: 12px;
  }}
  .panes {{
    display: flex;
    flex: 1;
    min-width: 0;
  }}
  .pane {{
    flex: 1;
    display: flex;
    flex-direction: column;
    border-left: 1px solid var(--border);
  }}
  .pane:first-child {{ border-left: none; }}
  .pane-header {{
    padding: 8px 12px;
    border-bottom: 1px solid var(--border);
    background: #020617;
    font-size: 13px;
    color: var(--fg-muted);
  }}
  .code-area {{
    flex: 1;
    border: none;
    padding: 12px;
    resize: none;
    font-family: "JetBrains Mono", ui-monospace, SFMono-Regular, Menlo, Monaco, Consolas, "Liberation Mono", "Courier New", monospace;
    font-size: 13px;
    background: #020617;
    color: var(--fg);
  }}
  .code-area:focus {{ outline: none; }}
  #preview-frame {{
    border: none;
    flex: 1;
    background: white;
  }}
  .css-panel {{
    position: fixed;
    right: 16px;
    bottom: 16px;
    width: 420px;
    max-width: calc(100% - 32px);
    height: 320px;
    border-radius: 12px;
    border: 1px solid var(--border);
    background: #020617;
    display: flex;
    flex-direction: column;
    box-shadow: 0 10px 40px rgba(15, 23, 42, 0.35);
  }}
  .css-panel.hidden {{ display: none; }}
  .css-panel-header {{
    padding: 8px 12px;
    border-bottom: 1px solid var(--border);
    display: flex;
    align-items: center;
    justify-content: space-between;
  }}
  .css-panel .code-area {{ font-size: 12px; }}
  body.focus-mode .sidebar {{ display: none; }}
  body.focus-mode .pane-preview {{ display: none; }}
  body.focus-mode .pane-editor {{ flex: 1 1 100%; }}
  @media (max-width: 900px) {{
    .sidebar {{ display: none; }}
    .panes {{ flex-direction: column; }}
    .pane {{ min-height: 50vh; }}
  }}
  </style>
</head>
<body>

 <header class="topbar">
  <div class="logo">
    <div class="logo-icon">
      <i class="bi bi-markdown"></i>
    </div>
    <div style="display:flex;flex-direction:column;gap:1px;">
      <span style="font-weight:700;font-size:12px;">DOCVERSE STUDIO</span>
      <span style="font-size:10px;color:#6b7280;">Markdown Studio</span>
    </div>
  </div>
  <div class="d-flex align-items-center gap-2">
    <a href="{url_for('tools')}" class="btn-sm-pill"><i class="bi bi-grid-3x3-gap-fill me-1"></i>All tools</a>
    <span style="font-size:13px;color:#6b7280;">{user_email}</span>
    <a href="{url_for('logout')}" class="btn-sm-pill"><i class="bi bi-box-arrow-right me-1"></i>Logout</a>
  </div>
</header>

  <div class="subbar">
    <span>Last saved: {last_saved}</span>
    <span>Tip: Save to create new versions in cloud</span>
  </div>

  <main class="main-content">
    <div class="editor-wrapper">
      <aside class="sidebar">
        <h3>Your documents</h3>
        <div class="docs-list">
          {docs_list_html or "<div style='font-size:12px;color:var(--fg-muted);'>No documents yet.</div>"}
        </div>

        <h3 style="margin-top:12px;">Tools</h3>
        <button id="css-toggle" class="btn-sm-pill w-100">CSS Editor</button>
        <button id="focus-toggle" class="btn-sm-pill w-100 mt-1">Focus Mode</button>
        <button id="template-report" class="btn-sm-pill w-100 mt-1">Report template</button>
        <button id="template-assignment" class="btn-sm-pill w-100 mt-1">Assignment template</button>

        <div class="option-group">
          <label class="checkbox-label">
            <input type="checkbox" id="watermark-toggle" checked>
            <span>Add watermark</span>
          </label>
          <input type="text" id="watermark-text" value="25SCSE1410098" class="input-sm">
        </div>

        <button id="save-cloud" type="button" class="btn-sm-pill w-100 mt-2">Save to Cloud (New doc)</button>

        <form id="pdf-form" method="post" action="/export-pdf" target="_blank" class="mt-2">
          <input type="hidden" name="markdown" id="pdf-markdown">
          <input type="hidden" name="css" id="pdf-css">
          <input type="hidden" name="watermark" id="pdf-watermark">
          <button type="submit" class="btn-sm-pill w-100" style="background:var(--accent);border-color:var(--accent);color:white;">
            Export PDF
          </button>
        </form>
      </aside>

      <section class="panes">
        <div class="pane pane-editor">
          <div class="pane-header">Markdown</div>
          <textarea id="markdown-input" class="code-area" spellcheck="false">{markdown_text}</textarea>
        </div>
        <div class="pane pane-preview">
          <div class="pane-header">Live Preview</div>
          <iframe id="preview-frame"></iframe>
        </div>
      </section>

      <div id="css-panel" class="css-panel hidden">
        <div class="css-panel-header">
          <span>CSS Editor</span>
          <button id="css-close" style="background:none;border:none;color:var(--fg-muted);cursor:pointer;">✕</button>
        </div>
        <textarea id="css-input" class="code-area" spellcheck="false">{css_text}</textarea>
      </div>
    </div>
  </main>

  <footer class="footer">
    <span>Flask + APITemplate.io • Docverse Studio</span>
  </footer>

  <script>
  const cssToggle = document.getElementById("css-toggle");
  const cssPanel = document.getElementById("css-panel");
  const cssClose = document.getElementById("css-close");
  const markdownInput = document.getElementById("markdown-input");
  const cssInput = document.getElementById("css-input");
  const previewFrame = document.getElementById("preview-frame");
  const focusToggle = document.getElementById("focus-toggle");
  const templateReport = document.getElementById("template-report");
  const templateAssignment = document.getElementById("template-assignment");
  const watermarkToggle = document.getElementById("watermark-toggle");
  const watermarkText = document.getElementById("watermark-text");
  const pdfForm = document.getElementById("pdf-form");
  const pdfMarkdown = document.getElementById("pdf-markdown");
  const pdfCss = document.getElementById("pdf-css");
  const pdfWatermark = document.getElementById("pdf-watermark");
  const saveCloudBtn = document.getElementById("save-cloud");

  if (cssToggle && cssPanel && cssClose) {{
    cssToggle.addEventListener("click", () => cssPanel.classList.remove("hidden"));
    cssClose.addEventListener("click", () => cssPanel.classList.add("hidden"));
  }}

  let renderTimeout = null;
  function getWatermark() {{
    if (!watermarkToggle || !watermarkText) return "";
    return watermarkToggle.checked ? (watermarkText.value || "") : "";
  }}

  function renderPreview() {{
    if (!markdownInput || !cssInput || !previewFrame) return;
    const markdown = markdownInput.value;
    const css = cssInput.value;
    const watermark = getWatermark();

    localStorage.setItem("docverse-md", markdown);
    localStorage.setItem("docverse-css", css);

    fetch("/render", {{
      method: "POST",
      headers: {{"Content-Type": "application/json"}},
      body: JSON.stringify({{ markdown, css, watermark }})
    }})
      .then(res => res.json())
      .then(data => {{ previewFrame.srcdoc = data.html; }})
      .catch(err => console.error("Render error", err));
  }}

  function scheduleRender() {{
    if (renderTimeout) clearTimeout(renderTimeout);
    renderTimeout = setTimeout(renderPreview, 300);
  }}

  if (markdownInput) {{
    const savedMd = localStorage.getItem("docverse-md");
    if (savedMd) markdownInput.value = savedMd;
    markdownInput.addEventListener("input", scheduleRender);
  }}
  if (cssInput) {{
    const savedCss = localStorage.getItem("docverse-css");
    if (savedCss) cssInput.value = savedCss;
    cssInput.addEventListener("input", scheduleRender);
  }}
  if (watermarkToggle) watermarkToggle.addEventListener("change", scheduleRender);
  if (watermarkText) watermarkText.addEventListener("input", scheduleRender);

  window.addEventListener("load", renderPreview);

  if (focusToggle) {{
    focusToggle.addEventListener("click", () =>
      document.body.classList.toggle("focus-mode")
    );
  }}

  if (templateReport && markdownInput) {{
    templateReport.addEventListener("click", () => {{
      markdownInput.value = `# Project Report

## Introduction

Write your introduction here.

## Methodology

Describe your methodology.

## Results

- Point 1
- Point 2

## Conclusion

Summarize your findings.`;
      scheduleRender();
    }});
  }}

  if (templateAssignment && markdownInput) {{
    templateAssignment.addEventListener("click", () => {{
      markdownInput.value = `# Assignment Title

**Name:** Your Name  
**Roll No:** 25SCSE1410098  

## Question 1

Write your answer.

## Question 2

Write your answer.`;
      scheduleRender();
    }});
  }}

  if (pdfForm && markdownInput && cssInput) {{
    pdfForm.addEventListener("submit", () => {{
      pdfMarkdown.value = markdownInput.value;
      pdfCss.value = cssInput.value;
      pdfWatermark.value = getWatermark();
    }});
  }}

  async function saveToCloud() {{
    if (!markdownInput || !cssInput) return;
    const markdown = markdownInput.value;
    const css = cssInput.value;
    const title = (markdown.split("\\n")[0] || "Untitled").replace(/^#\\s*/, "") || "Untitled";

    try {{
      const res = await fetch("/save", {{
        method: "POST",
        headers: {{"Content-Type": "application/json"}},
        body: JSON.stringify({{ markdown, css, title }})
      }});
      const data = await res.json();
      console.log("Save result:", data);
      alert("Saved as new document in cloud");
      window.location.reload();
    }} catch (e) {{
      console.error(e);
      alert("Save failed");
    }}
  }}

  if (saveCloudBtn) {{
    saveCloudBtn.addEventListener("click", saveToCloud);
  }}
  </script>
</body>
</html>
"""

    # (editor HTML same as previous answer, sirf URL index->/editor updated)
    # ---- for brevity yahan se tu previous version ka editor HTML paste kar sakta hai ----
    # Because answer character limit ke karan full editor template repeat nahi kar pa raha,
    # but logic same rahega (sirf route /editor). [conversation_history:1]


    # yaha simple redirect de deta hun, tu apne project me purana editor HTML hi rakh:
    return redirect(url_for("tools"))  # CHANGE: yahaan tera full editor HTML use karega



# ---------- TOOLS DASHBOARD  ----------

@app.route("/tools")
@login_required
def tools():
    now = datetime.now().strftime("%Y-%m-%d %H:%M")
    watermark = "Built for students by Rajali • No ads, just clean tools."
    email = session.get("email", "")
    return f"""<!DOCTYPE html>
<html lang="en" data-theme="dark">
<head>
  <meta charset="UTF-8">
  <title>Tools • Docverse Studio</title>
  <link href="https://cdn.jsdelivr.net/npm/bootstrap@5.3.3/dist/css/bootstrap.min.css" rel="stylesheet">
  <link rel="stylesheet" href="https://cdn.jsdelivr.net/npm/bootstrap-icons@1.11.3/font/bootstrap-icons.css">
  <link rel="icon" href="/static/img/saturn-favicon.png" type="image/png">

  <style>
    body {{
      background: #020617;
      color: #e5e7eb;
      font-family: system-ui, -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif;
    }}
    .navbar {{
      background: #020617;
      border-bottom: 1px solid #1f2937;
    }}
    .navbar-brand {{
      font-weight: 700;
      color: #e5e7eb;
      display: flex !important;
      align-items: center;
      gap: 8px;
    }}
    .navbar-brand span {{
      font-size: 12px;
      color: #6b7280;
      margin-left: auto;
    }}
    .logo-icon {{
      width: 24px;
      height: 24px;
      border-radius: 999px;
      background: radial-gradient(circle at 30% 20%, #38bdf8, #4f46e5);
      display: flex;
      align-items: center;
      justify-content: center;
      color: #e5e7eb;
      font-size: 13px;
      box-shadow: 0 0 12px rgba(56,189,248,0.5);
      flex-shrink: 0;
    }}
    .navbar-text {{
      color: #9ca3af !important;
      font-size: 14px;
    }}
    .hero {{
      padding: 32px 0 16px;
      text-align: center;
    }}
    .hero-title {{
      font-size: 28px;
      font-weight: 700;
    }}
    .hero-sub {{
      font-size: 14px;
      color: #9ca3af;
    }}
    @keyframes pulse-icon {{
      0%, 100% {{ opacity: 1; transform: scale(1); }}
      50% {{ opacity: 0.7; transform: scale(1.1); }}
    }}
    .pulse-icon {{
      animation: pulse-icon 1.5s ease-in-out infinite;
    }}
    .section-title {{
      font-size: 16px;
      font-weight: 600;
      margin: 18px 0 8px;
      color: #e5e7eb;
    }}
    .tool-card {{
      background: #020617;
      border-radius: 16px;
      border: 1px solid #1f2937;
      padding: 16px 16px 14px;
      box-shadow: 0 16px 40px rgba(15,23,42,0.9);
      transition: transform .15s, box-shadow .15s, border-color .15s, background .15s;
      position: relative;
      overflow: hidden;
      cursor: pointer;
      height: 100%;
    }}
    .tool-card:hover {{
      transform: translateY(-2px);
      border-color: #2563eb;
      background: #02081f;
      box-shadow: 0 18px 50px rgba(37,99,235,0.35);
    }}
    .tool-icon {{
      width: 42px;
      height: 42px;
      border-radius: 999px;
      background: #111827;
      display: flex;
      align-items: center;
      justify-content: center;
      color: #60a5fa;
      margin-bottom: 10px;
    }}
    .tool-title {{
      font-size: 14px;
      font-weight: 600;
      margin-bottom: 4px;
    }}
    .tool-desc {{
      font-size: 12px;
      color: #9ca3af;
      margin-bottom: 8px;
    }}
    .tool-badge {{
      font-size: 11px;
      color: #f97316;
      background: rgba(248,150,30,0.08);
      border-radius: 999px;
      padding: 2px 8px;
    }}
    .watermark-bar {{
      border-top: 1px solid #1f2937;
      padding: 10px 0;
      font-size: 11px;
      color: #6b7280;
      text-align: center;
    }}
  </style>
</head>
<body>
<nav class="navbar navbar-expand-lg navbar-dark px-3">
  <a class="navbar-brand" href="{url_for('welcome')}">
    <div class="logo-icon">
      <i class="bi bi-grid-3x3-gap-fill"></i>
    </div>
    <div style="display:flex;flex-direction:column;gap:1px;">
      <span style="font-weight:700;font-size:12px;">DOCVERSE STUDIO</span>
      <span style="font-size:10px;color:#6b7280;">Tools Dashboard</span>
    </div>
    <span>{now}</span>
  </a>
  <div class="ms-auto d-flex align-items-center gap-2">
    <a href="{url_for('welcome')}" class="btn btn-outline-light btn-sm rounded-pill border-secondary">
      <i class="bi bi-stars me-1"></i> Universe
    </a>
    <span class="navbar-text d-none d-md-inline">{email}</span>
    <a href="{url_for('logout')}" class="btn btn-outline-secondary btn-sm rounded-pill">
      <i class="bi bi-box-arrow-right me-1"></i> Logout
    </a>
  </div>
</nav>

<div class="container py-3">
  <section class="hero">
    <div class="hero-title">Pick your PDF superpower <i class="bi bi-lightning-fill pulse-icon" style="color:#facc15;margin-left:8px;font-size:0.95em;"></i></div>
    <div class="hero-sub">Fast, clean and student‑friendly tools inspired by Sejda & iLovePDF.</div>
  </section>

  <div class="section-title">Most popular</div>
  <div class="row g-3">
    <div class="col-12 col-sm-6 col-lg-4">
      <a href="{url_for('index')}" class="text-decoration-none text-reset">
        <div class="tool-card">
          <div class="tool-icon"><i class="bi bi-markdown"></i></div>
          <div class="tool-title">Markdown → PDF</div>
          <div class="tool-desc">Write in Markdown, style with CSS, export clean PDFs with watermark.</div>
          <span class="tool-badge">Most used</span>
        </div>
      </a>
    </div>

    <div class="col-12 col-sm-6 col-lg-4">
      <a href="{url_for('docx_to_pdf_page')}" class="text-decoration-none text-reset">
        <div class="tool-card">
          <div class="tool-icon"><i class="bi bi-filetype-docx"></i></div>
          <div class="tool-title">Word → PDF</div>
          <div class="tool-desc">Upload DOCX and get a high‑quality PDF using a conversion engine.</div>
          <span class="tool-badge">New</span>
        </div>
      </a>
    </div>

    <div class="col-12 col-sm-6 col-lg-4">
      <a href="{url_for('pdf_to_docx_page')}" class="text-decoration-none text-reset">
        <div class="tool-card">
          <div class="tool-icon"><i class="bi bi-file-earmark-arrow-down"></i></div>
          <div class="tool-title">PDF → Word</div>
          <div class="tool-desc">Turn PDFs into editable DOCX while keeping layout as much as possible.</div>
          <span class="tool-badge">Layout aware*</span>
        </div>
      </a>
    </div>
  </div>

  <div class="section-title">Merge & organize</div>
  <div class="row g-3">
    <div class="col-12 col-sm-6 col-lg-4">
      <a href="{url_for('merge_pdf_page')}" class="text-decoration-none text-reset">
        <div class="tool-card">
          <div class="tool-icon"><i class="bi bi-layers"></i></div>
          <div class="tool-title">Merge PDFs</div>
          <div class="tool-desc">Combine multiple PDFs into one, classroom‑ready file.</div>
          <span class="tool-badge">Working</span>
        </div>
      </a>
    </div>
    <div class="col-12 col-sm-6 col-lg-4">
      <a href="{url_for('split_pdf_page')}" class="text-decoration-none text-reset">
        <div class="tool-card">
          <div class="tool-icon"><i class="bi bi-columns-gap"></i></div>
          <div class="tool-title">Split & extract</div>
          <div class="tool-desc">Extract only the pages you care about into a new PDF.</div>
          <span class="tool-badge">Working</span>
        </div>
      </a>
    </div>
    <div class="col-12 col-sm-6 col-lg-4">
      <a href="{url_for('reorder_pdf_page')}" class="text-decoration-none text-reset">
        <div class="tool-card">
          <div class="tool-icon"><i class="bi bi-arrows-move"></i></div>
          <div class="tool-title">Reorder pages</div>
          <div class="tool-desc">Change page order by entering page indices.</div>
          <span class="tool-badge">Working</span>
        </div>
      </a>
    </div>
  </div>

  <div class="section-title">Security & size</div>
  <div class="row g-3 mb-2">
    <div class="col-12 col-sm-6 col-lg-4">
      <a href="{url_for('protect_pdf_page')}" class="text-decoration-none text-reset">
        <div class="tool-card">
          <div class="tool-icon"><i class="bi bi-shield-lock"></i></div>
          <div class="tool-title">Protect with password</div>
          <div class="tool-desc">Lock your PDF with a password before sharing.</div>
          <span class="tool-badge">Working</span>
        </div>
      </a>
    </div>
    <div class="col-12 col-sm-6 col-lg-4">
      <a href="{url_for('unlock_pdf_page')}" class="text-decoration-none text-reset">
        <div class="tool-card">
          <div class="tool-icon"><i class="bi bi-unlock"></i></div>
          <div class="tool-title">Unlock PDF</div>
          <div class="tool-desc">Remove password if you already know it.</div>
          <span class="tool-badge">Working</span>
        </div>
      </a>
    </div>
    <div class="col-12 col-sm-6 col-lg-4">
      <a href="{url_for('compress_pdf_page')}" class="text-decoration-none text-reset">
        <div class="tool-card">
          <div class="tool-icon"><i class="bi bi-arrow-down-circle"></i></div>
          <div class="tool-title">Compress PDF</div>
          <div class="tool-desc">Shrink file size for faster uploads & emails.</div>
          <span class="tool-badge">Basic</span>
        </div>
      </a>
    </div>
  </div>
</div>

<div class="watermark-bar">
  {watermark}
</div>
</body>
</html>
"""


# ---------- BACKEND: MARKDOWN RENDER / EXPORT / SAVE ----------



# ---------- MARKDOWN BACKEND API ----------

@app.route("/render", methods=["POST"])
@login_required
def render_markdown():
    data = request.get_json(force=True)
    markdown_text = data.get("markdown", "")
    css = data.get("css", "")
    watermark = data.get("watermark", "")
    html_content = md.markdown(markdown_text, extensions=["fenced_code", "tables"])
    full_html = f"""<!DOCTYPE html>
<html>
<head>
<meta charset="utf-8">
<style>
{css}
</style>
</head>
<body>
<div class="document-container">
{html_content}
</div>
<div class="watermark">{watermark}</div>
</body>
</html>"""
    return {"html": full_html}


@app.route("/export-pdf", methods=["POST"])
@login_required
def export_pdf():
    markdown_text = request.form.get("markdown", "")
    css = request.form.get("css", "")
    watermark = request.form.get("watermark", "")
    html_content = md.markdown(markdown_text, extensions=["fenced_code", "tables"])
    full_html = f"""<!DOCTYPE html>
<html>
<head>
<meta charset="utf-8">
<style>
{css}
</style>
</head>
<body>
<div class="document-container">
{html_content}
</div>
<div class="watermark">{watermark}</div>
</body>
</html>"""
    pdf_bytes = generate_pdf_from_html(full_html, css)
    return send_file(
        io.BytesIO(pdf_bytes),
        as_attachment=True,
        download_name="document.pdf",
        mimetype="application/pdf",
    )


@app.route("/save", methods=["POST"])
@login_required
def save_document():
    data = request.get_json(force=True)
    markdown_text = data.get("markdown", "")
    css = data.get("css", "")
    title = data.get("title", "Untitled")
    user_id = session["user_id"]

    cursor = mysql.connection.cursor(MySQLdb.cursors.DictCursor)
    cursor.execute(
        "INSERT INTO documents (user_id, title, markdown, css) VALUES (%s, %s, %s, %s)",
        (user_id, title, markdown_text, css),
    )
    mysql.connection.commit()
    cursor.close()
    return jsonify({"status": "ok"})




# ---------- PDF → DOCX (page + backend) ----------


@app.route("/tools/pdf-to-docx", methods=["GET"])
@login_required
def pdf_to_docx_page():
    now = datetime.now().strftime("%Y-%m-%d %H:%M")
    watermark = "Built with ❤️ by Rajali • PDF in, editable Word out."
    email = session.get("email", "")
    return f"""<!DOCTYPE html>
<html lang="en" data-theme="dark">
<head>
  <meta charset="UTF-8">
  <title>PDF → DOCX • Docverse Studio</title>
  <link href="https://cdn.jsdelivr.net/npm/bootstrap@5.3.3/dist/css/bootstrap.min.css" rel="stylesheet">
  <link rel="stylesheet" href="https://cdn.jsdelivr.net/npm/bootstrap-icons@1.11.3/font/bootstrap-icons.css">
  <link rel="icon" href="/static/img/saturn-favicon.png" type="image/png">

  <style>
  body {{
    background:#020617;
    color:#e5e7eb;
    font-family: system-ui, -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif;
  }}
  .topbar {{
    height:48px;
    display:flex;
    align-items:center;
    justify-content:space-between;
    padding:0 16px;
    border-bottom:1px solid #1f2937;
    background:#020617;
  }}
  .topbar-left {{
    display:flex;
    align-items:center;
    gap:8px;
    font-size:13px;
  }}
  .logo-circle {{
    width:26px;
    height:26px;
    border-radius:999px;
    display:flex;
    align-items:center;
    justify-content:center;
    background:radial-gradient(circle at 30% 20%, #f97316, #facc15);
    box-shadow:0 0 12px rgba(248,181,35,0.5);
    font-size:14px;
  }}
  .brand-label {{
    text-transform:uppercase;
    letter-spacing:.1em;
    font-weight:600;
    font-size:11px;
    color:#e5e7eb;
  }}
  .brand-sub {{
    font-size:10px;
    color:#9ca3af;
  }}
  .topbar-right {{
    display:flex;
    align-items:center;
    gap:8px;
    font-size:11px;
    color:#9ca3af;
  }}
  .topbar-right a {{
    text-decoration:none;
    color:#9ca3af;
    padding:3px 9px;
    border-radius:999px;
    border:1px solid #374151;
  }}
  .topbar-right a:hover {{
    border-color:#2563eb;
    color:#e5e7eb;
  }}
  .container-narrow {{
    max-width:720px;
    margin:32px auto;
  }}
  .dropzone {{
    border-radius:18px;
    border:2px dashed #374151;
    background:#020617;
    padding:32px 20px;
    text-align:center;
    cursor:pointer;
    box-shadow:0 18px 45px rgba(15,23,42,.9);
  }}
  .dropzone:hover {{
    border-color:#2563eb;
    background:#02081f;
  }}
  .big-icon {{
    font-size:36px;
    margin-bottom:8px;
    color:#60a5fa;
  }}
  #file-name {{
    margin-top:8px;
    font-size:13px;
    color:#93c5fd;
  }}
  #status {{
    margin-top:10px;
    font-size:13px;
    color:#9ca3af;
  }}
  input[type=file] {{
    display:none;
  }}
  .watermark-bar {{
    border-top:1px solid #1f2937;
    padding:10px 0;
    font-size:11px;
    color:#6b7280;
    text-align:center;
  }}
  </style>
</head>
<body>
<div class="topbar">
  <div class="topbar-left">
    <div class="logo-circle">
      <i class="bi bi-filetype-pdf"></i>
    </div>
    <div class="d-flex flex-column lh-1">
      <span class="brand-label">DOCVERSE STUDIO</span>
      <span class="brand-sub">PDF → DOCX · {now}</span>
    </div>
  </div>
  <div class="topbar-right">
    <span class="d-none d-md-inline">{email}</span>
    <a href="{url_for('tools')}"><i class="bi bi-grid-3x3-gap-fill me-1"></i>Tools</a>
    <a href="{url_for('welcome')}"><i class="bi bi-stars me-1"></i>Universe</a>
    <a href="{url_for('logout')}"><i class="bi bi-box-arrow-right me-1"></i>Logout</a>
  </div>
</div>

<div class="container container-narrow">
  <h3 class="mb-2">PDF → DOCX</h3>
  <p class="text-secondary small mb-3">Upload a PDF and get an editable Word file. Layout is preserved as much as open‑source tools allow.</p>

  <form id="pdf-upload-form" method="post" action="{url_for('pdf_to_docx_convert')}" enctype="multipart/form-data">
    <label class="dropzone w-100" id="dropzone">
      <input type="file" name="pdf_file" id="pdf-file" accept="application/pdf">
      <div class="big-icon"><i class="bi bi-filetype-pdf"></i></div>
      <div class="fw-semibold mb-1">Drop PDF here or click to browse</div>
      <div class="small text-secondary">Step 1: Upload • Step 2: Convert • Step 3: Download DOCX</div>
      <div id="file-name"></div>
    </label>
    <div class="text-center mt-3">
      <button type="submit" class="btn btn-primary rounded-pill px-4">
        <i class="bi bi-file-earmark-word me-1"></i> Convert to DOCX
      </button>
    </div>
    <div id="status" class="text-center"></div>
  </form>
</div>

<div class="watermark-bar">
  {watermark}
</div>

<script>
const dropzone = document.getElementById("dropzone");
const fileInput = document.getElementById("pdf-file");
const fileNameEl = document.getElementById("file-name");
const statusEl = document.getElementById("status");
const form = document.getElementById("pdf-upload-form");

if (dropzone && fileInput) {{
  dropzone.addEventListener("click", () => fileInput.click());

  fileInput.addEventListener("change", () => {{
    if (fileInput.files.length > 0) {{
      fileNameEl.textContent = fileInput.files[0].name;
    }} else {{
      fileNameEl.textContent = "";
    }}
  }});

  dropzone.addEventListener("dragover", (e) => {{
    e.preventDefault();
    dropzone.style.borderColor = "#2563eb";
  }});
  dropzone.addEventListener("dragleave", (e) => {{
    e.preventDefault();
    dropzone.style.borderColor = "#374151";
  }});
  dropzone.addEventListener("drop", (e) => {{
    e.preventDefault();
    dropzone.style.borderColor = "#374151";
    if (e.dataTransfer.files && e.dataTransfer.files.length > 0) {{
      const file = e.dataTransfer.files[0];
      if (file.type === "application/pdf" || file.name.toLowerCase().endsWith(".pdf")) {{
        fileInput.files = e.dataTransfer.files;
        fileNameEl.textContent = file.name;
      }} else {{
        alert("Please drop a PDF file.");
      }}
    }}
  }});
}}

if (form) {{
  form.addEventListener("submit", () => {{
    statusEl.textContent = "Converting… please wait.";
  }});
}}
</script>
</body>
</html>
"""




@app.route("/tools/pdf-to-docx", methods=["POST"])
@login_required
def pdf_to_docx_convert():
    file = request.files.get("pdf_file")
    if not file or file.filename == "":
        return "No file uploaded", 400
    if not file.filename.lower().endswith(".pdf"):
        return "Only PDF files are supported", 400


    pdf_bytes = file.read()
    docx_bytes = convert_pdf_to_docx_bytes(pdf_bytes)  # pdf2docx [web:147][web:156]


    download_name = os.path.splitext(file.filename)[0] + ".docx"
    return send_file(
        io.BytesIO(docx_bytes),
        as_attachment=True,
        download_name=download_name,
        mimetype="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    )



# ---------- DOCX → PDF (page + backend) ----------


@app.route("/tools/docx-to-pdf", methods=["GET"])
@login_required
def docx_to_pdf_page():
    now = datetime.now().strftime("%Y-%m-%d %H:%M")
    watermark = "Built with ❤️ by Rajali • Your DOCX, upgraded to a neat PDF."
    email = session.get("email", "")
    return f"""<!DOCTYPE html>
<html lang="en" data-theme="dark">
<head>
  <meta charset="UTF-8">
  <title>Word → PDF • Docverse Studio</title>
  <link href="https://cdn.jsdelivr.net/npm/bootstrap@5.3.3/dist/css/bootstrap.min.css" rel="stylesheet">
  <link rel="stylesheet" href="https://cdn.jsdelivr.net/npm/bootstrap-icons@1.11.3/font/bootstrap-icons.css">
  <link rel="icon" href="/static/img/saturn-favicon.png" type="image/png">
  <style>
    body {{
      background:#020617;
      color:#e5e7eb;
      font-family: system-ui, -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif;
    }}
    .topbar {{
      height:48px;
      display:flex;
      align-items:center;
      justify-content:space-between;
      padding:0 16px;
      border-bottom:1px solid #1f2937;
      background:#020617;
    }}
    .topbar-left {{
      display:flex;
      align-items:center;
      gap:8px;
      font-size:13px;
    }}
    .logo-circle {{
      width:26px;
      height:26px;
      border-radius:999px;
      display:flex;
      align-items:center;
      justify-content:center;
      background:radial-gradient(circle at 30% 20%, #38bdf8, #0ea5e9);
      box-shadow:0 0 12px rgba(56,189,248,0.5);
      font-size:14px;
    }}
    .brand-label {{
      text-transform:uppercase;
      letter-spacing:.1em;
      font-weight:600;
      font-size:11px;
      color:#e5e7eb;
    }}
    .brand-sub {{
      font-size:10px;
      color:#9ca3af;
    }}
    .topbar-right {{
      display:flex;
      align-items:center;
      gap:8px;
      font-size:11px;
      color:#9ca3af;
    }}
    .topbar-right a {{
      text-decoration:none;
      color:#9ca3af;
      padding:3px 9px;
      border-radius:999px;
      border:1px solid #374151;
    }}
    .topbar-right a:hover {{
      border-color:#2563eb;
      color:#e5e7eb;
    }}
    .container-narrow {{
      max-width:720px;
      margin:32px auto;
    }}
    .dropzone {{
      border-radius:18px;
      border:2px dashed #374151;
      background:#020617;
      padding:32px 20px;
      text-align:center;
      cursor:pointer;
      box-shadow:0 18px 45px rgba(15,23,42,.9);
    }}
    .dropzone:hover {{
      border-color:#2563eb;
      background:#02081f;
    }}
    .big-icon {{
      font-size:36px;
      margin-bottom:8px;
      color:#60a5fa;
    }}
    #file-name {{
      margin-top:8px;
      font-size:13px;
      color:#93c5fd;
    }}
    #status {{
      margin-top:10px;
      font-size:13px;
      color:#9ca3af;
    }}
    input[type=file] {{
      display:none;
    }}
    .watermark-bar {{
      border-top:1px solid #1f2937;
      padding:10px 0;
      font-size:11px;
      color:#6b7280;
      text-align:center;
    }}
  </style>
</head>
<body>
<div class="topbar">
  <div class="topbar-left">
    <div class="logo-circle">
      <i class="bi bi-filetype-docx"></i>
    </div>
    <div class="d-flex flex-column lh-1">
      <span class="brand-label">DOCVERSE STUDIO</span>
      <span class="brand-sub">Word → PDF · {now}</span>
    </div>
  </div>
  <div class="topbar-right">
    <span class="d-none d-md-inline">{email}</span>
    <a href="{url_for('tools')}"><i class="bi bi-grid-3x3-gap-fill me-1"></i>Tools</a>
    <a href="{url_for('welcome')}"><i class="bi bi-stars me-1"></i>Universe</a>
    <a href="{url_for('logout')}"><i class="bi bi-box-arrow-right me-1"></i>Logout</a>
  </div>
</div>

<div class="container container-narrow">
  <h3 class="mb-2">Word → PDF</h3>
  <p class="text-secondary small mb-3">Drop your .docx assignment or report and get a clean, share‑ready PDF.</p>

  <form id="docx-upload-form" method="post" action="{url_for('docx_to_pdf_convert')}" enctype="multipart/form-data">
    <label class="dropzone w-100" id="dropzone">
      <input type="file" name="docx_file" id="docx-file" accept=".docx">
      <div class="big-icon"><i class="bi bi-filetype-docx"></i></div>
      <div class="fw-semibold mb-1">Drop DOCX here or click to browse</div>
      <div class="small text-secondary">We keep your file only for conversion. No permanent storage.</div>
      <div id="file-name"></div>
    </label>
    <div class="text-center mt-3">
      <button type="submit" class="btn btn-primary rounded-pill px-4">
        <i class="bi bi-filetype-pdf me-1"></i> Convert to PDF
      </button>
    </div>
    <div id="status" class="text-center"></div>
  </form>
</div>

<div class="watermark-bar">
  {watermark}
</div>

<script>
const dz = document.getElementById("dropzone");
const input = document.getElementById("docx-file");
const nameEl = document.getElementById("file-name");
const statusEl = document.getElementById("status");
const form = document.getElementById("docx-upload-form");

if (dz && input) {{
  dz.addEventListener("click", () => input.click());
  input.addEventListener("change", () => {{
    if (input.files.length > 0) {{
      nameEl.textContent = input.files[0].name;
    }} else {{
      nameEl.textContent = "";
    }}
  }});
  dz.addEventListener("dragover", e => {{
    e.preventDefault();
    dz.style.borderColor = "#2563eb";
  }});
  dz.addEventListener("dragleave", e => {{
    e.preventDefault();
    dz.style.borderColor = "#374151";
  }});
  dz.addEventListener("drop", e => {{
    e.preventDefault();
    dz.style.borderColor = "#374151";
    if (e.dataTransfer.files && e.dataTransfer.files.length > 0) {{
      const file = e.dataTransfer.files[0];
      if (file.name.toLowerCase().endsWith(".docx")) {{
        input.files = e.dataTransfer.files;
        nameEl.textContent = file.name;
      }} else {{
        alert("Please drop a .docx file.");
      }}
    }}
  }});
}}

if (form) {{
  form.addEventListener("submit", () => {{
    statusEl.textContent = "Converting… this may take a few seconds.";
  }});
}}
</script>
</body>
</html>
"""


@app.route("/tools/docx-to-pdf", methods=["POST"])
@login_required
def docx_to_pdf_convert():
    file = request.files.get("docx_file")
    if not file or file.filename == "":
        return "No file uploaded", 400
    if not file.filename.lower().endswith(".docx"):
        return "Only DOCX files are supported", 400


    docx_bytes = file.read()
    pdf_bytes = convert_docx_to_pdf_bytes(docx_bytes)  # external API [web:173][web:178]


    download_name = os.path.splitext(file.filename)[0] + ".pdf"
    return send_file(
        io.BytesIO(pdf_bytes),
        as_attachment=True,
        download_name=download_name,
        mimetype="application/pdf",
    )



# ---------- MERGE PDF ----------


@app.route("/tools/merge", methods=["GET"])
@login_required
def merge_pdf_page():
    now = datetime.now().strftime("%Y-%m-%d %H:%M")
    email = session.get("email", "")
    return f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8">
  <title>Merge PDFs • Docverse Studio</title>
  <link href="https://cdn.jsdelivr.net/npm/bootstrap@5.3.3/dist/css/bootstrap.min.css" rel="stylesheet">
  <link rel="stylesheet" href="https://cdn.jsdelivr.net/npm/bootstrap-icons@1.11.3/font/bootstrap-icons.css">
  <link rel="icon" href="/static/img/saturn-favicon.png" type="image/png">
  <style>
    body {{ background:#020617;color:#e5e7eb;font-family:system-ui,-apple-system,BlinkMacSystemFont,"Segoe UI",sans-serif; }}
    .topbar {{
      height:48px;
      display:flex;
      align-items:center;
      justify-content:space-between;
      padding:0 16px;
      border-bottom:1px solid #1f2937;
      background:#020617;
    }}
    .topbar-left {{
      display:flex;
      align-items:center;
      gap:8px;
      font-size:13px;
    }}
    .logo-circle {{
      width:26px;
      height:26px;
      border-radius:999px;
      display:flex;
      align-items:center;
      justify-content:center;
      background:radial-gradient(circle at 30% 20%, #6366f1, #8b5cf6);
      box-shadow:0 0 12px rgba(129,140,248,0.5);
      font-size:14px;
    }}
    .brand-label {{
      text-transform:uppercase;
      letter-spacing:.1em;
      font-weight:600;
      font-size:11px;
      color:#e5e7eb;
    }}
    .topbar-right {{
      display:flex;
      align-items:center;
      gap:8px;
      font-size:11px;
      color:#9ca3af;
    }}
    .topbar-right a {{
      text-decoration:none;
      color:#9ca3af;
      padding:3px 9px;
      border-radius:999px;
      border:1px solid #374151;
    }}
    .topbar-right a:hover {{
      border-color:#2563eb;
      color:#e5e7eb;
    }}
    .container-narrow {{ max-width:720px;margin:32px auto; }}
  </style>
</head>
<body>
<div class="topbar">
  <div class="topbar-left">
    <div class="logo-circle">
      <i class="bi bi-layers"></i>
    </div>
    <div class="d-flex flex-column lh-1">
      <span class="brand-label">DOCVERSE STUDIO</span>
      <span style="font-size:10px;color:#9ca3af;">Merge PDFs</span>
    </div>
  </div>
  <div class="topbar-right">
    <span class="d-none d-md-inline">{email}</span>
    <a href="{url_for('tools')}"><i class="bi bi-grid-3x3-gap-fill me-1"></i>Tools</a>
    <a href="{url_for('welcome')}"><i class="bi bi-stars me-1"></i>Universe</a>
    <a href="{url_for('logout')}"><i class="bi bi-box-arrow-right me-1"></i>Logout</a>
  </div>
</div>

<div class="container container-narrow">
  <h3 class="mb-1">Merge PDFs</h3>
  <p class="text-secondary small mb-3">
    Select multiple PDFs and merge them into a single file.
  </p>
  <form method="post" action="{url_for('merge_pdf_convert')}" enctype="multipart/form-data">
    <label class="form-label small mb-1"><i class="bi bi-files me-1"></i>Select PDFs</label>
    <input class="form-control form-control-sm mb-2" type="file" name="pdf_files" accept="application/pdf" multiple required>
    <button class="btn btn-primary btn-sm mt-1" type="submit">
      <i class="bi bi-layers me-1"></i>Merge & Download
    </button>
  </form>
</div>
</body>
</html>
"""

@app.route("/tools/merge", methods=["POST"])
@login_required
def merge_pdf_convert():
    files = request.files.getlist("pdf_files")
    if not files:
        return "No files uploaded", 400
    merged_bytes = merge_pdfs_streams(files)
    return send_file(
        io.BytesIO(merged_bytes),
        as_attachment=True,
        download_name="merged.pdf",
        mimetype="application/pdf",
    )




# ---------- SPLIT / EXTRACT PDF ----------


@app.route("/tools/split", methods=["GET"])
@login_required
def split_pdf_page():
    now = datetime.now().strftime("%Y-%m-%d %H:%M")
    email = session.get("email", "")
    return f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8">
  <title>Split / Extract • Docverse Studio</title>
  <link href="https://cdn.jsdelivr.net/npm/bootstrap@5.3.3/dist/css/bootstrap.min.css" rel="stylesheet">
  <link rel="stylesheet" href="https://cdn.jsdelivr.net/npm/bootstrap-icons@1.11.3/font/bootstrap-icons.css">
  <link rel="icon" href="/static/img/saturn-favicon.png" type="image/png">
  <style>
    body {{ background:#020617;color:#e5e7eb;font-family:system-ui,-apple-system,BlinkMacSystemFont,"Segoe UI",sans-serif; }}
    .topbar {{
      height:48px;
      display:flex;
      align-items:center;
      justify-content:space-between;
      padding:0 16px;
      border-bottom:1px solid #1f2937;
      background:#020617;
    }}
    .topbar-left {{
      display:flex;
      align-items:center;
      gap:8px;
      font-size:13px;
    }}
    .logo-circle {{
      width:26px;
      height:26px;
      border-radius:999px;
      display:flex;
      align-items:center;
      justify-content:center;
      background:radial-gradient(circle at 30% 20%, #f97316, #22c55e);
      box-shadow:0 0 12px rgba(248,150,30,0.5);
      font-size:14px;
    }}
    .brand-label {{
      text-transform:uppercase;
      letter-spacing:.1em;
      font-weight:600;
      font-size:11px;
      color:#e5e7eb;
    }}
    .topbar-right {{
      display:flex;
      align-items:center;
      gap:8px;
      font-size:11px;
      color:#9ca3af;
    }}
    .topbar-right a {{
      text-decoration:none;
      color:#9ca3af;
      padding:3px 9px;
      border-radius:999px;
      border:1px solid #374151;
    }}
    .topbar-right a:hover {{
      border-color:#2563eb;
      color:#e5e7eb;
    }}
    .container-narrow {{ max-width:720px;margin:32px auto; }}
  </style>
</head>
<body>
<div class="topbar">
  <div class="topbar-left">
    <div class="logo-circle">
      <i class="bi bi-scissors"></i>
    </div>
    <div class="d-flex flex-column lh-1">
      <span class="brand-label">DOCVERSE STUDIO</span>
      <span style="font-size:10px;color:#9ca3af;">Split / Extract</span>
    </div>
  </div>
  <div class="topbar-right">
    <span class="d-none d-md-inline">{email}</span>
    <a href="{url_for('tools')}"><i class="bi bi-grid-3x3-gap-fill me-1"></i>Tools</a>
    <a href="{url_for('welcome')}"><i class="bi bi-stars me-1"></i>Universe</a>
    <a href="{url_for('logout')}"><i class="bi bi-box-arrow-right me-1"></i>Logout</a>
  </div>
</div>

<div class="container container-narrow">
  <h3 class="mb-1">Split / Extract pages</h3>
  <p class="text-secondary small mb-3">
    Upload a PDF and choose start and end page (1-based).
  </p>
  <form method="post" action="{url_for('split_pdf_convert')}" enctype="multipart/form-data">
    <div class="mb-2">
      <label class="form-label small mb-1"><i class="bi bi-filetype-pdf me-1"></i>Select PDF</label>
      <input class="form-control form-control-sm" type="file" name="pdf_file" accept="application/pdf" required>
    </div>
    <div class="row g-2 mb-2">
      <div class="col">
        <label class="form-label small mb-1"><i class="bi bi-arrow-right-circle me-1"></i>Start page</label>
        <input class="form-control form-control-sm" type="number" name="start" placeholder="Start page" min="1" required>
      </div>
      <div class="col">
        <label class="form-label small mb-1"><i class="bi bi-arrow-left-circle me-1"></i>End page</label>
        <input class="form-control form-control-sm" type="number" name="end" placeholder="End page" min="1" required>
      </div>
    </div>
    <button class="btn btn-primary btn-sm mt-1" type="submit">
      <i class="bi bi-download me-1"></i>Extract & Download
    </button>
  </form>
</div>
</body>
</html>
"""

@app.route("/tools/split", methods=["POST"])
@login_required
def split_pdf_convert():
    file = request.files.get("pdf_file")
    if not file or file.filename == "":
        return "No file uploaded", 400
    if not file.filename.lower().endswith(".pdf"):
        return "Only PDF files are supported", 400
    try:
        start = int(request.form.get("start", "1")) - 1
        end = int(request.form.get("end", "1")) - 1
    except ValueError:
        return "Invalid page numbers", 400

    pdf_bytes = file.read()
    out_bytes = split_pdf_pages(pdf_bytes, start, end)
    return send_file(
        io.BytesIO(out_bytes),
        as_attachment=True,
        download_name="extracted.pdf",
        mimetype="application/pdf",
    )


# ---------- COMPRESS PDF ----------

@app.route("/tools/compress", methods=["GET"])
@login_required
def compress_pdf_page():
    email = session.get("email", "")
    return f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8">
  <title>Compress PDF • Docverse Studio</title>
  <link href="https://cdn.jsdelivr.net/npm/bootstrap@5.3.3/dist/css/bootstrap.min.css" rel="stylesheet">
  <link rel="stylesheet" href="https://cdn.jsdelivr.net/npm/bootstrap-icons@1.11.3/font/bootstrap-icons.css">
 <link rel="icon" href="/static/img/saturn-favicon.png" type="image/png">

   <style>
    body {{ background:#020617;color:#e5e7eb;font-family:system-ui,-apple-system,BlinkMacSystemFont,"Segoe UI",sans-serif; }}
    .topbar {{
      height:48px;
      display:flex;
      align-items:center;
      justify-content:space-between;
      padding:0 16px;
      border-bottom:1px solid #1f2937;
      background:#020617;
    }}
    .topbar-left {{
      display:flex;
      align-items:center;
      gap:8px;
      font-size:13px;
    }}
    .logo-circle {{
      width:26px;
      height:26px;
      border-radius:999px;
      display:flex;
      align-items:center;
      justify-content:center;
      background:radial-gradient(circle at 30% 20%, #38bdf8, #0ea5e9);
      box-shadow:0 0 12px rgba(56,189,248,0.5);
      font-size:14px;
    }}
    .brand-label {{
      text-transform:uppercase;
      letter-spacing:.1em;
      font-weight:600;
      font-size:11px;
      color:#e5e7eb;
    }}
    .topbar-right {{
      display:flex;
      align-items:center;
      gap:8px;
      font-size:11px;
      color:#9ca3af;
    }}
    .topbar-right a {{
      text-decoration:none;
      color:#9ca3af;
      padding:3px 9px;
      border-radius:999px;
      border:1px solid #374151;
    }}
    .topbar-right a:hover {{
      border-color:#2563eb;
      color:#e5e7eb;
    }}
    .container-narrow {{ max-width:720px;margin:32px auto; }}
  </style>
</head>
<body>
<div class="topbar">
  <div class="topbar-left">
    <div class="logo-circle">
      <i class="bi bi-arrow-down-circle"></i>
    </div>
    <div class="d-flex flex-column lh-1">
      <span class="brand-label">DOCVERSE STUDIO</span>
      <span style="font-size:10px;color:#9ca3af;">Compress PDF</span>
    </div>
  </div>
  <div class="topbar-right">
    <span class="d-none d-md-inline">{email}</span>
    <a href="{url_for('tools')}"><i class="bi bi-grid-3x3-gap-fill me-1"></i>Tools</a>
    <a href="{url_for('welcome')}"><i class="bi bi-stars me-1"></i>Universe</a>
    <a href="{url_for('logout')}"><i class="bi bi-box-arrow-right me-1"></i>Logout</a>
  </div>
</div>

<div class="container container-narrow">
  <h3 class="mb-1">Compress PDF (basic)</h3>
  <p class="text-secondary small mb-3">
    Rewrites the PDF and may reduce size. For heavy compression, use dedicated tools.
  </p>
  <form method="post" action="/tools/compress" enctype="multipart/form-data">
    <div class="mb-2">
      <label class="form-label small mb-1"><i class="bi bi-filetype-pdf me-1"></i>Select PDF</label>
      <input class="form-control form-control-sm" type="file" name="pdf_file" accept="application/pdf" required>
    </div>
    <button class="btn btn-primary btn-sm mt-1" type="submit">
      <i class="bi bi-arrow-down-circle me-1"></i>Compress & Download
    </button>
  </form>
</div>
</body>
</html>
"""

@app.route("/tools/compress", methods=["POST"])
@login_required
def compress_pdf_convert():
    file = request.files.get("pdf_file")
    if not file or file.filename == "":
        return "No file uploaded", 400
    if not file.filename.lower().endswith(".pdf"):
        return "Only PDF files are supported", 400
    pdf_bytes = file.read()
    out_bytes = compress_pdf_basic(pdf_bytes)
    return send_file(
        io.BytesIO(out_bytes),
        as_attachment=True,
        download_name="compressed.pdf",
        mimetype="application/pdf",
    )



# ---------- PROTECT PDF ----------

@app.route("/tools/protect", methods=["GET"])
@login_required
def protect_pdf_page():
    email = session.get("email", "")
    return f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8">
  <title>Protect PDF • Docverse Studio</title>
  <link href="https://cdn.jsdelivr.net/npm/bootstrap@5.3.3/dist/css/bootstrap.min.css" rel="stylesheet">
  <link rel="stylesheet" href="https://cdn.jsdelivr.net/npm/bootstrap-icons@1.11.3/font/bootstrap-icons.css">
  <link rel="icon" href="/static/img/saturn-favicon.png" type="image/png">

  <style>
    body {{ background:#020617;color:#e5e7eb;font-family:system-ui,-apple-system,BlinkMacSystemFont,"Segoe UI",sans-serif; }}
    .topbar {{
      height:48px;
      display:flex;
      align-items:center;
      justify-content:space-between;
      padding:0 16px;
      border-bottom:1px solid #1f2937;
      background:#020617;
    }}
    .topbar-left {{
      display:flex;
      align-items:center;
      gap:8px;
      font-size:13px;
    }}
    .logo-circle {{
      width:26px;
      height:26px;
      border-radius:999px;
      display:flex;
      align-items:center;
      justify-content:center;
      background:radial-gradient(circle at 30% 20%, #22c55e, #4ade80);
      box-shadow:0 0 12px rgba(34,197,94,0.5);
      font-size:14px;
    }}
    .brand-label {{
      text-transform:uppercase;
      letter-spacing:.1em;
      font-weight:600;
      font-size:11px;
      color:#e5e7eb;
    }}
    .topbar-right {{
      display:flex;
      align-items:center;
      gap:8px;
      font-size:11px;
      color:#9ca3af;
    }}
    .topbar-right a {{
      text-decoration:none;
      color:#9ca3af;
      padding:3px 9px;
      border-radius:999px;
      border:1px solid #374151;
    }}
    .topbar-right a:hover {{
      border-color:#2563eb;
      color:#e5e7eb;
    }}
    .container-narrow {{ max-width:720px;margin:32px auto; }}
  </style>
</head>
<body>
<div class="topbar">
  <div class="topbar-left">
    <div class="logo-circle">
      <i class="bi bi-shield-lock"></i>
    </div>
    <div class="d-flex flex-column lh-1">
      <span class="brand-label">DOCVERSE STUDIO</span>
      <span style="font-size:10px;color:#9ca3af;">Protect PDF</span>
    </div>
  </div>
  <div class="topbar-right">
    <span class="d-none d-md-inline">{email}</span>
    <a href="{url_for('tools')}"><i class="bi bi-grid-3x3-gap-fill me-1"></i>Tools</a>
    <a href="{url_for('welcome')}"><i class="bi bi-stars me-1"></i>Universe</a>
    <a href="{url_for('logout')}"><i class="bi bi-box-arrow-right me-1"></i>Logout</a>
  </div>
</div>

<div class="container container-narrow">
  <h3 class="mb-1">Protect PDF with password</h3>
  <p class="text-secondary small mb-3">
    Encrypt your PDF with a password.
  </p>
  <form method="post" action="/tools/protect" enctype="multipart/form-data">
    <div class="mb-2">
      <label class="form-label small mb-1"><i class="bi bi-filetype-pdf me-1"></i>Select PDF</label>
      <input class="form-control form-control-sm" type="file" name="pdf_file" accept="application/pdf" required>
    </div>
    <div class="mb-2">
      <label class="form-label small mb-1"><i class="bi bi-shield-lock me-1"></i>Password</label>
      <input class="form-control form-control-sm" type="password" name="password" placeholder="Password" required>
    </div>
    <button class="btn btn-primary btn-sm mt-1" type="submit">
      <i class="bi bi-lock me-1"></i>Protect & Download
    </button>
  </form>
</div>
</body>
</html>
"""

@app.route("/tools/protect", methods=["POST"])
@login_required
def protect_pdf_convert():
    file = request.files.get("pdf_file")
    password = request.form.get("password", "")
    if not file or file.filename == "":
        return "No file uploaded", 400
    if not file.filename.lower().endswith(".pdf"):
        return "Only PDF files are supported", 400
    if not password:
        return "Password required", 400
    pdf_bytes = file.read()
    out_bytes = protect_pdf(pdf_bytes, password)
    return send_file(
        io.BytesIO(out_bytes),
        as_attachment=True,
        download_name="protected.pdf",
        mimetype="application/pdf",
    )



# ---------- UNLOCK PDF ----------

@app.route("/tools/unlock", methods=["GET"])
@login_required
def unlock_pdf_page():
    email = session.get("email", "")
    return f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8">
  <title>Unlock PDF • Docverse Studio</title>
  <link href="https://cdn.jsdelivr.net/npm/bootstrap@5.3.3/dist/css/bootstrap.min.css" rel="stylesheet">
  <link rel="stylesheet" href="https://cdn.jsdelivr.net/npm/bootstrap-icons@1.11.3/font/bootstrap-icons.css">
  <link rel="icon" href="/static/img/saturn-favicon.png" type="image/png">

  <style>
    body {{ background:#020617;color:#e5e7eb;font-family:system-ui,-apple-system,BlinkMacSystemFont,"Segoe UI",sans-serif; }}
    .topbar {{
      height:48px;
      display:flex;
      align-items:center;
      justify-content:space-between;
      padding:0 16px;
      border-bottom:1px solid #1f2937;
      background:#020617;
    }}
    .topbar-left {{
      display:flex;
      align-items:center;
      gap:8px;
      font-size:13px;
    }}
    .logo-circle {{
      width:26px;
      height:26px;
      border-radius:999px;
      display:flex;
      align-items:center;
      justify-content:center;
      background:radial-gradient(circle at 30% 20%, #f97316, #fb7185);
      box-shadow:0 0 12px rgba(248,113,113,0.5);
      font-size:14px;
    }}
    .brand-label {{
      text-transform:uppercase;
      letter-spacing:.1em;
      font-weight:600;
      font-size:11px;
      color:#e5e7eb;
    }}
    .topbar-right {{
      display:flex;
      align-items:center;
      gap:8px;
      font-size:11px;
      color:#9ca3af;
    }}
    .topbar-right a {{
      text-decoration:none;
      color:#9ca3af;
      padding:3px 9px;
      border-radius:999px;
      border:1px solid #374151;
    }}
    .topbar-right a:hover {{
      border-color:#2563eb;
      color:#e5e7eb;
    }}
    .container-narrow {{ max-width:720px;margin:32px auto; }}
  </style>
</head>
<body>
<div class="topbar">
  <div class="topbar-left">
    <div class="logo-circle">
      <i class="bi bi-unlock"></i>
    </div>
    <div class="d-flex flex-column lh-1">
      <span class="brand-label">DOCVERSE STUDIO</span>
      <span style="font-size:10px;color:#9ca3af;">Unlock PDF</span>
    </div>
  </div>
  <div class="topbar-right">
    <span class="d-none d-md-inline">{email}</span>
    <a href="{url_for('tools')}"><i class="bi bi-grid-3x3-gap-fill me-1"></i>Tools</a>
    <a href="{url_for('welcome')}"><i class="bi bi-stars me-1"></i>Universe</a>
    <a href="{url_for('logout')}"><i class="bi bi-box-arrow-right me-1"></i>Logout</a>
  </div>
</div>

<div class="container container-narrow">
  <h3 class="mb-1">Unlock PDF</h3>
  <p class="text-secondary small mb-3">
    Remove password from a PDF when you already know it.
  </p>
  <form method="post" action="/tools/unlock" enctype="multipart/form-data">
    <div class="mb-2">
      <label class="form-label small mb-1"><i class="bi bi-filetype-pdf me-1"></i>Select locked PDF</label>
      <input class="form-control form-control-sm" type="file" name="pdf_file" accept="application/pdf" required>
    </div>
    <div class="mb-2">
      <label class="form-label small mb-1"><i class="bi bi-key me-1"></i>Existing password</label>
      <input class="form-control form-control-sm" type="password" name="password" placeholder="Existing password" required>
    </div>
    <button class="btn btn-primary btn-sm mt-1" type="submit">
      <i class="bi bi-unlock me-1"></i>Unlock & Download
    </button>
  </form>
</div>
</body>
</html>
"""


@app.route("/tools/unlock", methods=["POST"])
@login_required
def unlock_pdf_convert():
    file = request.files.get("pdf_file")
    password = request.form.get("password", "")
    if not file or file.filename == "":
        return "No file uploaded", 400
    if not file.filename.lower().endswith(".pdf"):
        return "Only PDF files are supported", 400
    if not password:
        return "Password required", 400
    pdf_bytes = file.read()
    out_bytes = unlock_pdf(pdf_bytes, password)
    return send_file(
        io.BytesIO(out_bytes),
        as_attachment=True,
        download_name="unlocked.pdf",
        mimetype="application/pdf",
    )


# ---------- REORDER PDF ----------

@app.route("/tools/reorder", methods=["GET"])
@login_required
def reorder_pdf_page():
    email = session.get("email", "")
    return f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8">
  <title>Reorder pages • Docverse Studio</title>
  <link href="https://cdn.jsdelivr.net/npm/bootstrap@5.3.3/dist/css/bootstrap.min.css" rel="stylesheet">
  <link rel="stylesheet" href="https://cdn.jsdelivr.net/npm/bootstrap-icons@1.11.3/font/bootstrap-icons.css">
  <link rel="icon" href="/static/img/saturn-favicon.png" type="image/png">

  <style>
    body {{ background:#020617;color:#e5e7eb;font-family:system-ui,-apple-system,BlinkMacSystemFont,"Segoe UI",sans-serif; }}
    .topbar {{
      height:48px;
      display:flex;
      align-items:center;
      justify-content:space-between;
      padding:0 16px;
      border-bottom:1px solid #1f2937;
      background:#020617;
    }}
    .topbar-left {{
      display:flex;
      align-items:center;
      gap:8px;
      font-size:13px;
    }}
    .logo-circle {{
      width:26px;
      height:26px;
      border-radius:999px;
      display:flex;
      align-items:center;
      justify-content:center;
      background:radial-gradient(circle at 30% 20%, #38bdf8, #4f46e5);
      box-shadow:0 0 12px rgba(56,189,248,0.5);
      font-size:14px;
    }}
    .brand-label {{
      text-transform:uppercase;
      letter-spacing:.1em;
      font-weight:600;
      font-size:11px;
      color:#e5e7eb;
    }}
    .topbar-right {{
      display:flex;
      align-items:center;
      gap:8px;
      font-size:11px;
      color:#9ca3af;
    }}
    .topbar-right a {{
      text-decoration:none;
      color:#9ca3af;
      padding:3px 9px;
      border-radius:999px;
      border:1px solid #374151;
    }}
    .topbar-right a:hover {{
      border-color:#2563eb;
      color:#e5e7eb;
    }}
    .container-narrow {{ max-width:720px;margin:32px auto; }}
  </style>
</head>
<body>
<div class="topbar">
  <div class="topbar-left">
    <div class="logo-circle">
      <i class="bi bi-layers-half"></i>
    </div>
    <div class="d-flex flex-column lh-1">
      <span class="brand-label">DOCVERSE STUDIO</span>
      <span style="font-size:10px;color:#9ca3af;">Reorder PDF pages</span>
    </div>
  </div>
  <div class="topbar-right">
    <span class="d-none d-md-inline">{email}</span>
    <a href="{url_for('tools')}"><i class="bi bi-grid-3x3-gap-fill me-1"></i>Tools</a>
    <a href="{url_for('welcome')}"><i class="bi bi-stars me-1"></i>Universe</a>
    <a href="{url_for('logout')}"><i class="bi bi-box-arrow-right me-1"></i>Logout</a>
  </div>
</div>

<div class="container container-narrow">
  <h3 class="mb-1">Reorder PDF pages</h3>
  <p class="text-secondary small mb-3">
    Enter new order as comma‑separated page numbers (1‑based), for example: 2,1,3,4.
  </p>
  <form method="post" action="/tools/reorder" enctype="multipart/form-data">
    <div class="mb-2">
      <label class="form-label small mb-1"><i class="bi bi-filetype-pdf me-1"></i>Select PDF</label>
      <input class="form-control form-control-sm" type="file" name="pdf_file" accept="application/pdf" required>
    </div>
    <div class="mb-2">
      <label class="form-label small mb-1"><i class="bi bi-arrows-move me-1"></i>New order</label>
      <input class="form-control form-control-sm" type="text" name="order" placeholder="New order e.g. 2,1,3">
    </div>
    <button class="btn btn-primary btn-sm mt-1" type="submit">
      <i class="bi bi-download me-1"></i>Reorder & Download
    </button>
  </form>
</div>
</body>
</html>
"""

@app.route("/tools/reorder", methods=["POST"])
@login_required
def reorder_pdf_convert():
    file = request.files.get("pdf_file")
    order_str = request.form.get("order", "").strip()
    if not file or file.filename == "":
        return "No file uploaded", 400
    if not file.filename.lower().endswith(".pdf"):
        return "Only PDF files are supported", 400
    if not order_str:
        return "Order is required", 400
    try:
        indices_1based = [int(x.strip()) for x in order_str.split(",") if x.strip()]
        new_order = [i - 1 for i in indices_1based]
    except ValueError:
        return "Invalid order format", 400
    pdf_bytes = file.read()
    out_bytes = reorder_pdf_pages(pdf_bytes, new_order)
    return send_file(
        io.BytesIO(out_bytes),
        as_attachment=True,
        download_name="reordered.pdf",
        mimetype="application/pdf",
    )



if __name__ == "__main__":
    import os
    port = int(os.environ.get("PORT", 5000))
    app.run(host="0.0.0.0", port=port, debug=False)
