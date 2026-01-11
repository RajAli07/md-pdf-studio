import smtplib
import secrets
import hashlib
from email.mime.text import MIMEText
from email.mime.multipart import MIMEMultipart
import os
from dotenv import load_dotenv

load_dotenv()

MAIL_USERNAME = os.getenv("MAIL_USERNAME", "")
MAIL_PASSWORD = os.getenv("MAIL_PASSWORD", "")

def hash_password(password: str) -> str:
    return hashlib.sha256(password.encode("utf-8")).hexdigest()

def generate_otp():
    return str(secrets.randbelow(900000) + 100000)

def send_otp_email(email, otp):
    try:
        server = smtplib.SMTP("smtp.gmail.com", 587)
        server.starttls()
        server.login(MAIL_USERNAME, MAIL_PASSWORD)
        
        msg = MIMEMultipart()
        msg["From"] = MAIL_USERNAME
        msg["To"] = email
        msg["Subject"] = "Docverse Studio - OTP Verification"
        
        body = f"""<html><body style="font-family: system-ui; background: #020617; color: #e5e7eb; padding: 20px;"><div style="max-width: 400px; margin: 0 auto; background: #111827; border-radius: 12px; padding: 24px; border: 1px solid #1f2937;"><h2 style="color: #60a5fa; margin: 0 0 12px;">Verify Your Email</h2><p style="color: #9ca3af; font-size: 14px; margin: 0 0 16px;">Your OTP is valid for 10 minutes:</p><div style="background: #2563eb; padding: 16px; border-radius: 8px; text-align: center; margin: 16px 0;"><span style="font-size: 32px; font-weight: bold; letter-spacing: 4px; color: white;">{otp}</span></div><p style="color: #6b7280; font-size: 12px; margin: 16px 0 0;">If you didn't request this, ignore this email.</p></div></body></html>"""
        
        msg.attach(MIMEText(body, "html"))
        server.send_message(msg)
        server.quit()
        print(f"OTP sent to {email}")
        return True
    except Exception as e:
        print(f"Email error: {e}")
        return False

def check_password(password, hashed):
    return hash_password(password) == hashed
