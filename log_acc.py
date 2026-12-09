import requests
import sys
import os
import json
import time
import re
import urllib.parse
import asyncio
from datetime import datetime, timezone, timedelta
import subprocess
import random
import hashlib
import shutil
import importlib.util
import ctypes
import psutil
import threading
import traceback
import tempfile
import socket
import urllib.request
import websockets

from PyQt6.QtWidgets import (QApplication, QWidget, QVBoxLayout, QHBoxLayout, 
                             QPushButton, QTextEdit, QLineEdit, QLabel, QSizePolicy, QMessageBox,
                             QComboBox, QDialog, QCheckBox, QSpinBox, QProgressBar, QTabWidget, QGroupBox)
from PyQt6.QtCore import Qt, QThread, pyqtSignal, QTimer
from PyQt6.QtGui import QTextCursor

from playwright.async_api import async_playwright   
import inspect
import playwright
import playwright._impl._driver as pw_driver

def patch_playwright_driver():
    """Vá lỗi Playwright không tìm thấy node.exe khi chạy trong file EXE (PyInstaller)"""
    original_compute = pw_driver.compute_driver_executable

    def custom_compute():
        candidates = []
        # 1. Thư mục tạm giải nén của PyInstaller
        meipass = getattr(sys, "_MEIPASS", None)
        if meipass:
            candidates.append(os.path.join(meipass, "playwright", "driver"))
            candidates.append(os.path.join(meipass, "driver"))
            candidates.append(meipass)

        # 2. Thư mục chứa file exe / script
        exe_dir = os.path.dirname(os.path.abspath(sys.executable))
        candidates.append(os.path.join(exe_dir, "playwright", "driver"))
        candidates.append(os.path.join(exe_dir, "driver"))
        candidates.append(exe_dir)

        # 3. Thư mục playwright gốc
        try:
            p_file = inspect.getfile(playwright)
            clean_dir = os.path.dirname(p_file)
            if "base_library.zip" in clean_dir:
                clean_dir = clean_dir.replace("base_library.zip", "").rstrip("/\\")
            candidates.append(os.path.join(clean_dir, "driver"))
        except Exception:
            pass

        # 4. Thư mục site-packages python trên máy người dùng
        user_profile = os.environ.get("USERPROFILE", "")
        if user_profile:
            candidates.append(os.path.join(user_profile, r"AppData\Local\Programs\Python\Python313\Lib\site-packages\playwright\driver"))
            candidates.append(os.path.join(user_profile, r"AppData\Local\Programs\Python\Python312\Lib\site-packages\playwright\driver"))
            candidates.append(os.path.join(user_profile, r"AppData\Local\Programs\Python\Python311\Lib\site-packages\playwright\driver"))

        for c in candidates:
            node = os.path.join(c, "node.exe")
            cli = os.path.join(c, "package", "cli.js")
            if os.path.isfile(node) and os.path.isfile(cli):
                return (node, cli)

        return original_compute()

    pw_driver.compute_driver_executable = custom_compute

try:
    patch_playwright_driver()
except Exception:
    pass

# Cấu hình mã hóa UTF-8 cho console trên Windows để tránh lỗi UnicodeEncodeError
if sys.platform == "win32":
    try:
        if sys.stdout and hasattr(sys.stdout, "reconfigure"):
            sys.stdout.reconfigure(encoding="utf-8")
        if sys.stderr and hasattr(sys.stderr, "reconfigure"):
            sys.stderr.reconfigure(encoding="utf-8")
    except Exception:
        pass

def safe_print(msg):
    try:
        print(msg)
    except Exception:
        try:
            print(msg.encode("ascii", errors="replace").decode("ascii"))
        except Exception:
            pass

def global_exception_handler(exctype, value, tb):
    err = "".join(traceback.format_exception(exctype, value, tb))
    safe_print(f"⚠️ Đã chặn crash giao diện: {err}")

sys.excepthook = global_exception_handler

# --- CẤU HÌNH PHIÊN BẢN & TỰ ĐỘNG CẬP NHẬT TỪ GITHUB ---
APP_VERSION = "1.8.5"
GITHUB_REPO_OWNER = "DungAnh1301"
GITHUB_REPO_NAME = "logacc"
GITHUB_FILE_PATH = "logacc.py"

def check_auto_update(silent=False, parent_widget=None):
    """
    Tự động kiểm tra bản cập nhật mới nhất từ GitHub.
    - Chạy dạng EXE: Tải bản cập nhật về logacc_engine.py cùng thư mục exe và nạp tự động.
    - Chạy dạng Script: Cập nhật đè file script hiện tại.
    Bypass triệt để cache của GitHub bằng Commit SHA.
    """
    try:
        if "--no-update" in sys.argv:
            return False

        is_frozen = getattr(sys, "frozen", False)
        if is_frozen:
            exe_dir = os.path.dirname(os.path.abspath(sys.executable))
            target_file = os.path.join(exe_dir, "logacc_engine.py")
        else:
            target_file = os.path.abspath(__file__)
            # Kiểm tra nếu đang trong repo git phát triển có uncommitted changes thì không ghi đè
            git_dir = os.path.join(os.path.dirname(target_file), ".git")
            if os.path.exists(git_dir):
                try:
                    res = subprocess.run(
                        ["git", "status", "--porcelain", os.path.basename(target_file)],
                        cwd=os.path.dirname(target_file),
                        capture_output=True, text=True, timeout=2
                    )
                    if res.stdout.strip():
                        msg = "⚠️ Code local đang chỉnh sửa (uncommitted git). Tạm bỏ qua auto-update để bảo vệ code."
                        safe_print(msg)
                        if parent_widget and hasattr(parent_widget, "update_log"):
                            parent_widget.update_log(msg)
                        return False
                except Exception:
                    pass

        if not silent:
            msg = f"🔍 Đang kiểm tra cập nhật từ GitHub ({GITHUB_REPO_OWNER}/{GITHUB_REPO_NAME})..."
            safe_print(msg)
            if parent_widget and hasattr(parent_widget, "update_log"):
                parent_widget.update_log(msg)

        headers = {
            "User-Agent": "logacc-updater",
            "Cache-Control": "no-cache",
            "Pragma": "no-cache"
        }

        # 1. Lấy SHA commit mới nhất từ GitHub API để tránh cache của CDN Fastly/Cloudflare
        latest_sha = None
        try:
            api_url = f"https://api.github.com/repos/{GITHUB_REPO_OWNER}/{GITHUB_REPO_NAME}/commits/main"
            api_resp = requests.get(api_url, headers=headers, timeout=4)
            if api_resp.status_code == 200:
                latest_sha = api_resp.json().get("sha")
        except Exception:
            pass

        # 2. Xây dựng URL tải file: dùng SHA nếu có, ngược lại dùng main với timestamp
        if latest_sha:
            update_url = f"https://raw.githubusercontent.com/{GITHUB_REPO_OWNER}/{GITHUB_REPO_NAME}/{latest_sha}/{GITHUB_FILE_PATH}"
        else:
            update_url = f"https://raw.githubusercontent.com/{GITHUB_REPO_OWNER}/{GITHUB_REPO_NAME}/main/{GITHUB_FILE_PATH}?t={int(time.time())}"

        resp = requests.get(update_url, headers=headers, timeout=6)

        if resp.status_code == 200:
            remote_code = resp.content
            # Kiểm tra sơ bộ tính toàn vẹn của file code tải về
            if len(remote_code) > 2000 and b"MainWindow" in remote_code:
                local_code = b""
                if os.path.isfile(target_file):
                    with open(target_file, "rb") as f:
                        local_code = f.read()

                local_hash = hashlib.sha256(local_code.replace(b'\r\n', b'\n')).hexdigest() if local_code else ""
                remote_hash = hashlib.sha256(remote_code.replace(b'\r\n', b'\n')).hexdigest()

                if local_hash != remote_hash:
                    m_ver = re.search(rb'APP_VERSION\s*=\s*["\']([^"\']+)["\']', remote_code)
                    remote_ver = m_ver.group(1).decode('utf-8', errors='ignore') if m_ver else "mới"
                    m_lver = re.search(rb'APP_VERSION\s*=\s*["\']([^"\']+)["\']', local_code) if local_code else None
                    local_ver = m_lver.group(1).decode('utf-8', errors='ignore') if m_lver else APP_VERSION
                    try:
                        def _ver_tuple(v):
                            return tuple(int(x) for x in re.findall(r'\d+', v))
                        if local_code and _ver_tuple(remote_ver) < _ver_tuple(local_ver):
                            if not silent:
                                msg = f"✅ Đang dùng bản mới hơn trên máy (v{local_ver} > GitHub v{remote_ver})."
                                safe_print(msg)
                                if parent_widget and hasattr(parent_widget, "update_log"):
                                    parent_widget.update_log(msg)
                            return False
                    except Exception:
                        pass
                    msg = f"🚀 Phát hiện phiên bản v{remote_ver} trên GitHub (hiện tại: v{local_ver})! Đang tiến hành cập nhật..."
                    safe_print(msg)
                    if parent_widget and hasattr(parent_widget, "update_log"):
                        parent_widget.update_log(msg)

                    # Tạo bản sao lưu an toàn nếu file cũ đã tồn tại
                    if os.path.isfile(target_file):
                        backup_file = target_file + ".bak"
                        try:
                            shutil.copy2(target_file, backup_file)
                        except Exception:
                            pass

                    # Ghi đè mã nguồn mới
                    with open(target_file, "wb") as f:
                        f.write(remote_code)

                    safe_print("✅ Cập nhật thành công! Đang khởi động lại ứng dụng...")
                    if parent_widget and hasattr(parent_widget, "update_log"):
                        parent_widget.update_log("✅ Đã cập nhật xong! Đang khởi động lại ứng dụng...")

                    # Khởi động lại tiến trình (xóa biến môi trường _MEIPASS/Qt của PyInstaller cũ để tránh lỗi Qt platform plugin)
                    args = [a for a in sys.argv[1:] if a != "--updated"]
                    clean_env = os.environ.copy()
                    for k in ("_MEIPASS2", "_PYI_ARCHIVE_FILE", "_PYI_PARENT_PROCESS_LEVEL", "_PYI_SPLASH_IPC", "QT_QPA_PLATFORM_PLUGIN_PATH", "QT_PLUGIN_PATH", "QML2_IMPORT_PATH"):
                        clean_env.pop(k, None)
                    if is_frozen:
                        subprocess.Popen([sys.executable] + args, env=clean_env)
                    else:
                        subprocess.Popen([sys.executable, target_file] + args, env=clean_env)

                    if parent_widget:
                        QApplication.quit()
                    else:
                        sys.exit(0)
                    return True
                else:
                    if not silent:
                        msg = f"✅ Bạn đang dùng phiên bản mới nhất (v{APP_VERSION})."
                        safe_print(msg)
                        if parent_widget and hasattr(parent_widget, "update_log"):
                            parent_widget.update_log(msg)
            else:
                if not silent:
                    safe_print("⚠️ File tải về từ GitHub không hợp lệ.")
        else:
            if not silent:
                safe_print(f"⚠️ Không thể kết nối GitHub (HTTP {resp.status_code})")
    except Exception as e:
        if not silent:
            safe_print(f"⚠️ Kiểm tra cập nhật thất bại: {e}. Tiếp tục chạy...")
    return False
   

# --- HÀM TỰ ĐỘNG NHẬN DIỆN EMAIL VÀ MẬT KHẨU EMAIL TRONG CHUỖI ĐẦU VÀO ---
def clean_account_string(raw_str):
    """
    Loại bỏ các tiền tố trạng thái hiển thị như ✅ [OK], [OK], ⏳, ✅ ở đầu chuỗi tài khoản.
    """
    if not raw_str:
        return ""
    cleaned = re.sub(r'^[✅⏳\s]*(\[OK\])?\s*', '', str(raw_str)).strip()
    return cleaned

def extract_email_and_password(raw_str):
    """
    Tự động nhận diện tài khoản email và mật khẩu email từ chuỗi phân tách bằng dấu '|'.
    Hỗ trợ cả chuỗi đầy đủ nhiều trường: userid|mk_tiktok|email_hotmail|mk_hotmail|token_cũ|clientId|ngày
    hoặc dạng đơn giản: email|mk
    - Ưu tiên tìm email Microsoft (@hotmail, @outlook, @live, @msn...)
    - Mật khẩu email: nằm ngay ở vị trí tiếp theo sau vị trí của email (parts[i+1]).
    Trả về: (email, password, email_index) hoặc (None, None, -1) nếu không tìm thấy.
    """
    if not raw_str:
        return None, None, -1
        
    raw_str = clean_account_string(raw_str)
    parts = [p.strip() for p in raw_str.split('|') if p.strip()]
    if not parts:
        return None, None, -1
    
    # 1. Ưu tiên tìm email Microsoft (hotmail, outlook, live, msn, windowslive...)
    for idx, part in enumerate(parts):
        lower_part = part.lower()
        if '@' in lower_part:
            domain_part = lower_part.split('@')[-1]
            if any(dom in domain_part for dom in ['hotmail', 'outlook', 'live', 'msn', 'windowslive']):
                email = parts[idx]
                password = parts[idx + 1] if (idx + 1 < len(parts)) else ""
                return email, password, idx

    # 2. Tìm bất kỳ chuỗi email nào có cấu trúc hợp lệ (name@domain.tld)
    email_regex = re.compile(r'^[a-zA-Z0-9_.+-]+@[a-zA-Z0-9-]+\.[a-zA-Z0-9-.]+$')
    for idx, part in enumerate(parts):
        if email_regex.match(part.strip()):
            email = parts[idx]
            password = parts[idx + 1] if (idx + 1 < len(parts)) else ""
            return email, password, idx

    # 3. Dự phòng nếu chuỗi có 2 phần tk|mk mà thiếu @
    if len(parts) >= 2:
        return parts[0], parts[1], 0
    elif len(parts) == 1:
        return parts[0], "", 0
    return None, None, -1


def extract_tiktok_and_hotmail_creds(raw_str):
    """
    Nhận diện đầy đủ cho cả 2 định dạng tài khoản:
      1) userid | mk_tiktok | email_hotmail | mk_hotmail | ...  (email_idx >= 2)
      2) userid | email_hotmail | mk_chung | ...                (email_idx == 1)
      3) email_hotmail | mk_chung | ...                         (email_idx == 0)
    Trả về: (tiktok_user, tiktok_pass, hotmail_email, hotmail_pass)
    """
    if not raw_str:
        return "", "", None, ""
    cleaned = clean_account_string(raw_str)
    parts = [p.strip() for p in cleaned.split('|') if p.strip()]
    email, hotmail_pass, email_idx = extract_email_and_password(cleaned)
    if not email:
        return "", "", None, ""
    if email_idx >= 2:
        tiktok_user = parts[0]
        tiktok_pass = parts[1]
    elif email_idx == 1:
        tiktok_user = parts[0]
        tiktok_pass = hotmail_pass
    else:
        tiktok_user = email.split('@')[0]
        tiktok_pass = hotmail_pass
    return tiktok_user, tiktok_pass, email, hotmail_pass

# --- HÀM TỰ ĐỘNG ĐÓNG POPUP / TOOLTIP "GOT IT" / "ĐÃ HIỂU" TRÊN TIKTOK ---
def dismiss_tiktok_popups(page, log_callback=None):
    """
    Tự động quét và click các popup, tooltip hướng dẫn, cookie banner, toast hoặc nút 'Got it' / 'Đã hiểu'
    đang che khuất giao diện TikTok.
    """
    if not page:
        return False
    dismissed = False
    try:
        res = page.evaluate('''() => {
            const dismissedTexts = [];
            // 1. Quét các nút có nội dung Got it, Đã hiểu, Close toast...
            const candidates = Array.from(document.querySelectorAll(
                'button, div[role="button"], a[role="button"], [class*="Button"], [class*="guide"] button, ' +
                '[role="dialog"] button, [role="tooltip"] button, .inapp-notif__close, button[aria-label="Close toast"], ' +
                '[data-testid="tux-web-button"], [data-testid="tux-web-icon-button"]'
            ));
            for (const el of candidates) {
                const text = (el.innerText || el.textContent || el.getAttribute('aria-label') || '').trim();
                const lower = text.toLowerCase();
                if (
                    lower === 'got it' || lower === 'got it!' ||
                    lower === 'đã hiểu' || lower === 'da hieu' ||
                    lower === 'close toast' ||
                    lower.startsWith('got it') || lower.startsWith('đã hiểu')
                ) {
                    const rect = el.getBoundingClientRect();
                    const style = window.getComputedStyle(el);
                    if (rect.width > 0 && rect.height > 0 && style.visibility !== 'hidden' && style.display !== 'none') {
                        el.click();
                        dismissedTexts.push(text || 'Got it');
                    }
                }
            }
            return dismissedTexts.length > 0 ? dismissedTexts.join(', ') : null;
        }''')
        if res:
            dismissed = True
            msg = f"💡 [TikTok] Đã tự động click nút đóng hướng dẫn / popup: '{res}'"
            if callable(log_callback):
                log_callback(msg)
            elif hasattr(log_callback, "emit"):
                log_callback.emit(msg)
    except Exception:
        pass

    # Dự phòng với Playwright locators
    if not dismissed:
        try:
            got_it_loc = page.locator('button:has-text("Got it"), div[role="button"]:has-text("Got it"), button:has-text("Đã hiểu"), div[role="button"]:has-text("Đã hiểu")').first
            if got_it_loc.count() > 0 and got_it_loc.is_visible():
                got_it_loc.click(timeout=1000)
                dismissed = True
                msg = "💡 [TikTok] Đã tự động click nút 'Got it' qua locator."
                if callable(log_callback):
                    log_callback(msg)
                elif hasattr(log_callback, "emit"):
                    log_callback.emit(msg)
        except Exception:
            pass

    return dismissed

# --- HÀM HỖ TRỢ LẤY OTP TỪ EMAIL KHÔI PHỤC (CHIẾN THUẬT 2 PHÚT / 20S) ---
def get_outlook_otp_via_api(recovery_acc_str, log_signal, stop_event=None, pause_event=None, prefer_sender=None):
    try:
        parts = recovery_acc_str.split('|')
        if len(parts) < 4:
            log_signal.emit("❌ Định dạng OAuth2 sai! Cần dạng tk|mk|outh2|clientId")
            return None
        
        ref_token = parts[2].strip()
        raw_cid = parts[3].strip()
        m_cid = re.search(r'[a-fA-F0-9]{8}-[a-fA-F0-9]{4}-[a-fA-F0-9]{4}-[a-fA-F0-9]{4}-[a-fA-F0-9]{12}', raw_cid)
        client_id = m_cid.group(0) if m_cid else raw_cid

        if stop_event and stop_event.is_set():
            return None

        log_signal.emit("🔄 Đang dùng OAuth2 để lấy Access Token hộp thư...")
        token_url = "https://login.microsoftonline.com/common/oauth2/v2.0/token"
        payload = {
            "client_id": client_id,
            "grant_type": "refresh_token",
            "refresh_token": ref_token,
            "scope": "offline_access https://graph.microsoft.com/Mail.Read https://graph.microsoft.com/User.Read"
        }
        
        res = requests.post(token_url, data=payload, timeout=15)
        res_data = res.json()
        access_token = res_data.get('access_token')

        if not access_token:
            log_signal.emit(f"❌ Không đổi được Access Token: {res_data.get('error_description')}")
            return None

        log_signal.emit("✅ Đã có Access Token. Đang quét hộp thư tìm mã OTP...")
        
        headers = {
            "Authorization": f"Bearer {access_token}",
            "Content-Type": "application/json"
        }
        messages_url = "https://graph.microsoft.com/v1.0/me/messages?$select=subject,bodyPreview,from,receivedDateTime&$orderby=receivedDateTime%20desc&$top=6"

        for attempt in range(20):
            if stop_event and stop_event.is_set():
                return None
            if pause_event:
                while not pause_event.is_set():
                    if stop_event and stop_event.is_set():
                        return None
                    time.sleep(0.15)

            response = requests.get(messages_url, headers=headers, timeout=15)
            if response.status_code == 200:
                messages = response.json().get('value', [])
                
                for msg in messages:
                    received_str = msg.get('receivedDateTime', '')
                    subject = msg.get('subject', '') or ''
                    preview = msg.get('bodyPreview', '') or ''
                    sender_addr = (((msg.get('from') or {}).get('emailAddress') or {}).get('address') or '').lower()
                    full_text = f"{subject} {preview}"
                    full_low = full_text.lower()

                    if prefer_sender == "tiktok":
                        is_relevant = ("tiktok" in full_low or "tiktok" in sender_addr or "verification code" in full_low or "mã xác minh" in full_low)
                    else:
                        is_relevant = any(kw in full_low for kw in ("microsoft", "tiktok", "mã", "code", "security", "verify", "verification"))

                    if is_relevant:
                        # Ưu tiên tìm mã 6 chữ số (TikTok & Microsoft chuẩn), sau đó mới tìm 4-7 số (loại trừ năm 2020-2035)
                        otp_code = None
                        m6 = re.search(r'\b\d{6}\b', subject) or re.search(r'\b\d{6}\b', preview)
                        if m6:
                            otp_code = m6.group(0)
                        else:
                            for cand in re.findall(r'\b\d{4,7}\b', full_text):
                                if not (len(cand) == 4 and 2020 <= int(cand) <= 2035):
                                    otp_code = cand
                                    break

                        if otp_code and received_str:
                            msg_time = datetime.fromisoformat(received_str.replace('Z', '+00:00'))
                            time_diff = (datetime.now(timezone.utc) - msg_time).total_seconds()
                            max_age = 90 if prefer_sender == "tiktok" else 55
                            if -15 <= time_diff <= max_age:
                                log_signal.emit(f"🎯 Bắt được mã OTP mới (Nhận cách đây {int(time_diff)}s): {otp_code}")
                                return otp_code

            # Chia nhỏ thời gian chờ 4s để phản hồi Stop/Pause ngay lập tức
            for _ in range(20):
                if stop_event and stop_event.is_set():
                    return None
                if pause_event:
                    while not pause_event.is_set():
                        if stop_event and stop_event.is_set():
                            return None
                        time.sleep(0.15)
                time.sleep(0.2)
            log_signal.emit(f"⏳ Đang đợi thư OTP về (lần thử {attempt+1}/20)...")

        return None
    except Exception as e:
        log_signal.emit(f"❌ Lỗi khi lấy OTP qua API: {str(e)}")
        return None


def get_graph_access_token_quick(recovery_acc_str):
    try:
        parts = recovery_acc_str.split('|')
        if len(parts) < 4:
            return None
        ref_token = parts[2].strip()
        raw_cid = parts[3].strip()
        m_cid = re.search(r'[a-fA-F0-9]{8}-[a-fA-F0-9]{4}-[a-fA-F0-9]{4}-[a-fA-F0-9]{4}-[a-fA-F0-9]{12}', raw_cid)
        client_id = m_cid.group(0) if m_cid else raw_cid
        token_url = "https://login.microsoftonline.com/common/oauth2/v2.0/token"
        payload = {
            "client_id": client_id,
            "grant_type": "refresh_token",
            "refresh_token": ref_token,
            "scope": "offline_access https://graph.microsoft.com/Mail.Read https://graph.microsoft.com/User.Read"
        }
        res = requests.post(token_url, data=payload, timeout=12)
        if res.status_code == 200:
            return res.json().get('access_token')
    except Exception:
        pass
    return None


def check_account_otp_quick(access_token):
    if not access_token:
        return None
    try:
        headers = {
            "Authorization": f"Bearer {access_token}",
            "Content-Type": "application/json"
        }
        messages_url = "https://graph.microsoft.com/v1.0/me/messages?$select=subject,bodyPreview,receivedDateTime&$orderby=receivedDateTime%20desc&$top=3"
        response = requests.get(messages_url, headers=headers, timeout=8)
        if response.status_code == 200:
            messages = response.json().get('value', [])
            now_utc = datetime.now(timezone.utc)
            for msg in messages:
                received_str = msg.get('receivedDateTime', '')
                subject = msg.get('subject', '')
                preview = msg.get('bodyPreview', '')
                full_text = f"{subject} {preview}"
                if "microsoft" in full_text.lower() or "mã" in full_text.lower() or "code" in full_text.lower() or "security" in full_text.lower():
                    match = re.search(r'\b\d{4,7}\b', full_text)
                    if match and received_str:
                        msg_time = datetime.fromisoformat(received_str.replace('Z', '+00:00'))
                        time_diff = (now_utc - msg_time).total_seconds()
                        if -10 <= time_diff <= 60:
                            return match.group(0), int(time_diff)
    except Exception:
        pass
    return None


def get_single_outlook_otp(recovery_acc_str, max_age_seconds=60):
    token = get_graph_access_token_quick(recovery_acc_str)
    if not token:
        return None
    res = check_account_otp_quick(token)
    if res:
        return res[0]
    return None


def scan_all_recovery_accounts_for_otp(candidate_accounts, log_signal, max_rounds=20, round_interval=4):
    import concurrent.futures
    log_signal.emit(f"🔄 Đang kết nối API đồng thời cho {len(candidate_accounts)} email khôi phục phù hợp...")
    
    # 1. Lấy Access Token song song cho tất cả các tài khoản ứng viên
    account_tokens = {}
    with concurrent.futures.ThreadPoolExecutor(max_workers=min(len(candidate_accounts), 8)) as executor:
        future_to_acc = {executor.submit(get_graph_access_token_quick, acc): acc for acc in candidate_accounts}
        for future in concurrent.futures.as_completed(future_to_acc):
            acc = future_to_acc[future]
            try:
                token = future.result()
                if token:
                    account_tokens[acc] = token
            except Exception:
                pass

    if not account_tokens:
        log_signal.emit("❌ Không lấy được Access Token cho bất kỳ email khôi phục nào!")
        return None, None

    log_signal.emit(f"✅ Đã có Access Token của {len(account_tokens)} email khôi phục. Bắt đầu quét đồng thời tìm OTP...")

    # 2. Quét hộp thư tất cả tài khoản cùng lúc trong mỗi vòng
    for attempt in range(max_rounds):
        found_otp = None
        winning_acc = None
        time_diff_sec = 0

        with concurrent.futures.ThreadPoolExecutor(max_workers=min(len(account_tokens), 8)) as executor:
            future_to_acc = {
                executor.submit(check_account_otp_quick, token): acc 
                for acc, token in account_tokens.items()
            }
            for future in concurrent.futures.as_completed(future_to_acc):
                acc = future_to_acc[future]
                try:
                    res = future.result()
                    if res:
                        found_otp, time_diff_sec = res
                        winning_acc = acc
                        break
                except Exception:
                    pass

        if found_otp and winning_acc:
            acc_email = winning_acc.split('|')[0].strip() if '|' in winning_acc else winning_acc.strip()
            log_signal.emit(f"🎯 Bắt được mã OTP từ email '{acc_email}' (Nhận cách đây {time_diff_sec}s): {found_otp}")
            return found_otp, winning_acc

        time.sleep(round_interval)
        log_signal.emit(f"⏳ Đang đợi thư OTP về (lần thử {attempt+1}/{max_rounds}) trên {len(account_tokens)} email khôi phục...")

    return None, None


# ========================================================
# CẤU HÌNH & BỘ SINH FAKE FINGERPRINT (CHỐNG QUÉT THIẾT BỊ)
# ========================================================
CHROME_VERSIONS = [
    ("133", "133.0.6943.53", "15.0.0"),
    ("132", "132.0.6834.83", "15.0.0"),
    ("131", "131.0.6778.86", "10.0.0"),
    ("130", "130.0.6723.92", "10.0.0"),
    ("129", "129.0.6668.71", "10.0.0"),
    ("128", "128.0.6613.120", "10.0.0"),
]

GPU_PROFILES = [
    ("Google Inc. (NVIDIA)", "ANGLE (NVIDIA, NVIDIA GeForce RTX 3060 Direct3D11 vs_5_0 ps_5_0, D3D11)"),
    ("Google Inc. (NVIDIA)", "ANGLE (NVIDIA, NVIDIA GeForce RTX 4060 Direct3D11 vs_5_0 ps_5_0, D3D11)"),
    ("Google Inc. (NVIDIA)", "ANGLE (NVIDIA, NVIDIA GeForce GTX 1650 Direct3D11 vs_5_0 ps_5_0, D3D11)"),
    ("Google Inc. (NVIDIA)", "ANGLE (NVIDIA, NVIDIA GeForce GTX 1660 SUPER Direct3D11 vs_5_0 ps_5_0, D3D11)"),
    ("Google Inc. (NVIDIA)", "ANGLE (NVIDIA, NVIDIA GeForce RTX 2060 Direct3D11 vs_5_0 ps_5_0, D3D11)"),
    ("Google Inc. (Intel)", "ANGLE (Intel, Intel(R) UHD Graphics 630 Direct3D11 vs_5_0 ps_5_0, D3D11)"),
    ("Google Inc. (Intel)", "ANGLE (Intel, Intel(R) UHD Graphics 770 Direct3D11 vs_5_0 ps_5_0, D3D11)"),
    ("Google Inc. (Intel)", "ANGLE (Intel, Intel(R) Iris(R) Xe Graphics Direct3D11 vs_5_0 ps_5_0, D3D11)"),
    ("Google Inc. (AMD)", "ANGLE (AMD, AMD Radeon RX 580 Series Direct3D11 vs_5_0 ps_5_0, D3D11)"),
    ("Google Inc. (AMD)", "ANGLE (AMD, AMD Radeon RX 6600 Direct3D11 vs_5_0 ps_5_0, D3D11)"),
]

SCREEN_RESOLUTIONS = [
    (1920, 1080),
    (1366, 768),
    (1536, 864),
    (1600, 900),
    (1440, 900),
    (2560, 1440),
]

def generate_fake_fingerprint():
    """Tạo bộ thông số vân tay trình duyệt ngẫu nhiên cho mỗi phiên đăng nhập"""
    chrome_major, chrome_full, plat_ver = random.choice(CHROME_VERSIONS)
    gpu_vendor, gpu_renderer = random.choice(GPU_PROFILES)
    screen_w, screen_h = random.choice(SCREEN_RESOLUTIONS)
    cpu_cores = random.choice([4, 6, 8, 12, 16])
    device_ram = random.choice([4, 8, 16, 32])
    touch_points = random.choice([0, 0, 0, 10])  # Desktop chuẩn là 0, một số laptop có touch là 10
    canvas_shift = random.choice([1, 2, 3, -1, -2])
    audio_noise = random.choice([0.00001, 0.00002, -0.00001, -0.00002])
    
    user_agent = f"Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/{chrome_full} Safari/537.36"
    
    return {
        "chrome_major": chrome_major,
        "chrome_full": chrome_full,
        "plat_ver": plat_ver,
        "user_agent": user_agent,
        "gpu_vendor": gpu_vendor,
        "gpu_renderer": gpu_renderer,
        "screen_w": screen_w,
        "screen_h": screen_h,
        "cpu_cores": cpu_cores,
        "device_ram": device_ram,
        "touch_points": touch_points,
        "canvas_shift": canvas_shift,
        "audio_noise": audio_noise,
    }


# ========================================================
# QUẢN LÝ TỆP TIN & DANH SÁCH (RECOVERY EMAILS & TIKTOK)
# ========================================================
def get_app_dir():
    if getattr(sys, "frozen", False):
        return os.path.dirname(os.path.abspath(sys.executable))
    return os.path.dirname(os.path.abspath(__file__))

APP_DIR = get_app_dir()
RECOVERY_EMAILS_FILE = os.path.join(APP_DIR, "recovery_emails.txt")
TARGET_ACCOUNTS_FILE = os.path.join(APP_DIR, "target_accounts.txt")
RESULTS_FILE = os.path.join(APP_DIR, "results.txt")
NICKNAMES_FILE = os.path.join(APP_DIR, "nicknames.txt")
AVATARS_DIR = os.path.join(APP_DIR, "avatars")
GUI_CONFIG_FILE = os.path.join(APP_DIR, "gui_config.json")
GEMINI_RULES_FILE = os.path.join(APP_DIR, "gemini_learned_rules.json")
DEFAULT_CLIENT_ID = "b849bc72-dc2c-492f-b087-71e84e926496"

os.makedirs(AVATARS_DIR, exist_ok=True)

def load_gui_config():
    candidate_paths = [
        GUI_CONFIG_FILE,
        os.path.join(APP_DIR, "gui_config.json"),
        os.path.join(APP_DIR, "dist", "gui_config.json"),
        os.path.join(os.path.dirname(APP_DIR), "gui_config.json"),
        r"E:\Outh2 hotmail\gui_config.json",
        r"E:\Outh2 hotmail\dist\gui_config.json",
        r"E:\Outh2 hotmail\release\gui_config.json",
    ]
    for p in candidate_paths:
        if p and os.path.isfile(p):
            try:
                if os.path.getsize(p) > 2:
                    with open(p, "r", encoding="utf-8") as f:
                        data = json.load(f)
                        if isinstance(data, dict) and data:
                            return data
            except Exception:
                pass
    return {}

def save_gui_config(cfg_dict):
    if not isinstance(cfg_dict, dict):
        return
    candidate_paths = [
        GUI_CONFIG_FILE,
        os.path.join(APP_DIR, "gui_config.json"),
        os.path.join(APP_DIR, "dist", "gui_config.json"),
        os.path.join(os.path.dirname(APP_DIR), "gui_config.json"),
        r"E:\Outh2 hotmail\gui_config.json",
        r"E:\Outh2 hotmail\dist\gui_config.json",
        r"E:\Outh2 hotmail\release\gui_config.json",
    ]
    target_files = set()
    for p in candidate_paths:
        if p and os.path.exists(os.path.dirname(p)):
            target_files.add(os.path.abspath(p))

    content = json.dumps(cfg_dict, ensure_ascii=False, indent=2)
    for fpath in target_files:
        try:
            temp_path = fpath + ".tmp"
            with open(temp_path, "w", encoding="utf-8") as f:
                f.write(content)
                f.flush()
                try:
                    os.fsync(f.fileno())
                except Exception:
                    pass
            if os.path.exists(fpath):
                os.replace(temp_path, fpath)
            else:
                os.rename(temp_path, fpath)
        except Exception:
            try:
                with open(fpath, "w", encoding="utf-8") as f:
                    f.write(content)
            except Exception:
                pass

def load_recovery_emails():
    candidate_paths = [
        RECOVERY_EMAILS_FILE,
        os.path.join(APP_DIR, "recovery_emails.txt"),
        os.path.join(APP_DIR, "dist", "recovery_emails.txt"),
        os.path.join(os.path.dirname(APP_DIR), "recovery_emails.txt"),
        r"E:\Outh2 hotmail\recovery_emails.txt",
        r"E:\Outh2 hotmail\dist\recovery_emails.txt",
    ]
    for p in candidate_paths:
        if p and os.path.isfile(p):
            try:
                with open(p, "r", encoding="utf-8") as f:
                    lines = [line.strip() for line in f if line.strip() and not line.strip().startswith("#")]
                    if lines:
                        return lines
            except Exception:
                pass
    return []

def save_recovery_emails(email_list):
    target_files = set()
    candidate_paths = [
        RECOVERY_EMAILS_FILE,
        os.path.join(APP_DIR, "recovery_emails.txt"),
        os.path.join(APP_DIR, "dist", "recovery_emails.txt"),
        os.path.join(os.path.dirname(APP_DIR), "recovery_emails.txt"),
        r"E:\Outh2 hotmail\recovery_emails.txt",
        r"E:\Outh2 hotmail\dist\recovery_emails.txt",
    ]
    for p in candidate_paths:
        if p and os.path.exists(os.path.dirname(p)):
            target_files.add(os.path.abspath(p))

    for target in target_files:
        try:
            with open(target, "w", encoding="utf-8") as f:
                for item in email_list:
                    if item.strip():
                        f.write(item.strip() + "\n")
        except Exception as e:
            safe_print(f"Lỗi lưu recovery emails tới {target}: {e}")

def load_target_accounts():
    candidate_paths = [
        TARGET_ACCOUNTS_FILE,
        os.path.join(APP_DIR, "target_accounts.txt"),
        os.path.join(APP_DIR, "dist", "target_accounts.txt"),
        os.path.join(os.path.dirname(APP_DIR), "target_accounts.txt"),
        r"E:\Outh2 hotmail\target_accounts.txt",
        r"E:\Outh2 hotmail\dist\target_accounts.txt",
    ]
    for p in candidate_paths:
        if p and os.path.isfile(p):
            try:
                with open(p, "r", encoding="utf-8") as f:
                    lines = [line.strip() for line in f if line.strip() and not line.strip().startswith("#")]
                    if lines:
                        return lines
            except Exception:
                pass
    return []

def save_target_accounts(acc_list):
    target_files = set()
    candidate_paths = [
        TARGET_ACCOUNTS_FILE,
        os.path.join(APP_DIR, "target_accounts.txt"),
        os.path.join(APP_DIR, "dist", "target_accounts.txt"),
        os.path.join(os.path.dirname(APP_DIR), "target_accounts.txt"),
        r"E:\Outh2 hotmail\target_accounts.txt",
        r"E:\Outh2 hotmail\dist\target_accounts.txt",
    ]
    for p in candidate_paths:
        if p and os.path.exists(os.path.dirname(p)):
            target_files.add(os.path.abspath(p))

    for target in target_files:
        try:
            with open(target, "w", encoding="utf-8") as f:
                for item in acc_list:
                    if item.strip():
                        f.write(item.strip() + "\n")
        except Exception as e:
            safe_print(f"Lỗi lưu target accounts tới {target}: {e}")

def save_account_result(result_str):
    if not result_str or not str(result_str).strip():
        return
    res_clean = str(result_str).strip()
    candidate_paths = [
        RESULTS_FILE,
        os.path.join(APP_DIR, "results.txt"),
        os.path.join(APP_DIR, "dist", "results.txt"),
        os.path.join(os.path.dirname(APP_DIR), "results.txt"),
        r"E:\Outh2 hotmail\results.txt",
        r"E:\Outh2 hotmail\dist\results.txt",
    ]
    target_files = set()
    for p in candidate_paths:
        if p and os.path.exists(os.path.dirname(p)):
            target_files.add(os.path.abspath(p))

    for target in target_files:
        try:
            existing = set()
            if os.path.isfile(target):
                with open(target, "r", encoding="utf-8") as f:
                    existing = {line.strip() for line in f if line.strip()}
            if res_clean not in existing:
                with open(target, "a", encoding="utf-8") as f:
                    f.write(res_clean + "\n")
        except Exception as e:
            safe_print(f"Lỗi lưu kết quả tới {target}: {e}")

def generate_username_from_nickname(nickname):
    """Tạo username TikTok từ tên thật: họ+tên hoặc tên+họ viết liền + '.' + random 5-7 số (vd: SanaMalik.654322)."""
    import unicodedata
    txt = str(nickname or "").strip().replace("đ", "d").replace("Đ", "D")
    txt = unicodedata.normalize("NFKD", txt).encode("ascii", "ignore").decode("ascii")
    words = [w for w in re.findall(r"[A-Za-z0-9]+", txt) if w]
    if not words:
        words = ["user"]
    if len(words) >= 2 and random.choice([True, False]):
        ordered = [words[-1]] + words[:-1]
    else:
        ordered = words
    base = "".join(ordered)
    digits_len = random.randint(5, 7)
    suffix = "".join(str(random.randint(0, 9)) for _ in range(digits_len))
    max_base = max(3, 24 - 1 - digits_len)
    base = base[:max_base]
    return f"{base}.{suffix}"

def replace_result_by_email(email, new_result_line):
    """Cập nhật/thay thế dòng kết quả trong results.txt theo email (ví dụ sau khi đổi username TikTok)."""
    if not email or not new_result_line:
        return
    em_low = email.strip().lower()
    new_clean = str(new_result_line).strip()
    candidate_paths = [
        RESULTS_FILE,
        os.path.join(APP_DIR, "results.txt"),
        os.path.join(APP_DIR, "dist", "results.txt"),
        os.path.join(os.path.dirname(APP_DIR), "results.txt"),
        r"E:\Outh2 hotmail\results.txt",
        r"E:\Outh2 hotmail\dist\results.txt",
    ]
    target_files = set()
    for p in candidate_paths:
        if p and os.path.exists(os.path.dirname(p)):
            target_files.add(os.path.abspath(p))

    for target in target_files:
        try:
            lines = []
            replaced = False
            if os.path.isfile(target):
                with open(target, "r", encoding="utf-8") as f:
                    for ln in f:
                        s = ln.strip()
                        if not s:
                            continue
                        if em_low in s.lower():
                            if not replaced:
                                lines.append(new_clean)
                                replaced = True
                        else:
                            lines.append(s)
            if not replaced:
                lines.append(new_clean)
            with open(target, "w", encoding="utf-8") as f:
                for ln in lines:
                    f.write(ln + "\n")
        except Exception as e:
            safe_print(f"Lỗi cập nhật kết quả tới {target}: {e}")

def load_successful_account_emails():
    completed_emails = set()
    candidate_paths = [
        RESULTS_FILE,
        os.path.join(APP_DIR, "results.txt"),
        os.path.join(APP_DIR, "dist", "results.txt"),
        os.path.join(os.path.dirname(APP_DIR), "results.txt"),
        r"E:\Outh2 hotmail\results.txt",
        r"E:\Outh2 hotmail\dist\results.txt",
    ]
    for p in candidate_paths:
        if p and os.path.isfile(p):
            try:
                with open(p, "r", encoding="utf-8") as f:
                    for line in f:
                        em, _, _ = extract_email_and_password(line.strip())
                        if em:
                            completed_emails.add(em.strip().lower())
            except Exception:
                pass
    return completed_emails

def find_result_by_email(email):
    """Tìm chuỗi kết quả đầy đủ đã lưu trong results.txt theo địa chỉ email."""
    if not email:
        return None
    em_clean = email.strip().lower()
    candidate_paths = [
        RESULTS_FILE,
        os.path.join(APP_DIR, "results.txt"),
        os.path.join(APP_DIR, "dist", "results.txt"),
        os.path.join(os.path.dirname(APP_DIR), "results.txt"),
        r"E:\Outh2 hotmail\results.txt",
        r"E:\Outh2 hotmail\dist\results.txt",
    ]
    for p in candidate_paths:
        if p and os.path.isfile(p):
            try:
                with open(p, "r", encoding="utf-8") as f:
                    for line in f:
                        line_str = line.strip()
                        if not line_str:
                            continue
                        e, _, _ = extract_email_and_password(line_str)
                        if e and e.strip().lower() == em_clean:
                            return line_str
            except Exception:
                pass
    return None

def parse_oauth2_and_client_id(str_val):
    """Bóc tách chính xác OAuth2 token và ClientID từ bất kỳ chuỗi kết quả nào."""
    if not str_val:
        return None, None
    clean_val = clean_account_string(str_val)
    parts = [p.strip() for p in clean_val.split('|') if p.strip()]
    if not parts:
        return None, None
        
    client_id = DEFAULT_CLIENT_ID
    uuid_regex = re.compile(r'^[a-fA-F0-9]{8}-[a-fA-F0-9]{4}-[a-fA-F0-9]{4}-[a-fA-F0-9]{4}-[a-fA-F0-9]{12}$')
    for p in parts:
        if uuid_regex.match(p):
            client_id = p
            break
            
    oauth2_token = None
    for p in parts:
        if len(p) > 50 and not uuid_regex.match(p) and not ('/' in p and ':' in p):
            oauth2_token = p
            break
            
    if not oauth2_token:
        if len(parts) >= 3 and ('/' in parts[-1] and ':' in parts[-1]):
            oauth2_token = parts[-3]
            client_id = parts[-2]
        elif len(parts) >= 2:
            oauth2_token = parts[-2]
            client_id = parts[-1]
            
    return oauth2_token, client_id

def rotate_and_save_recovery_email(failed_recovery=None, log_signal=None, recovery_changed_signal=None):
    """
    Khi gặp lỗi (ví dụ 'Something went wrong' khi gửi OTP tới email khôi phục),
    tự động xoay sang email khôi phục kế tiếp trong danh sách, đưa email bị lỗi xuống cuối,
    và LƯU VĨNH VIỄN vào file recovery_emails.txt.
    Tắt tool bật lại vẫn giữ nguyên email mới này làm mặc định.
    """
    emails = load_recovery_emails()
    if not emails:
        return []

    failed_target = None
    if failed_recovery:
        failed_clean = failed_recovery.split('|')[0].strip().lower()
        for em in emails:
            em_clean = em.split('|')[0].strip().lower()
            if em_clean == failed_clean:
                failed_target = em
                break

    if not failed_target:
        failed_target = emails[0]

    # Đưa email bị lỗi xuống cuối danh sách
    new_list = [em for em in emails if em != failed_target]
    new_list.append(failed_target)

    # Lưu vĩnh viễn vào tất cả các file recovery_emails.txt
    save_recovery_emails(new_list)

    new_active = new_list[0]
    new_email_addr = new_active.split('|')[0].strip()
    failed_addr = failed_target.split('|')[0].strip()

    if log_signal:
        log_signal.emit(f"🔄 [Đổi Email Khôi Phục Vĩnh Viễn] Phát hiện lỗi với: {failed_addr}")
        log_signal.emit(f"💾 ĐÃ LƯU CẤU HÌNH: Đã chuyển vĩnh viễn sang email '{new_email_addr}'. Email lỗi '{failed_addr}' đã chuyển xuống cuối danh sách.")

    if recovery_changed_signal:
        recovery_changed_signal.emit(new_active)

    return new_list

def load_nicknames():
    if not os.path.isfile(NICKNAMES_FILE):
        return []
    try:
        with open(NICKNAMES_FILE, "r", encoding="utf-8") as f:
            return [line.strip() for line in f if line.strip() and not line.strip().startswith("#")]
    except Exception:
        return []

def save_nicknames(nick_list):
    try:
        with open(NICKNAMES_FILE, "w", encoding="utf-8") as f:
            for item in nick_list:
                if item.strip():
                    f.write(item.strip() + "\n")
    except Exception as e:
        safe_print(f"Lỗi lưu nicknames: {e}")


class MicrosoftSessionResetException(BaseException):
    """Ngoại lệ kích hoạt khi Microsoft gặp lỗi 'Something went wrong', yêu cầu tắt hẳn Chrome và mở Chrome mới chạy lại từ đầu."""
    def __init__(self, message, failed_recovery=None):
        super().__init__(message)
        self.message = message
        self.failed_recovery = failed_recovery

    def __str__(self):
        return self.message


def find_agy_cli_executable():
    """Tìm đường dẫn Antigravity CLI (agy.exe) trên hệ thống (đã đăng nhập sẵn theo Antigravity)."""
    candidates = [
        shutil.which("agy.exe"),
        shutil.which("agy"),
        os.path.expandvars(r"%LOCALAPPDATA%\agy\bin\agy.exe"),
        os.path.expandvars(r"%LOCALAPPDATA%\Programs\antigravity\bin\agy.exe"),
    ]
    for path in candidates:
        if path and os.path.isfile(path):
            return path
    return None


def find_gemini_cli_executable():
    """Tìm đường dẫn Gemini CLI (gemini.cmd / gemini) trên hệ thống."""
    candidates = [
        shutil.which("gemini.cmd"),
        shutil.which("gemini"),
        os.path.expandvars(r"%APPDATA%\npm\gemini.cmd"),
        os.path.expandvars(r"%APPDATA%\npm\gemini"),
    ]
    for path in candidates:
        if path and os.path.isfile(path):
            return path
    return None


def get_saved_gemini_api_key():
    """Lấy Gemini API Key từ gui_config.json hoặc biến môi trường (nếu người dùng có nhập)."""
    cfg = load_gui_config()
    key = (cfg.get("gemini_api_key") or os.environ.get("GEMINI_API_KEY") or "").strip()
    return key


def check_gemini_cli_auth_status():
    """Kiểm tra trạng thái sẵn sàng của AI CLI (ưu tiên API Key -> Antigravity agy.exe -> Gemini CLI)."""
    api_key = get_saved_gemini_api_key()
    if api_key:
        return True, True, "Đang dùng Gemini API Key (Phản hồi siêu tốc ~1s)"

    agy_bin = find_agy_cli_executable()
    if agy_bin:
        return True, True, f"Đã tự động kết nối Antigravity CLI ({os.path.basename(agy_bin)}) — Sẵn sàng dùng ngay!"

    gemini_bin = find_gemini_cli_executable()
    if not gemini_bin:
        return False, False, "Chưa có Antigravity CLI (agy) và chưa nhập Gemini API Key"

    return True, False, "Cần nhập Gemini API Key (Google đã ngừng Sign in with Google cá nhân trên Gemini CLI cũ)"


def load_gemini_learned_rules():
    if os.path.isfile(GEMINI_RULES_FILE):
        try:
            with open(GEMINI_RULES_FILE, "r", encoding="utf-8") as f:
                data = json.load(f)
                return data if isinstance(data, list) else []
        except Exception:
            pass
    return []


def save_gemini_learned_rule(title, url, action, selector, next_selector="", value_type="none", diagnosis=""):
    """Lưu lại selector/luật HTML mới mà Gemini CLI vừa tìm ra để lần sau tự chạy ngay không cần hỏi lại AI."""
    if not selector or action not in ("click", "fill_and_next"):
        return
    try:
        rules = load_gemini_learned_rules()
        url_path = url.split("?")[0].lower()[:120] if url else ""
        title_low = (title or "").strip().lower()
        new_rule = {
            "title": title_low,
            "url_prefix": url_path,
            "action": action,
            "selector": selector,
            "next_selector": next_selector,
            "value_type": value_type,
            "diagnosis": diagnosis
        }
        # Tránh lưu trùng lặp
        for r in rules:
            if r.get("title") == title_low and r.get("selector") == selector and r.get("action") == action:
                return
        rules.append(new_rule)
        with open(GEMINI_RULES_FILE, "w", encoding="utf-8") as f:
            json.dump(rules, f, ensure_ascii=False, indent=2)
    except Exception:
        pass


async def try_apply_gemini_learned_rules(page, email, password, recovery_list, log_signal):
    """Kiểm tra nhanh xem trang hiện tại có khớp rule HTML nào đã được Gemini học trước đó không."""
    rules = load_gemini_learned_rules()
    if not rules:
        return False
    try:
        cur_title = (await page.title()).strip().lower()
        cur_url = page.url.split("?")[0].lower()
        for rule in rules:
            r_title = rule.get("title", "")
            r_url = rule.get("url_prefix", "")
            if (r_title and r_title == cur_title) or (r_url and r_url in cur_url):
                sel = rule.get("selector", "")
                act = rule.get("action", "")
                if not sel:
                    continue
                loc = page.locator(sel).first
                if await loc.count() > 0 and await loc.is_visible():
                    if act == "click":
                        await loc.click(timeout=4000, force=True)
                        log_signal.emit(f"⚡ [Auto-Rule đã học] Tự động bấm '{sel}' ({rule.get('diagnosis', '')})")
                        await asyncio.sleep(2)
                        return True
                    elif act == "fill_and_next":
                        vtype = rule.get("value_type", "none")
                        fill_val = ""
                        if vtype == "email":
                            fill_val = email
                        elif vtype == "password":
                            fill_val = password
                        elif vtype == "recovery_email" and recovery_list:
                            fill_val = recovery_list[0].split('|')[0].strip() if '|' in recovery_list[0] else recovery_list[0].strip()
                        if fill_val:
                            await loc.fill("")
                            await loc.fill(fill_val)
                            nxt = rule.get("next_selector", "")
                            if nxt and await page.locator(nxt).count() > 0:
                                await page.locator(nxt).first.click(timeout=4000, force=True)
                            log_signal.emit(f"⚡ [Auto-Rule đã học] Tự động điền {vtype} vào '{sel}'")
                            await asyncio.sleep(2)
                            return True
    except Exception:
        pass
    return False


async def extract_dom_snapshot_for_gemini(page):
    """Trích xuất tóm tắt DOM (chữ hiển thị + các nút/ô nhập) để gửi cho Gemini CLI phân tích."""
    try:
        snapshot = await page.evaluate("""() => {
            const isVisible = (el) => {
                if (!el) return false;
                const style = window.getComputedStyle(el);
                if (style.display === 'none' || style.visibility === 'hidden' || style.opacity === '0') return false;
                const rect = el.getBoundingClientRect();
                return rect.width > 0 && rect.height > 0;
            };

            const buildSelector = (el) => {
                if (el.id) return '#' + CSS.escape(el.id);
                const testId = el.getAttribute('data-testid');
                if (testId) return `${el.tagName.toLowerCase()}[data-testid="${testId}"]`;
                const name = el.getAttribute('name');
                if (name) return `${el.tagName.toLowerCase()}[name="${name}"]`;
                const aria = el.getAttribute('aria-label');
                if (aria) return `${el.tagName.toLowerCase()}[aria-label="${aria.replace(/"/g, '\\"')}"]`;
                const type = el.getAttribute('type');
                if (type && el.tagName.toLowerCase() === 'input') return `input[type="${type}"]`;
                return el.tagName.toLowerCase();
            };

            const rawEls = Array.from(document.querySelectorAll('button, input, select, a, [role="button"], [role="link"]'));
            const elements = [];
            for (const el of rawEls) {
                if (!isVisible(el)) continue;
                const tag = el.tagName.toLowerCase();
                const type = el.getAttribute('type') || '';
                if (type === 'hidden') continue;
                const info = {
                    tag: tag,
                    type: type,
                    selector: buildSelector(el),
                    text: (el.innerText || el.value || '').trim().slice(0, 80),
                    placeholder: el.getAttribute('placeholder') || '',
                    aria_label: el.getAttribute('aria-label') || '',
                };
                if (type === 'password') info.text = '***';
                if (tag === 'select') {
                    info.options = Array.from(el.options || []).slice(0, 6).map(o => o.text.trim().slice(0, 60));
                }
                elements.push(info);
                if (elements.length >= 35) break;
            }

            return {
                url: window.location.href.slice(0, 220),
                title: document.title || '',
                visible_text: (document.body ? document.body.innerText : '').trim().slice(0, 1600),
                elements: elements
            };
        }""")
        return snapshot
    except Exception:
        return {"url": page.url, "title": "", "visible_text": "", "elements": []}


def _parse_ai_json_response(raw_out):
    raw_out = (raw_out or "").strip()
    raw_out = re.sub(r'^```(?:json)?\s*', '', raw_out, flags=re.I)
    raw_out = re.sub(r'\s*```$', '', raw_out)
    m = re.search(r'\{[\s\S]*\}', raw_out)
    if not m:
        return None
    return json.loads(m.group(0))


def call_gemini_cli_sync(step_name, dom_snapshot, log_signal, timeout_sec=55):
    """Gọi AI (ưu tiên Gemini API Key -> Antigravity CLI agy.exe -> Gemini CLI) để phân tích trang bị kẹt và trả về JSON hành động."""
    instruction = (
        f"Bạn là trợ lý tự động hóa trình duyệt Microsoft OAuth2/Hotmail (đang ở {step_name}). "
        "Tool bị kẹt ở màn hình dưới đây (có thể do Microsoft vừa đổi giao diện hoặc có popup/bước mới). "
        "Hãy đọc DOM snapshot dưới đây và trả về DUY NHẤT 1 JSON object hợp lệ (không giải thích thêm, không markdown) theo cấu trúc:\n"
        '{"diagnosis": "mô tả ngắn gọn tình huống bằng tiếng Việt", '
        '"action": "click | fill_and_next | error | wait", '
        '"selector": "CSS selector chính xác từ danh sách elements", '
        '"next_selector": "CSS selector nút Next/Submit nếu action là fill_and_next (hoặc rỗng)", '
        '"value_type": "email | password | recovery_email | none"}\n'
        "Quy tắc:\n"
        "- Nếu là màn hình Passkey/Windows Hello/Biometric -> chọn action='click' vào nút Cancel/Skip.\n"
        "- Nếu là màn hình hỏi Stay signed in / Keep me signed in -> chọn action='click' vào nút Yes/Accept/Next.\n"
        "- Nếu là màn hình cấp quyền app (Consent / Let this app access) -> chọn action='click' vào nút Accept/Continue.\n"
        "- Nếu là màn hình thông báo/đồng ý điều khoản/bảo mật có nút Next/Continue/Skip/OK -> chọn action='click' vào nút đó.\n"
        "- Nếu là màn hình yêu cầu nhập email khôi phục -> action='fill_and_next', value_type='recovery_email'.\n"
        "- Nếu là màn hình bị khóa tài khoản, sai mật khẩu, captcha hoặc lỗi không thể tự qua -> action='error'."
    )
    snapshot_str = json.dumps(dom_snapshot, ensure_ascii=False, indent=2)
    full_prompt = f"{instruction}\n\nDOM SNAPSHOT:\n{snapshot_str}"

    # 1. Ưu tiên Gemini API Key trực tiếp (nếu người dùng đã lưu -> siêu nhanh ~1s)
    api_key = get_saved_gemini_api_key()
    if api_key:
        for model_name in ("gemini-2.5-flash", "gemini-2.0-flash"):
            try:
                url = f"https://generativelanguage.googleapis.com/v1beta/models/{model_name}:generateContent?key={api_key}"
                resp = requests.post(
                    url,
                    json={"contents": [{"parts": [{"text": full_prompt}]}]},
                    timeout=20
                )
                if resp.status_code == 200:
                    data = resp.json()
                    txt = data["candidates"][0]["content"]["parts"][0]["text"]
                    parsed = _parse_ai_json_response(txt)
                    if parsed:
                        return parsed
            except Exception:
                pass

    creation_flags = subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0

    # 2. Dùng Antigravity CLI (agy.exe) đã đăng nhập sẵn trên máy (không cần đăng nhập lại!)
    agy_bin = find_agy_cli_executable()
    if agy_bin:
        for cmd_args in (
            [agy_bin, "-p", full_prompt, "--model", "gemini-3.8-flash-low", "--disable-slash-commands"],
            [agy_bin, "-p", full_prompt, "--effort", "low", "--disable-slash-commands"],
        ):
            try:
                proc = subprocess.Popen(
                    cmd_args,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.PIPE,
                    text=True,
                    encoding="utf-8",
                    errors="replace",
                    creationflags=creation_flags
                )
                stdout, stderr = proc.communicate(timeout=timeout_sec)
                if proc.returncode == 0 and stdout:
                    parsed = _parse_ai_json_response(stdout)
                    if parsed:
                        return parsed
            except subprocess.TimeoutExpired:
                try:
                    proc.kill()
                except Exception:
                    pass
                log_signal.emit(f"⚠️ [Antigravity CLI] Quá thời gian chờ phản hồi ({timeout_sec}s).")
                return None
            except Exception:
                pass

    # 3. Dự phòng Gemini CLI (nếu máy khác không có agy nhưng có GEMINI_API_KEY)
    gemini_bin = find_gemini_cli_executable()
    if not gemini_bin:
        log_signal.emit("⚠️ [AI Fallback] Không tìm thấy Antigravity CLI (agy) và chưa nhập Gemini API Key.")
        return None

    try:
        env = os.environ.copy()
        if api_key:
            env["GEMINI_API_KEY"] = api_key
        proc = subprocess.Popen(
            [gemini_bin, "-p", instruction, "-o", "text"],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            encoding="utf-8",
            errors="replace",
            env=env,
            creationflags=creation_flags
        )
        stdout, stderr = proc.communicate(input=snapshot_str, timeout=timeout_sec)
        if proc.returncode != 0:
            err_msg = (stderr or stdout or "").strip()
            log_signal.emit(f"⚠️ [Gemini CLI] Bấm nút '🤖 Gemini CLI' để kiểm tra hoặc nhập API Key ({err_msg[:120]})")
            return None
        return _parse_ai_json_response(stdout)
    except subprocess.TimeoutExpired:
        try:
            proc.kill()
        except Exception:
            pass
        log_signal.emit(f"⚠️ [Gemini CLI] Quá thời gian chờ phản hồi ({timeout_sec}s).")
        return None
    except Exception as e:
        log_signal.emit(f"⚠️ [AI Fallback] Lỗi thực thi: {str(e)[:120]}")
        return None


def diagnose_and_assist_tiktok_sync(page, step_desc, log_signal, email=None, password=None):
    """Dùng AI (Antigravity CLI agy.exe / Gemini) chẩn đoán & xử lý màn hình TikTok đang lỗi/kẹt trên GPM Chrome."""
    try:
        dom_snapshot = page.evaluate("""() => {
            const isVisible = (el) => {
                if (!el) return false;
                const s = window.getComputedStyle(el);
                if (s.display === 'none' || s.visibility === 'hidden' || s.opacity === '0') return false;
                const r = el.getBoundingClientRect();
                return r.width > 0 && r.height > 0;
            };
            const buildSelector = (el) => {
                if (el.id) return '#' + CSS.escape(el.id);
                const e2e = el.getAttribute('data-e2e');
                if (e2e) return `${el.tagName.toLowerCase()}[data-e2e="${e2e}"]`;
                const testId = el.getAttribute('data-testid');
                if (testId) return `${el.tagName.toLowerCase()}[data-testid="${testId}"]`;
                const name = el.getAttribute('name');
                if (name) return `${el.tagName.toLowerCase()}[name="${name}"]`;
                return el.tagName.toLowerCase();
            };
            const elements = [];
            for (const el of Array.from(document.querySelectorAll('button, input, a, [role="button"], [role="dialog"]'))) {
                if (!isVisible(el)) continue;
                const type = el.getAttribute('type') || '';
                if (type === 'hidden') continue;
                elements.push({
                    tag: el.tagName.toLowerCase(),
                    type: type,
                    selector: buildSelector(el),
                    text: type === 'password' ? '***' : (el.innerText || el.value || '').trim().slice(0, 80),
                    placeholder: el.getAttribute('placeholder') || ''
                });
                if (elements.length >= 30) break;
            }
            return {
                url: window.location.href.slice(0, 200),
                title: document.title || '',
                visible_text: (document.body ? document.body.innerText : '').trim().slice(0, 1600),
                elements: elements
            };
        }""")
    except Exception:
        return None

    res = call_gemini_cli_sync(f"TikTok GPM ({step_desc})", dom_snapshot, log_signal, timeout_sec=50)
    if not res:
        return None

    diagnosis = res.get("diagnosis", "Không xác định rõ tình huống trên TikTok")
    action = (res.get("action") or "wait").lower().strip()
    selector = (res.get("selector") or "").strip()
    next_selector = (res.get("next_selector") or "").strip()
    value_type = (res.get("value_type") or "none").lower().strip()
    log_signal.emit(f"🤖 [AI Phân tích TikTok]: {diagnosis}")

    if action == "click" and selector:
        # Chỉ click các nút điều hướng/gửi mã/bỏ qua thông thường, tuyệt đối không can thiệp captcha
        if "captcha" not in selector.lower() and "captcha" not in diagnosis.lower():
            try:
                loc = page.locator(selector).first
                if loc.count() > 0 and loc.is_visible():
                    loc.click(timeout=4000, force=True)
                    log_signal.emit(f"🤖 [AI TikTok] Đã tự động bấm nút '{selector}'")
                    return {"action": "acted", "diagnosis": diagnosis}
            except Exception:
                pass
    elif action == "fill_and_next" and selector:
        fill_val = email if value_type == "email" else (password if value_type == "password" else "")
        if fill_val:
            try:
                inp = page.locator(selector).first
                if inp.count() > 0 and inp.is_visible():
                    inp.click(force=True, timeout=2000)
                    inp.fill("")
                    inp.fill(fill_val)
                    log_signal.emit(f"🤖 [AI TikTok] Đã điền {value_type} vào '{selector}'")
                    if next_selector:
                        nxt = page.locator(next_selector).first
                        if nxt.count() > 0 and nxt.is_visible():
                            nxt.click(timeout=4000, force=True)
                            log_signal.emit(f"🤖 [AI TikTok] Đã bấm nút tiếp theo '{next_selector}'")
                    return {"action": "acted", "diagnosis": diagnosis}
            except Exception:
                pass
    return {"action": action, "diagnosis": diagnosis}


async def run_gemini_cli_fallback(page, step_name, email, password, recovery_list, log_signal, pause_event):
    """Chụp DOM hiện tại, nhờ Gemini CLI chẩn đoán và thực thi hành động đề xuất trên Playwright."""
    await pause_event.wait()
    snapshot = await extract_dom_snapshot_for_gemini(page)
    result = await asyncio.to_thread(call_gemini_cli_sync, step_name, snapshot, log_signal)
    if not result:
        return "none"

    diagnosis = result.get("diagnosis", "Không rõ tình huống")
    action = (result.get("action") or "wait").lower().strip()
    selector = (result.get("selector") or "").strip()
    next_selector = (result.get("next_selector") or "").strip()
    value_type = (result.get("value_type") or "none").lower().strip()

    log_signal.emit(f"🤖 [Gemini CLI Chẩn đoán]: {diagnosis} | Hành động: {action}")

    if action == "error":
        return "error"

    if action == "click" and selector:
        try:
            loc = page.locator(selector).first
            if await loc.count() > 0:
                await loc.scroll_into_view_if_needed()
                await loc.click(timeout=5000, force=True)
                log_signal.emit(f"🤖 [Gemini CLI] Đã bấm vào '{selector}'")
                save_gemini_learned_rule(snapshot.get("title", ""), snapshot.get("url", ""), "click", selector, diagnosis=diagnosis)
                log_signal.emit("💾 [Gemini CLI] Đã lưu luật HTML mới để lần sau tự chạy ngay!")
                await asyncio.sleep(2)
                return "acted"
        except Exception as e:
            log_signal.emit(f"⚠️ [Gemini CLI] Không click được '{selector}': {str(e)[:80]}")
        return "none"

    if action == "fill_and_next" and selector:
        fill_val = ""
        if value_type == "email":
            fill_val = email
        elif value_type == "password":
            fill_val = password
        elif value_type == "recovery_email" and recovery_list:
            # Nếu trên trang có email che sao (du*****@...), ưu tiên chọn đúng mail khớp 2 chữ đầu
            vis_txt = (snapshot.get("visible_text") or "").lower()
            m_mask = re.search(r'([a-z0-9._%+-]+?)\*+@([a-z0-9.-]+)', vis_txt)
            chosen_rec = recovery_list[0]
            if m_mask:
                p2 = m_mask.group(1)[:2]
                for r in recovery_list:
                    r_em = r.split('|')[0].strip().lower() if '|' in r else r.strip().lower()
                    if r_em.startswith(p2):
                        chosen_rec = r
                        break
            fill_val = chosen_rec.split('|')[0].strip() if '|' in chosen_rec else chosen_rec.strip()

        if fill_val:
            try:
                inp = page.locator(selector).first
                await inp.click(timeout=3000)
                await inp.fill("")
                await inp.fill(fill_val)
                log_signal.emit(f"🤖 [Gemini CLI] Đã điền {value_type} vào '{selector}'")
                await asyncio.sleep(0.5)
                if next_selector:
                    nxt = page.locator(next_selector).first
                    if await nxt.count() > 0:
                        await nxt.click(timeout=5000, force=True)
                        log_signal.emit(f"🤖 [Gemini CLI] Đã bấm nút tiếp theo '{next_selector}'")
                save_gemini_learned_rule(snapshot.get("title", ""), snapshot.get("url", ""), "fill_and_next", selector, next_selector=next_selector, value_type=value_type, diagnosis=diagnosis)
                log_signal.emit("💾 [Gemini CLI] Đã lưu luật HTML mới để lần sau tự chạy ngay!")
                await asyncio.sleep(2)
                return "acted"
            except Exception as e:
                log_signal.emit(f"⚠️ [Gemini CLI] Lỗi khi điền '{selector}': {str(e)[:80]}")
        return "none"

    return "wait"


_ACTIVE_TMP_GPM_PROFILES = set()

def _cleanup_all_outlook_tmp_gpm(gpm_base, log_cb=None):
    """Đóng và xóa toàn bộ profile GPM tạm dùng để lấy Outlook/OAuth2 (tiền tố OUTLOOK_TMP_ hoặc _tmp_hm_)."""
    base = get_gpm_base_url(gpm_base or "http://127.0.0.1:13600")
    cleaned = 0
    seen_ids = set()

    # 1. Xóa các profile đang được track trong bộ nhớ
    for g_base, g_pid, g_name in list(_ACTIVE_TMP_GPM_PROFILES):
        _ACTIVE_TMP_GPM_PROFILES.discard((g_base, g_pid, g_name))
        seen_ids.add(g_pid)
        try:
            requests.get(f"{g_base}/api/v3/profiles/close/{g_pid}", timeout=5)
        except Exception:
            pass
        try:
            requests.get(f"{g_base}/api/v3/profiles/delete/{g_pid}?mode=2", timeout=5)
            cleaned += 1
        except Exception:
            pass

    # 2. Quét trên GPM API để lọc sạch mọi profile thừa có tên bắt đầu bằng OUTLOOK_TMP_ / _tmp_hm_
    try:
        resp = requests.get(f"{base}/api/v3/profiles?per_page=200", timeout=8)
        if resp.status_code == 200:
            items = resp.json().get("data") or []
            for p in items:
                pname = str(p.get("name") or "")
                pid = p.get("id")
                if pid and pid not in seen_ids and (pname.startswith("OUTLOOK_TMP_") or pname.startswith("_tmp_hm_")):
                    seen_ids.add(pid)
                    try:
                        requests.get(f"{base}/api/v3/profiles/close/{pid}", timeout=5)
                    except Exception:
                        pass
                    try:
                        requests.get(f"{base}/api/v3/profiles/delete/{pid}?mode=2", timeout=5)
                        cleaned += 1
                    except Exception:
                        pass
    except Exception:
        pass

    if cleaned > 0 and log_cb:
        log_cb(f"🧹 [GPM Tạm] Đã đóng và dọn sạch {cleaned} profile Outlook tạm (OUTLOOK_TMP_*) trên GPM.")
    return cleaned

async def _run_single_account_session(raw_input_str, email, password, recovery_list, log_signal, result_signal, pause_event, close_after_oauth=False, manual_otp_wait=False):
    await pause_event.wait()
    if isinstance(recovery_list, str):
        recovery_list = [recovery_list] if recovery_list.strip() else []
    elif not recovery_list:
        recovery_list = []

    # Nếu cuối dòng tài khoản đầu vào có sẵn email khôi phục dạng ...@... (khác email đăng nhập) -> dùng thẳng không cần lọc!
    pinned_tail_recovery = None
    raw_parts_chk = [p.strip() for p in (raw_input_str or "").split('|') if p.strip()]
    if len(raw_parts_chk) >= 2:
        tail_candidate = raw_parts_chk[-1]
        if re.match(r'^[^@\s]+@[^@\s]+\.[^@\s]+$', tail_candidate) and tail_candidate.lower() != (email or "").strip().lower():
            matched_full = None
            for r in recovery_list:
                r_em = r.split('|')[0].strip() if '|' in r else r.strip()
                if r_em.lower() == tail_candidate.lower():
                    matched_full = r
                    break
            pinned_tail_recovery = matched_full if matched_full else tail_candidate
            recovery_list = [pinned_tail_recovery]
            log_signal.emit(f"🎯 [Email Khôi Phục Sẵn] Phát hiện email khôi phục ở cuối dòng nick: {tail_candidate} -> Nhập thẳng không cần lọc!")

    CLIENT_ID = "b849bc72-dc2c-492f-b087-71e84e926496"
    REDIRECT_URI = "https://login.microsoftonline.com/common/oauth2/nativeclient"
    SCOPES = "offline_access https://graph.microsoft.com/Mail.Read https://graph.microsoft.com/User.Read https://outlook.office.com/IMAP.AccessAsUser.All"
    
    TARGET_URL = f"https://login.microsoftonline.com/common/oauth2/v2.0/authorize?client_id={CLIENT_ID}&response_type=code&redirect_uri={REDIRECT_URI}&response_mode=query&scope={SCOPES.replace(' ', '%20')}&prompt=consent"

    # 1. Bật ExpressVPN Việt Nam trước khi mở GPM Chrome (giống luồng OTP + GPM)
    await pause_event.wait()
    exp_ctl = r"C:\Program Files\ExpressVPN\expressvpnctl.exe"
    if os.path.isfile(exp_ctl):
        cmd_path = r'cd /d "C:\Program Files\ExpressVPN" && .\expressvpnctl'
        try:
            st_cur = subprocess.run(f'{cmd_path} status', shell=True, capture_output=True, text=True, timeout=8)
            low_cur = (st_cur.stdout or "").lower()
            if "connected to vietnam" not in low_cur:
                log_signal.emit("🌐 [VPN VN] Đang ngắt VPN cũ và chuyển ExpressVPN sang IP Việt Nam (vietnam)...")
                subprocess.run(f'{cmd_path} disconnect', shell=True, capture_output=True, timeout=15)
                for _ in range(12):
                    await asyncio.sleep(0.8)
                    st_d = subprocess.run(f'{cmd_path} status', shell=True, capture_output=True, text=True, timeout=8)
                    low_d = (st_d.stdout or "").lower()
                    if "not connected" in low_d or "disconnected" in low_d:
                        break
                await asyncio.sleep(1.0)
                subprocess.run(f'{cmd_path} connect "vietnam"', shell=True, capture_output=True, timeout=20)
                vpn_ok = False
                for _ in range(8):
                    await pause_event.wait()
                    await asyncio.sleep(2)
                    res_st = subprocess.run(f'{cmd_path} status', shell=True, capture_output=True, text=True, timeout=8)
                    low_st = (res_st.stdout or "").lower()
                    if ("connected to " in low_st or "connectionstate: connected" in low_st) and "disconnected" not in low_st and "disconnecting" not in low_st:
                        vpn_ok = True
                        break
                if vpn_ok:
                    await asyncio.sleep(1.5)
                    log_signal.emit("🌍 [VPN VN] Đã kết nối ExpressVPN Việt Nam thành công!")
                else:
                    log_signal.emit("⚠️ [VPN VN] ExpressVPN phản hồi chậm, tiếp tục mở GPM...")
            else:
                log_signal.emit("🌍 [VPN VN] ExpressVPN đã đang ở IP Việt Nam.")
        except Exception as ve:
            log_signal.emit(f"⚠️ [VPN VN] Không thể kiểm tra ExpressVPN ({str(ve)[:60]}), tiếp tục mở GPM...")

    # 2. Mượn GPM API tạo 1 profile tạm -> mở Chrome GPM -> chạy Bước 1-2 qua WebSocket CDP sạch (0% Playwright)
    gpm_base = "http://127.0.0.1:13600"
    try:
        cfg_file = os.path.join(os.path.dirname(os.path.abspath(__file__)), "gui_config.json")
        if os.path.isfile(cfg_file):
            with open(cfg_file, "r", encoding="utf-8") as cf:
                cfg_gpm = json.load(cf).get("gpm_api_url", "").strip()
                if cfg_gpm:
                    gpm_base = get_gpm_base_url(cfg_gpm)
    except Exception:
        pass

    tmp_gpm_name = f"OUTLOOK_TMP_{int(time.time())}_{random.randint(100, 999)}"
    log_signal.emit(f"⚡ [GPM Tạm] Đang tạo profile tạm '{tmp_gpm_name}' trên GPM ({gpm_base})...")
    tmp_gpm_id = create_single_gpm_profile(gpm_base, tmp_gpm_name, group="All")
    if not tmp_gpm_id:
        raise RuntimeError(f"Không tạo được profile tạm trên GPM ({gpm_base}). Hãy kiểm tra GPMLogin đang chạy!")
    _ACTIVE_TMP_GPM_PROFILES.add((gpm_base, tmp_gpm_id, tmp_gpm_name))

    remote_debug_addr = None
    try:
        start_resp = requests.get(f"{gpm_base}/api/v3/profiles/start/{tmp_gpm_id}", params={"win_pos": "10,10", "win_size": "480,760"}, timeout=20).json()
        if not start_resp.get("success") or not start_resp.get("data"):
            raise RuntimeError(f"GPM không khởi động được profile tạm: {start_resp.get('message', start_resp)}")
        remote_debug_addr = start_resp["data"].get("remote_debugging_address")
        if not remote_debug_addr:
            raise RuntimeError("GPM không trả về remote_debugging_address.")
        log_signal.emit(f"✅ [GPM Tạm] Đã mở Chrome GPM '{tmp_gpm_name}' ({remote_debug_addr}) -> Chạy luồng gốc từ Bước 1...")
    except Exception:
        _ACTIVE_TMP_GPM_PROFILES.discard((gpm_base, tmp_gpm_id, tmp_gpm_name))
        try:
            requests.get(f"{gpm_base}/api/v3/profiles/close/{tmp_gpm_id}", timeout=5)
        except Exception:
            pass
        try:
            requests.get(f"{gpm_base}/api/v3/profiles/delete/{tmp_gpm_id}?mode=2", timeout=5)
        except Exception:
            pass
        raise

    async with async_playwright() as p:
        browser = None
        for _ in range(15):
            try:
                browser = await p.chromium.connect_over_cdp(f"http://{remote_debug_addr}", timeout=4000)
                if browser:
                    break
            except Exception:
                await asyncio.sleep(0.5)
        if not browser:
            _ACTIVE_TMP_GPM_PROFILES.discard((gpm_base, tmp_gpm_id, tmp_gpm_name))
            try:
                requests.get(f"{gpm_base}/api/v3/profiles/close/{tmp_gpm_id}", timeout=5)
                requests.get(f"{gpm_base}/api/v3/profiles/delete/{tmp_gpm_id}?mode=2", timeout=5)
            except Exception:
                pass
            raise RuntimeError(f"Không kết nối được Playwright CDP tới GPM ({remote_debug_addr}).")
        context = browser.contexts[0]
        page = context.pages[0]

        stealth_script = """
        (() => {
            if (window.PublicKeyCredential) {
                window.PublicKeyCredential.isUserVerifyingPlatformAuthenticatorAvailable = () => Promise.resolve(false);
                if (window.PublicKeyCredential.isConditionalMediationAvailable) {
                    window.PublicKeyCredential.isConditionalMediationAvailable = () => Promise.resolve(false);
                }
            }
            if (window.navigator && window.navigator.credentials) {
                window.navigator.credentials.create = () => Promise.reject(new DOMException("The user canceled the operation.", "NotAllowedError"));
                window.navigator.credentials.get = () => Promise.reject(new DOMException("The user canceled the operation.", "NotAllowedError"));
            }
        })();
        """
        try:
            await context.add_init_script(stealth_script)
            await page.evaluate(stealth_script)
        except Exception:
            pass

        async def safe_page_content(pg, retries=5, delay=0.5):
            for _ in range(retries):
                try:
                    return await pg.content()
                except Exception:
                    await asyncio.sleep(delay)
            return ""

        async def is_hit_something_went_wrong(pg):
            try:
                # Nếu đang ở các trang hoặc phần tử xác thực hợp lệ thì KHÔNG phải lỗi
                if (
                    "identity/confirm" in pg.url.lower()
                    or await pg.locator("#iSelectProof, #iProofOptions, input#iProofEmail, #iVerifyCode, input#iOttText, input[id^='codeEntry-'], [data-testid='tile'], [role='group'][aria-label*='Send a code']").count() > 0
                ):
                    return False
                
                title = (await pg.title()).lower()
                if "something went wrong" in title:
                    return True

                vis_text = await pg.evaluate("""() => {
                    return (document.body ? document.body.innerText : '').toLowerCase();
                }""")
                if (
                    "something went wrong" in vis_text
                    or "we can't complete your request right now" in vis_text
                ):
                    return True
            except Exception:
                pass
            return False

        try:
            # ==========================================
            # BƯỚC 1: NHẬP TÀI KHOẢN & BẤM NEXT (Tư duy gốc v1.6.2 trên Chrome GPM)
            # ==========================================
            await pause_event.wait()
            log_signal.emit(f"🚀 [Bước 1] Nạp trang đăng nhập cho: {email}")
            await page.goto(TARGET_URL, timeout=60000)

            await page.wait_for_selector("input[type='email']", state="visible")
            await page.fill("input[type='email']", email)
            await page.locator("#idSIButton9, button[type='submit']").first.click()
            await asyncio.sleep(2)

            pwd_selector = "input[type='password'], #i0118"

            # ==========================================
            # BƯỚC 2: CHECK KHUNG NHẬP PASS / CLICK USER NẾU KẸT
            # ==========================================
            log_signal.emit(f"🔍 [Bước 2] Kiểm tra khung nhập mật khẩu...")
            for _ in range(8):
                await asyncio.sleep(1)
                content = await safe_page_content(page)

                if "verify your email" in content.lower() or await page.get_by_role("button", name="Use your password").count() > 0:
                    break
                if await page.is_visible(pwd_selector):
                    break

                if await page.locator(f"text='{email}'").count() > 0:
                    log_signal.emit(f"🖱️ Không thấy ô pass, đang click vào tên user...")
                    try:
                        await page.locator(f"text='{email}'").first.click(timeout=3000)
                        await asyncio.sleep(2)
                    except:
                        pass
                    break

            # Xử lý nếu kẹt ở màn hình Verify your email có nút "Use your password"
            content_check = await safe_page_content(page)
            if "verify your email" in content_check.lower() or await page.get_by_role("button", name="Use your password").count() > 0:
                if await page.get_by_role("button", name="Use your password").count() > 0:
                    log_signal.emit(f"🛡️ Phát hiện màn hình xác thực, đang bấm 'Use your password'...")
                    try:
                        await page.get_by_role("button", name="Use your password").click(timeout=5000)
                        await asyncio.sleep(2)
                    except:
                        pass

            # NHẬP MẬT KHẨU (chỉ điền nếu có ô mật khẩu, không điền nhầm vào ô Verify your email)
            if await page.is_visible(pwd_selector):
                log_signal.emit(f"🔑 Đang điền mật khẩu...")
                await page.wait_for_selector(pwd_selector, state="visible", timeout=15000)
                await asyncio.sleep(1)
                await page.fill(pwd_selector, password)
                log_signal.emit(f"✍️ Đã điền xong mật khẩu.")
                await page.locator(pwd_selector).first.click(force=True, no_wait_after=True)
                await page.locator(pwd_selector).first.press("Enter")

                try:
                    await page.locator("#idSIButton9, button[type='submit']").first.click(timeout=2000, force=True)
                except:
                    pass
                await asyncio.sleep(3)

            # ==========================================
            # BƯỚC 3: CHECK KHUNG BẢO MẬT / THÊM EMAIL KHÔI PHỤC & OTP / PASSKEY
            # ==========================================
            used_recovery_email = recovery_list[0].split('|')[0].strip() if recovery_list else ""
            log_signal.emit(f"🛡️ [Bước 3] Kiểm tra khung bảo mật / email khôi phục...")
            if manual_otp_wait:
                log_signal.emit("✋ [Chờ xác minh tay] Đến bước email khôi phục/OTP! Bạn hãy tự chọn email & nhập mã trên Chrome — tool đang tự động soi để bắt OAuth2 ngay khi bạn đăng nhập vào được!")
            step3_stuck_iters = 0
            for _ in range(35):
                if manual_otp_wait:
                    break
                await pause_event.wait()
                await asyncio.sleep(1)
                content = await safe_page_content(page)
                if not content:
                    continue
                content_lower = content.lower()

                # Check nếu hiện màn hình lỗi "Something went wrong." của Microsoft
                if await is_hit_something_went_wrong(page):
                    failed_rec = recovery_list[0] if recovery_list else None
                    log_signal.emit("🛑 [Microsoft] Phát hiện màn hình lỗi 'Something went wrong.' Đang tắt Chrome để đổi email khôi phục và chạy lại...")
                    raise MicrosoftSessionResetException("Dính lỗi 'Something went wrong' tại Bước 3", failed_recovery=failed_rec)

                # Check nếu hiện màn hình Passkey (FIDO) / Windows Hello (tránh so khớp nhầm script tag)
                is_passkey_screen = (
                    "fido" in page.url.lower()
                    or "setting up your passkey" in content_lower
                    or "create a passkey" in content_lower
                    or "save a passkey" in content_lower
                    or "sign in with a passkey" in content_lower
                )
                if is_passkey_screen:
                    log_signal.emit("🛡️ Phát hiện màn hình Passkey, đang tự động bấm Cancel / Skip để bỏ qua...")
                    try:
                        btn_cancel = page.locator("button:has-text('Cancel'), input[value='Cancel'], #idBtn_Back, button:has-text('Hủy'), button:has-text('Skip'), a:has-text('Skip'), a:has-text('Cancel')")
                        if await btn_cancel.count() > 0:
                            await btn_cancel.first.click(timeout=3000)
                            await asyncio.sleep(2)
                            continue
                    except Exception as e:
                        log_signal.emit(f"⚠️ Thử bấm Cancel Passkey: {e}")

                # ==========================================================
                # TRƯỜNG HỢP 1 - NHÁNH 2: Màn hình "Help us protect your account" / identity/confirm (dropdown iProofOptions & input iProofEmail)
                # ==========================================================
                is_identity_confirm_screen = (
                    "identity/confirm" in page.url.lower()
                    or await page.locator("#iSelectProof, #iProofOptions, input#iProofEmail").count() > 0
                    or await page.locator("#iVerifyCode, input#iOttText").count() > 0
                )
                if is_identity_confirm_screen:
                    log_signal.emit("🛡️ [Trường hợp 1 - Nhánh 2] Phát hiện màn hình xác thực 'Help us protect your account' (identity/confirm)...")
                    if not recovery_list:
                        log_signal.emit("⚠️ Không có email khôi phục nào trong danh sách!")
                        break

                    # 1. Trích xuất 2 ký tự đầu từ text hiển thị hoặc option trong #iProofOptions
                    proof_text = ""
                    try:
                        if await page.locator("#iProofOptions").count() > 0:
                            proof_text = await page.locator("#iProofOptions").inner_text()
                    except Exception:
                        pass
                    if not proof_text:
                        try:
                            proof_text = await page.locator("#iSelectProof, #pageControlHost, #maincontent").first.inner_text()
                        except Exception:
                            pass
                    if not proof_text:
                        proof_text = content

                    m = re.search(r'([a-zA-Z0-9._%+-]+?)\*+@([a-zA-Z0-9.-]+)', proof_text)
                    matched_recoveries = []
                    if pinned_tail_recovery:
                        matched_recoveries = [pinned_tail_recovery]
                        log_signal.emit(f"🎯 [Dùng thẳng Email Khôi Phục] Nhập trực tiếp: {pinned_tail_recovery.split('|')[0].strip()}")
                    elif m:
                        masked_prefix = m.group(1).lower().strip()
                        masked_domain = m.group(2).lower().strip()
                        prefix_2 = masked_prefix[:2]
                        log_signal.emit(f"🔍 [Nhánh 2] Nhận diện email nhận mã: {masked_prefix}*****@{masked_domain} -> Lọc theo 2 chữ cái đầu: '{prefix_2}'")

                        for r in recovery_list:
                            r_email = r.split('|')[0].strip().lower() if '|' in r else r.strip().lower()
                            if r_email.startswith(prefix_2):
                                matched_recoveries.append(r)

                        log_signal.emit(f"📋 Tìm thấy {len(matched_recoveries)}/{len(recovery_list)} email khôi phục bắt đầu bằng '{prefix_2}'")

                    if not matched_recoveries:
                        matched_recoveries = recovery_list[:]

                    recovery_verified = False
                    for rec_idx, cur_recovery in enumerate(matched_recoveries):
                        cur_email = cur_recovery.split('|')[0].strip() if '|' in cur_recovery else cur_recovery.strip()
                        log_signal.emit(f"📧 [Nhánh 2 - Email {rec_idx+1}/{len(matched_recoveries)}] Thử xác thực với email: {cur_email}")

                        # 1. Nếu đang ở màn hình nhập code (Page 2), bấm "Use a different verification option" để về Page 1
                        is_on_code_page = (
                            await page.is_visible("input#iOttText, input[name='iOttText'], #iVerifyCode")
                            or "enter your security code" in (await safe_page_content(page)).lower()
                        )
                        if is_on_code_page:
                            log_signal.emit("🔙 Đang ở trang nhập code, bấm 'Use a different verification option' để quay lại...")
                            await page.evaluate("""() => {
                                const links = Array.from(document.querySelectorAll('a, button, span, [role="button"]'));
                                for (const l of links) {
                                    const t = (l.textContent || '').trim().toLowerCase();
                                    if (t.includes('use a different verification option') || t.includes('different verification option')) {
                                        l.scrollIntoView();
                                        l.click();
                                        return true;
                                    }
                                }
                                const alt = document.getElementById('iVerifyCodeAlternate') || document.getElementById('bannerBackButton');
                                if (alt) { alt.click(); return true; }
                                return false;
                            }""")
                            try:
                                diff_loc = page.locator("a:has-text('Use a different verification option'), a:has-text('different verification'), #iVerifyCodeAlternate, #bannerBackButton").first
                                if await diff_loc.is_visible():
                                    await diff_loc.click(force=True, timeout=3000)
                            except Exception:
                                pass
                            await asyncio.sleep(2)

                        # 2. Đảm bảo đang ở màn hình nhập email khôi phục (#iProofEmail)
                        try:
                            await page.wait_for_selector("input#iProofEmail, input[name='iProofEmail']", state="visible", timeout=10000)
                        except Exception:
                            log_signal.emit("⚠️ Không tìm thấy ô nhập email khôi phục (input#iProofEmail), thử tiếp...")
                            continue

                        # Đảm bảo dropdown chọn option Email
                        try:
                            sel = page.locator("#iProofOptions")
                            if await sel.count() > 0 and await sel.is_visible():
                                await page.evaluate("""() => {
                                    const s = document.getElementById('iProofOptions');
                                    if (!s) return;
                                    for (let opt of s.options) {
                                        if (opt.value.includes('OTT||') || opt.text.toLowerCase().includes('email')) {
                                            s.value = opt.value;
                                            s.dispatchEvent(new Event('change', { bubbles: true }));
                                            break;
                                        }
                                    }
                                }""")
                        except Exception:
                            pass

                        # 3. Điền cur_email vào input#iProofEmail
                        email_inp = page.locator("input#iProofEmail, input[name='iProofEmail']").first
                        await email_inp.click()
                        await email_inp.fill("")
                        await email_inp.fill(cur_email)
                        await asyncio.sleep(0.5)

                        # 4. Bấm nút Next (#iSelectProofAction)
                        btn_next = page.locator("#iSelectProofAction, input[type='submit'][value='Next'], button[type='submit'], input[value='Next']").first
                        await btn_next.click(timeout=10000)
                        await asyncio.sleep(2)

                        # 5. Kiểm tra lỗi Something went wrong hoặc lỗi email không khớp
                        vis_err = await page.evaluate("() => (document.body ? document.body.innerText : '').toLowerCase()")
                        if (
                            "something went wrong" in vis_err
                            or "we can't complete your request right now" in vis_err
                        ):
                            log_signal.emit(f"🛑 [Microsoft] Dính lỗi 'Something went wrong' khi gửi mã cho email {cur_email}.")
                            raise MicrosoftSessionResetException("Dính lỗi Something went wrong tại Nhánh 2", failed_recovery=cur_recovery)

                        input_err = ""
                        try:
                            err_div = page.locator("#iProofInputError, #iSelectProofError, .alert-error").first
                            if await err_div.is_visible():
                                input_err = (await err_div.inner_text()).strip()
                        except Exception:
                            pass

                        if input_err and ("doesn't match" in input_err.lower() or "not valid" in input_err.lower()):
                            log_signal.emit(f"⚠️ Email '{cur_email}' không khớp với tài khoản ({input_err}). Thử email tiếp theo...")
                            continue

                        # 6. Chờ màn hình nhập code xuất hiện (#iOttText)
                        code_input_appeared = False
                        for _ in range(12):
                            await pause_event.wait()
                            if (
                                await page.is_visible("input#iOttText, input[name='iOttText'], #iVerifyCode")
                                or "enter your security code" in (await safe_page_content(page)).lower()
                            ):
                                code_input_appeared = True
                                break
                            await asyncio.sleep(1)

                        if not code_input_appeared:
                            log_signal.emit(f"⚠️ Chưa mở được trang nhập mã OTP cho email {cur_email}. Thử lại...")
                            continue

                        # 7. Quét OTP 5 lần trên cur_recovery
                        log_signal.emit(f"⏳ Đang đợi OTP về hộp thư {cur_email} (kiểm tra 5 lần)...")
                        otp_code = None
                        for poll_attempt in range(5):
                            await pause_event.wait()
                            log_signal.emit(f"🔍 [Lần {poll_attempt+1}/5] Quét hộp thư {cur_email} tìm OTP...")
                            otp_code = await asyncio.to_thread(get_single_outlook_otp, cur_recovery, 60)
                            if otp_code:
                                log_signal.emit(f"🎯 Bắt được mã OTP từ email '{cur_email}': {otp_code}")
                                break
                            await asyncio.sleep(3.5)

                        # 8. Xử lý kết quả OTP
                        if otp_code:
                            otp_digits = str(otp_code).strip()
                            log_signal.emit(f"🔑 Đang điền OTP {otp_digits} vào ô mã bảo mật...")
                            ott_input = page.locator("input#iOttText, input[name='iOttText'], input[type='tel'], input[name='otc']").first
                            await ott_input.fill("")
                            await ott_input.fill(otp_digits)
                            await asyncio.sleep(0.5)

                            btn_verify = page.locator("#iVerifyCodeAction, input[type='submit'], button[type='submit'], #iNext, #idSIButton9").first
                            if await btn_verify.is_visible():
                                await btn_verify.click(timeout=10000)

                            used_recovery_email = cur_email
                            log_signal.emit(f"✅ Đã điền mã OTP thành công từ email {cur_email}!")
                            await asyncio.sleep(4)
                            recovery_verified = True
                            break
                        else:
                            # Quá 5 lần không có OTP -> Bấm nút 'Use a different verification option'
                            log_signal.emit(f"⚠️ Email {cur_email} không có OTP sau 5 lần kiểm tra. Đang bấm 'Use a different verification option' để thử email khác...")
                            await page.evaluate("""() => {
                                const links = Array.from(document.querySelectorAll('a, button, span, [role="button"]'));
                                for (const l of links) {
                                    const t = (l.textContent || '').trim().toLowerCase();
                                    if (t.includes('use a different verification option') || t.includes('different verification option')) {
                                        l.scrollIntoView();
                                        l.click();
                                        return true;
                                    }
                                }
                                const alt = document.getElementById('iVerifyCodeAlternate') || document.getElementById('bannerBackButton');
                                if (alt) { alt.click(); return true; }
                                return false;
                            }""")
                            try:
                                diff_loc = page.locator("a:has-text('Use a different verification option'), a:has-text('different verification'), #iVerifyCodeAlternate, #bannerBackButton").first
                                if await diff_loc.is_visible():
                                    await diff_loc.click(force=True, timeout=3000)
                            except Exception:
                                pass
                            await asyncio.sleep(2.5)

                    if recovery_verified:
                        break
                    else:
                        failed_rec = matched_recoveries[0] if matched_recoveries else None
                        log_signal.emit("❌ Đã thử tất cả các email khôi phục phù hợp nhưng không email nào có mã OTP.")
                        raise MicrosoftSessionResetException("Đã thử hết email khôi phục mà không có OTP tại Nhánh 2", failed_recovery=failed_rec)

                # ==========================================================
                # TRƯỜNG HỢP 1 - NHÁNH 1: XỬ LÝ MÀN HÌNH "Almost there" / "Send a code to du*****@..."
                # ==========================================================
                is_almost_there_screen = (
                    "almost there" in content_lower
                    or "just one more step to verify it" in content_lower
                    or await page.locator("span[role='button']:has-text('Send a code'), [data-testid='tile'], [role='group'][aria-label*='Send a code']").count() > 0
                )
                if is_almost_there_screen:
                    log_signal.emit("🛡️ Phát hiện màn hình xác thực 'Almost there' (Send a code)...")
                    if not recovery_list:
                        log_signal.emit("⚠️ Không có email khôi phục nào trong danh sách!")
                        break

                    # Lấy text hiển thị để nhận diện email che (ví dụ: du*****@hotmail.com)
                    tile_text = ""
                    try:
                        tile_text = await page.locator("span[role='button']:has-text('Send a code'), [data-testid='tile'], [role='group'][aria-label*='Send a code']").first.inner_text()
                    except Exception:
                        pass
                    if not tile_text:
                        try:
                            tile_text = await page.locator("[role='group'][aria-label*='Send a code']").first.get_attribute("aria-label") or ""
                        except Exception:
                            pass
                    if not tile_text:
                        tile_text = content_lower

                    # Trích xuất 2 chữ cái đầu (ví dụ: 'du' từ du*****@hotmail.com)
                    m = re.search(r'Send a code to\s+([a-zA-Z0-9._%+-]+?)\*+@([a-zA-Z0-9.-]+)', tile_text, re.I)
                    if not m:
                        m = re.search(r'([a-zA-Z0-9._%+-]+?)\*+@([a-zA-Z0-9.-]+)', tile_text)

                    matched_recoveries = []
                    if pinned_tail_recovery:
                        matched_recoveries = [pinned_tail_recovery]
                        log_signal.emit(f"🎯 [Dùng thẳng Email Khôi Phục] Nhập trực tiếp: {pinned_tail_recovery.split('|')[0].strip()}")
                    elif m:
                        masked_prefix = m.group(1).lower().strip()
                        masked_domain = m.group(2).lower().strip()
                        prefix_2 = masked_prefix[:2]  # Lấy đúng 2 ký tự đầu theo yêu cầu của Sếp
                        log_signal.emit(f"🔍 Nhận diện email nhận mã: {masked_prefix}*****@{masked_domain} -> Lọc theo 2 chữ cái đầu: '{prefix_2}'")

                        # Quét tất cả tài khoản trong danh sách khôi phục có 2 chữ cái đầu giống VÀ đúng domain (tránh @gmail.com khớp nhầm @hotmail.com)
                        for r in recovery_list:
                            r_email = r.split('|')[0].strip().lower() if '|' in r else r.strip().lower()
                            if r_email.startswith(prefix_2) and (not masked_domain or r_email.endswith("@" + masked_domain)):
                                matched_recoveries.append(r)

                        log_signal.emit(f"📋 Tìm thấy {len(matched_recoveries)}/{len(recovery_list)} email khôi phục khớp '{prefix_2}***@{masked_domain}'")
                        if not matched_recoveries:
                            log_signal.emit(f"✋ Email nhận mã là '{masked_prefix}***@{masked_domain}' (không nằm trong danh sách Hotmail) -> Đứng chờ bạn nhập mã tay & tự động soi bắt OAuth2!")
                            manual_otp_wait = True
                            break

                    if not matched_recoveries:
                        matched_recoveries = recovery_list[:]

                    recovery_verified = False

                    # Thử tuần tự từng email trong danh sách khớp 2 ký tự đầu
                    for rec_idx, cur_recovery in enumerate(matched_recoveries):
                        cur_email = cur_recovery.split('|')[0].strip() if '|' in cur_recovery else cur_recovery.strip()
                        has_live_tok = await asyncio.to_thread(get_graph_access_token_quick, cur_recovery)
                        if not has_live_tok and not pinned_tail_recovery:
                            log_signal.emit(f"⏭️ [Hết hạn OAuth2] Bỏ qua '{cur_email}' vì token đã hết hạn (hãy vào '📋 Danh Sách Email -> 🔄 Lấy Lại OAuth2 Hết Hạn' để gia hạn)!")
                            continue
                        log_signal.emit(f"📧 [Email {rec_idx+1}/{len(matched_recoveries)}] Thử xác thực với email: {cur_email}")

                        # 1. Đảm bảo đang ở màn hình Send a code (nếu đang ở màn hình OTP thì bấm Back)
                        is_on_otp_or_confirm = (
                            await page.is_visible("input[id^='codeEntry-']")
                            or await page.is_visible("input[type='tel'], input[name='otc'], input[id*='otc'], input[id*='Code']")
                            or await page.is_visible("input#iProofEmail, input[type='email']")
                        )
                        if is_on_otp_or_confirm:
                            log_signal.emit("🔙 Đang bấm nút Back để quay lại danh sách chọn gửi mã...")
                            await page.evaluate("""() => {
                                const b = document.getElementById('back-button') || document.querySelector('[data-testid="leftArrowIcon"]') || document.querySelector('button[aria-label="Back"]');
                                if (b) {
                                    b.scrollIntoView();
                                    b.click();
                                }
                            }""")
                            try:
                                back_loc = page.locator("#back-button, button[data-testid='leftArrowIcon'], button[aria-label='Back']").first
                                if await back_loc.count() > 0:
                                    await back_loc.click(force=True, timeout=3000)
                            except Exception:
                                pass
                            await asyncio.sleep(2)

                        # 2. Bấm vào thẻ "Send a code to du*****@..."
                        log_signal.emit("👉 Đang bấm vào thẻ 'Send a code'...")
                        for click_round in range(2):
                            await page.evaluate("""() => {
                                const spans = Array.from(document.querySelectorAll('span[role="button"], span.fui-Link'));
                                for (const s of spans) {
                                    if ((s.textContent || '').toLowerCase().includes('send a code')) {
                                        s.scrollIntoView();
                                        s.focus();
                                        ['pointerdown', 'mousedown', 'pointerup', 'mouseup', 'click'].forEach(evtType => {
                                            s.dispatchEvent(new MouseEvent(evtType, { bubbles: true, cancelable: true, view: window }));
                                        });
                                        s.click();
                                        return;
                                    }
                                }
                                const card = document.querySelector('[data-testid="tile"]') || document.querySelector('[role="group"][aria-label*="Send a code"]');
                                if (card) {
                                    card.scrollIntoView();
                                    card.focus();
                                    ['pointerdown', 'mousedown', 'pointerup', 'mouseup', 'click'].forEach(evtType => {
                                        card.dispatchEvent(new MouseEvent(evtType, { bubbles: true, cancelable: true, view: window }));
                                    });
                                    card.click();
                                }
                            }""")

                            try:
                                tile_btn = page.locator("span[role='button']:has-text('Send a code'), [data-testid='tile'], [role='group'][aria-label*='Send a code']").first
                                if await tile_btn.count() > 0:
                                    await tile_btn.scroll_into_view_if_needed()
                                    await tile_btn.click(force=True, timeout=3000)
                            except Exception:
                                pass

                            await asyncio.sleep(2)
                            if (
                                await page.is_visible("input[id^='codeEntry-']")
                                or await page.is_visible("input[type='tel'], input[name='otc'], input[id*='otc'], input[id*='Code']")
                                or await page.is_visible("input#iProofEmail, input[type='email']")
                            ):
                                break

                        # 3. Kiểm tra nếu có ô xác nhận lại email khôi phục thì điền cur_email
                        email_confirm_input = page.locator("input#iProofEmail, input[type='email'], input[id^='floatingLabelInput'], input.fui-Input__input").first
                        if await email_confirm_input.is_visible():
                            log_signal.emit(f"✍️ Đang nhập email xác nhận: {cur_email}")
                            await email_confirm_input.fill("")
                            await email_confirm_input.fill(cur_email)
                            await asyncio.sleep(0.5)
                            btn_next = page.locator("button[data-testid='primaryButton'], button[type='submit'], #iSelectProofAction, input[value='Send code'], button:has-text('Send code'), button:has-text('Next')").first
                            if await btn_next.is_visible():
                                await btn_next.click(timeout=10000)
                                await asyncio.sleep(2)

                        # 4. Chờ màn hình nhập OTP xuất hiện
                        otp_appeared = False
                        hit_sww = False
                        for _ in range(12):
                            await pause_event.wait()
                            if (
                                await page.is_visible("input[id^='codeEntry-']")
                                or await page.is_visible("input[type='tel'], input[name='otc'], input[id*='otc'], input[id*='Code']")
                            ):
                                otp_appeared = True
                                break
                            vis_c = await page.evaluate("() => (document.body ? document.body.innerText : '').toLowerCase()")
                            if (
                                "something went wrong" in vis_c 
                                or "we can't complete your request right now" in vis_c 
                            ):
                                hit_sww = True
                                break
                            await asyncio.sleep(1)

                        if hit_sww:
                            log_signal.emit(f"🛑 [Microsoft] Dính lỗi 'Something went wrong' khi gửi mã cho email {cur_email}.")
                            raise MicrosoftSessionResetException("Dính lỗi Something went wrong khi bấm Send a code", failed_recovery=cur_recovery)

                        if not otp_appeared:
                            log_signal.emit(f"⚠️ Chưa mở được ô OTP cho email {cur_email}, bấm Back để thử email khác...")
                            await page.evaluate("""() => {
                                const b = document.getElementById('back-button') || document.querySelector('[data-testid="leftArrowIcon"]') || document.querySelector('button[aria-label="Back"]');
                                if (b) b.click();
                            }""")
                            await asyncio.sleep(2)
                            continue

                        # 5. Kiểm tra OTP đúng 5 lần trên cur_recovery (nếu dùng email cuối dòng không có OAuth2 -> đứng chờ nhập tay)
                        if not has_live_tok and pinned_tail_recovery:
                            used_recovery_email = cur_email
                            log_signal.emit(f"✋ Đã nhập & gửi mã tới {cur_email} (chưa có OAuth2 tự đọc) -> Đứng chờ bạn nhập mã OTP tay & tự soi bắt OAuth2!")
                            manual_otp_wait = True
                            recovery_verified = True
                            break
                        log_signal.emit(f"⏳ Đang đợi OTP về hộp thư {cur_email} (kiểm tra 5 lần)...")
                        otp_code = None
                        for poll_attempt in range(5):
                            await pause_event.wait()
                            log_signal.emit(f"🔍 [Lần {poll_attempt+1}/5] Quét hộp thư {cur_email} tìm OTP...")
                            otp_code = await asyncio.to_thread(get_single_outlook_otp, cur_recovery, 60)
                            if otp_code:
                                log_signal.emit(f"🎯 Bắt được mã OTP từ email '{cur_email}': {otp_code}")
                                break
                            await asyncio.sleep(3.5)

                        # 6. Nếu có mã OTP -> Điền vào và hoàn tất!
                        if otp_code:
                            otp_digits = str(otp_code).strip()
                            fluent_otp_inputs = page.locator("input[id^='codeEntry-']")
                            fluent_count = await fluent_otp_inputs.count()
                            if fluent_count > 0:
                                log_signal.emit(f"🔑 Đang điền OTP {otp_digits} vào {fluent_count} ô...")
                                for idx, d in enumerate(otp_digits[:fluent_count]):
                                    await page.fill(f"#codeEntry-{idx}", d)
                            else:
                                single_otp_input = page.locator("input[type='tel'], input[name='otc'], input[id*='otc'], input[id*='Code']").first
                                await single_otp_input.fill("")
                                await single_otp_input.fill(otp_digits)
                                btn_submit = page.locator("button[data-testid='primaryButton'], button[type='submit'], #iNext, #idSIButton9").first
                                if await btn_submit.is_visible():
                                    await btn_submit.click(timeout=10000)

                            used_recovery_email = cur_email
                            log_signal.emit(f"✅ Đã điền mã OTP thành công từ email {cur_email}!")
                            await asyncio.sleep(4)
                            recovery_verified = True
                            break
                        else:
                            # 7. Quá 5 lần không có OTP -> Bấm nút Back để thử email tiếp theo
                            log_signal.emit(f"⚠️ Email {cur_email} không có OTP sau 5 lần kiểm tra. Đang bấm nút Back để thử email tiếp theo...")
                            await page.evaluate("""() => {
                                const b = document.getElementById('back-button') || document.querySelector('[data-testid="leftArrowIcon"]') || document.querySelector('button[aria-label="Back"]');
                                if (b) {
                                    b.scrollIntoView();
                                    ['pointerdown', 'mousedown', 'pointerup', 'mouseup', 'click'].forEach(evtType => {
                                        b.dispatchEvent(new MouseEvent(evtType, { bubbles: true, cancelable: true, view: window }));
                                    });
                                    b.click();
                                }
                            }""")
                            try:
                                back_loc = page.locator("#back-button, button[data-testid='leftArrowIcon'], button[aria-label='Back']").first
                                if await back_loc.count() > 0:
                                    await back_loc.click(force=True, timeout=3000)
                            except Exception:
                                pass
                            await asyncio.sleep(2.5)

                    if recovery_verified:
                        break
                    else:
                        failed_rec = matched_recoveries[0] if matched_recoveries else None
                        log_signal.emit("❌ Đã thử tất cả các email khôi phục phù hợp nhưng không email nào có mã OTP.")
                        raise MicrosoftSessionResetException("Đã thử hết email khôi phục mà không có OTP", failed_recovery=failed_rec)

                # Luồng Microsoft Fluent mới có thể đổi chữ nút theo từng bước:
                # 1) Help protect your account -> Add email
                # 2) Add an email address -> nhập email -> Next (trước đây là Add email)
                # 3) Enter your code -> 6 ô OTP tách rời
                # Luồng Microsoft Fluent mới:
                # 1) Help protect your account -> Add email
                # 2) Add an email address -> nhập email (id floatingLabelInputX / .fui-Input__input) -> Next
                # 3) Enter your code -> 6 ô OTP tách rời (#codeEntry-0 .. 5)
                fluent_email_selector = "input[id^='floatingLabelInput'], input.fui-Input__input, input[type='email'], input[aria-describedby*='validationMessage']"
                new_recovery_input = page.locator(fluent_email_selector).first
                new_primary_button = page.locator("button[data-testid='primaryButton'], button[type='submit']").first
                is_new_recovery_flow = (
                    "help protect your account" in content.lower()
                    or "add an email address" in content.lower()
                    or await new_recovery_input.count() > 0
                )

                if is_new_recovery_flow:
                    log_signal.emit("🛡️ Phát hiện luồng bảo mật Fluent mới...")
                    if not recovery_list:
                        log_signal.emit("⚠️ Không có email khôi phục nào trong danh sách! Đang dừng đợi bạn thao tác tay...")
                        manual_otp_wait = True
                        break

                    # Kiểm tra gợi ý email nhận mã trên màn hình (trừ khi nick đã có sẵn email khôi phục ở cuối dòng thì nhập thẳng)
                    candidate_recoveries = list(recovery_list)
                    if pinned_tail_recovery:
                        candidate_recoveries = [pinned_tail_recovery]
                        log_signal.emit(f"🎯 [Dùng thẳng Email Khôi Phục] Nhập trực tiếp: {pinned_tail_recovery.split('|')[0].strip()}")
                    else:
                        vis_hint_txt = await page.evaluate("() => (document.body ? document.body.innerText : '')")
                        m_hint = re.search(r'([a-zA-Z0-9._%+-]+)\*+@([a-zA-Z0-9.-]+)', vis_hint_txt)
                        if m_hint:
                            h_prefix = m_hint.group(1).lower()
                            h_domain = m_hint.group(2).lower()
                            matched_rec = [
                                r for r in recovery_list
                                if (r.split('|')[0].strip().lower().startswith(h_prefix)
                                    and r.split('|')[0].strip().lower().endswith(f"@{h_domain}"))
                            ]
                            if not matched_rec:
                                log_signal.emit(f"⚠️ [Không khớp Email] Microsoft yêu cầu '{h_prefix}***@{h_domain}' nhưng danh sách hiện có không có email nào khớp!")
                                log_signal.emit("✋ [Dừng đợi tay] Giữ nguyên Chrome GPM để bạn tự xử lý/nhập mã — tool sẽ tự bắt OAuth2 ngay khi bạn qua bước này!")
                                manual_otp_wait = True
                                break
                            candidate_recoveries = matched_rec
                            log_signal.emit(f"🔍 Nhận diện email khôi phục: {h_prefix}***@{h_domain} -> Khớp {len(candidate_recoveries)}/{len(recovery_list)} email.")

                    recovery_success = False
                    for rec_idx, cur_recovery in enumerate(candidate_recoveries):
                        rec_email = cur_recovery.split('|')[0].strip() if '|' in cur_recovery else cur_recovery.strip()
                        if not rec_email:
                            continue

                        log_signal.emit(f"📧 [Email {rec_idx+1}/{len(recovery_list)}] Thử email khôi phục: {rec_email}")
                        try:
                            vis_c = await page.evaluate("() => (document.body ? document.body.innerText : '').toLowerCase()")
                            if (
                                "something went wrong" in vis_c 
                                or "we can't complete your request right now" in vis_c 
                            ):
                                log_signal.emit(f"🛑 [Microsoft] Màn hình bị lỗi 'Something went wrong' với email {rec_email}. Đang tắt Chrome để đổi email...")
                                raise MicrosoftSessionResetException(f"Dính lỗi 'Something went wrong' khi gửi email {rec_email}", failed_recovery=cur_recovery)

                            # Ở trang Help protect, nếu chưa thấy ô nhập email thì bấm Add email để mở
                            cur_input = page.locator(fluent_email_selector).first
                            if not await cur_input.is_visible():
                                add_email_button = page.get_by_role(
                                    "button", name=re.compile(r"Add email", re.I)
                                )
                                if await add_email_button.count() > 0:
                                    await add_email_button.first.click(timeout=10000)
                                    try:
                                        await page.wait_for_selector(
                                            fluent_email_selector,
                                            state="visible",
                                            timeout=15000
                                        )
                                    except Exception:
                                        pass

                            # Đảm bảo ô input đã sẵn sàng trên DOM và điền email
                            await page.wait_for_selector(fluent_email_selector, state="visible", timeout=10000)
                            target_input = page.locator(fluent_email_selector).first
                            await target_input.click()
                            await target_input.fill("")
                            await target_input.fill(rec_email)
                            await asyncio.sleep(0.3)

                            # Kiểm tra nếu React chưa nhận giá trị thì gõ từng phím
                            val_check = await target_input.input_value()
                            if val_check != rec_email:
                                await target_input.press_sequentially(rec_email, delay=30)
                                await asyncio.sleep(0.3)

                            # Bấm nút Next (primaryButton)
                            submit_btn = page.locator("button[data-testid='primaryButton'], button[type='submit']").first
                            await submit_btn.wait_for(state="visible", timeout=10000)
                            await submit_btn.click(timeout=10000)

                            # Chờ xem có xuất hiện ô OTP không hoặc bị dính Something went wrong
                            otp_appeared = False
                            hit_sww = False
                            for _ in range(15):
                                await pause_event.wait()
                                if await page.is_visible("input[id^='codeEntry-']"):
                                    otp_appeared = True
                                    break
                                vis_check = await page.evaluate("() => (document.body ? document.body.innerText : '').toLowerCase()")
                                if (
                                    "something went wrong" in vis_check 
                                    or "we can't complete your request right now" in vis_check 
                                ):
                                    hit_sww = True
                                    break
                                await asyncio.sleep(1)

                            if hit_sww:
                                log_signal.emit(f"🛑 [Microsoft] Bị dính lỗi 'Something went wrong' khi gửi email {rec_email}. Đang tắt Chrome để đổi email...")
                                raise MicrosoftSessionResetException(f"Dính lỗi 'Something went wrong' khi gửi email {rec_email}", failed_recovery=cur_recovery)

                            if not otp_appeared:
                                log_signal.emit(f"⚠️ Email {rec_email} không xuất hiện ô OTP. Đang tắt Chrome để chuyển email...")
                                raise MicrosoftSessionResetException(f"Không xuất hiện ô OTP cho email {rec_email}", failed_recovery=cur_recovery)

                            log_signal.emit(f"⏳ Đang đợi OTP cho email {rec_email}...")
                            otp_code = get_outlook_otp_via_api(cur_recovery, log_signal)
                            if otp_code:
                                otp_digits = str(otp_code).strip()
                                otp_inputs = page.locator("input[id^='codeEntry-']")
                                input_count = await otp_inputs.count()
                                if len(otp_digits) != input_count:
                                    raise RuntimeError(
                                        f"OTP có {len(otp_digits)} số nhưng trang yêu cầu {input_count} số"
                                    )

                                for index, digit in enumerate(otp_digits):
                                    await page.fill(f"#codeEntry-{index}", digit)

                                used_recovery_email = rec_email
                                log_signal.emit(f"✅ Đã điền OTP vào 6 ô từ email {rec_email} thành công.")
                                await asyncio.sleep(4)
                                recovery_success = True
                                break
                            else:
                                log_signal.emit(f"❌ Không lấy được OTP cho email: {rec_email}. Đang đổi sang email khác...")
                                raise MicrosoftSessionResetException(f"Không lấy được OTP cho email {rec_email}", failed_recovery=cur_recovery)
                        except MicrosoftSessionResetException:
                            raise
                        except Exception as e:
                            log_signal.emit(f"⚠️ Lỗi xử lý email {rec_email}: {str(e)}")
                            break

                    if recovery_success:
                        break

                    if not recovery_success:
                        log_signal.emit("⚠️ Đã thử hết danh sách email khôi phục.")
                    break
                 
                # Kiểm tra nếu dính màn hình bắt buộc nhập email khôi phục ("Let's protect your account")
                if "protect your account" in content.lower() or await page.is_visible("#EmailAddress"):
                    log_signal.emit(f"🛡️ Phát hiện yêu cầu thêm email khôi phục (giao diện cũ)...")
                    if not recovery_list:
                        log_signal.emit("⚠️ Không có email khôi phục nào trong danh sách!")
                        break

                    recovery_success = False
                    for rec_idx, cur_recovery in enumerate(recovery_list):
                        rec_email = cur_recovery.split('|')[0].strip() if '|' in cur_recovery else cur_recovery.strip()
                        if not rec_email:
                            continue

                        log_signal.emit(f"📧 [Email {rec_idx+1}/{len(recovery_list)}] Thử email khôi phục: {rec_email}")
                        try:
                            vis_c = await page.evaluate("() => (document.body ? document.body.innerText : '').toLowerCase()")
                            if (
                                "something went wrong" in vis_c 
                                or "we can't complete your request right now" in vis_c 
                            ):
                                log_signal.emit(f"🛑 [Microsoft] Đang ở trang 'Something went wrong'. Đang tắt Chrome để đổi email...")
                                raise MicrosoftSessionResetException(f"Dính lỗi 'Something went wrong' khi gửi email {rec_email}", failed_recovery=cur_recovery)

                            await page.wait_for_selector("#EmailAddress", state="visible", timeout=10000)
                            await page.fill("#EmailAddress", "")
                            await page.fill("#EmailAddress", rec_email)
                            await asyncio.sleep(1)
                            await page.click("#iNext")
                            await asyncio.sleep(3)
                            
                            # Chờ ô nhập OTP hoặc dính Something went wrong
                            otp_appeared = False
                            hit_sww = False
                            for _ in range(8):
                                await pause_event.wait()
                                if await page.is_visible("input[type='tel'], input[name='otc'], input[id*='otc']"):
                                    otp_appeared = True
                                    break
                                vis_check = await page.evaluate("() => (document.body ? document.body.innerText : '').toLowerCase()")
                                if (
                                    "something went wrong" in vis_check 
                                    or "we can't complete your request right now" in vis_check 
                                ):
                                    hit_sww = True
                                    break
                                await asyncio.sleep(1)

                            if hit_sww:
                                log_signal.emit(f"🛑 [Microsoft] Bị dính lỗi 'Something went wrong' khi gửi email {rec_email}. Đang tắt Chrome để đổi email...")
                                raise MicrosoftSessionResetException(f"Dính lỗi 'Something went wrong' khi gửi email {rec_email}", failed_recovery=cur_recovery)

                            if not otp_appeared:
                                log_signal.emit(f"⚠️ Email {rec_email} không mở được ô nhập OTP. Đang tắt Chrome để đổi email...")
                                raise MicrosoftSessionResetException(f"Không mở được ô nhập OTP cho email {rec_email}", failed_recovery=cur_recovery)

                            # Bắt mã OTP
                            log_signal.emit(f"⏳ Đang đợi mã OTP từ email: {rec_email}...")
                            otp_code = get_outlook_otp_via_api(cur_recovery, log_signal)
                            if otp_code:
                                await page.fill("input[type='tel'], input[name='otc'], input[id*='otc']", otp_code)
                                await page.click("#iNext, #idSIButton9")
                                await asyncio.sleep(3)
                                recovery_success = True
                                used_recovery_email = rec_email
                                log_signal.emit(f"✅ Đã điền OTP thành công cho email: {rec_email}")
                                break
                            else:
                                log_signal.emit(f"❌ Không lấy được OTP cho email: {rec_email}. Đang đổi sang email khác...")
                                raise MicrosoftSessionResetException(f"Không lấy được OTP cho email {rec_email}", failed_recovery=cur_recovery)
                        except MicrosoftSessionResetException:
                            raise
                        except Exception as e:
                            log_signal.emit(f"⚠️ Lỗi thử email {rec_email}: {str(e)}")
                            break

                    if recovery_success:
                        break

                    if not recovery_success:
                        log_signal.emit("⚠️ Đã thử hết danh sách email khôi phục.")
                    break

                if "code=" in page.url or await page.is_visible("button[data-testid='appConsentPrimaryButton'], button:has-text('Accept')") or "consent" in page.url.lower():
                    break

                step3_stuck_iters += 1
                if step3_stuck_iters == 2:
                    if await try_apply_gemini_learned_rules(page, email, password, recovery_list, log_signal):
                        step3_stuck_iters = 0
                        continue
                if step3_stuck_iters in (8, 18, 28):
                    log_signal.emit(f"🤖 [Gemini CLI] Bước 3 bị kẹt/delay {step3_stuck_iters}s -> Gọi Gemini CLI phân tích tình huống...")
                    ai_res = await run_gemini_cli_fallback(
                        page, "Bước 3 (Bảo mật / Xác minh)", email, password, recovery_list, log_signal, pause_event
                    )
                    if ai_res == "acted":
                        step3_stuck_iters = 0
                        continue
                    elif ai_res == "error":
                        break

            # ==========================================
            # BƯỚC 4: XỬ LÝ MÀN HÌNH CẤP QUYỀN (ACCEPT / SKIP) LẤY OAUTH2
            # ==========================================
            if (not manual_otp_wait) and "oauth20_authorize" not in page.url.lower() and "nativeclient" not in page.url.lower() and "code=" not in page.url:
                try:
                    await page.goto(TARGET_URL, timeout=60000)
                    await asyncio.sleep(1.5)
                except Exception:
                    pass
            log_signal.emit(f"🧭 [Bước 4] Đang tự động soi màn hình cấp quyền (Accept/Skip) & Auth Code để lấy OAuth2...")
            sel_accept = "button[data-testid='appConsentPrimaryButton'], button:has-text('Accept'), button:has-text('Chấp nhận'), input[value='Accept']"
            sel_skip = "a#iShowSkip, .internal-link:has-text('Skip for now')"
            sel_stay = "#idSIButton9, #acceptButton, button[type='submit']"

            b4_loops = 480 if manual_otp_wait else 25
            for i in range(b4_loops):
                await pause_event.wait()
                await asyncio.sleep(0.5)
                if "code=" in page.url: break
                if manual_otp_wait and i > 0 and i % 30 == 0:
                    log_signal.emit(f"👀 [Đang soi OAuth2] Vẫn đang chờ bạn nhập xong mã khôi phục ({i // 2}/240s)...")
                
                try:
                    # Cuộn xuống đáy để đảm bảo nhìn thấy nút Accept
                    await page.evaluate("window.scrollTo(0, document.body.scrollHeight);")
                    await asyncio.sleep(0.5)

                    # Check nếu bị dính màn hình lỗi "Something went wrong"
                    vis_b4 = await page.evaluate("() => (document.body ? document.body.innerText : '').toLowerCase()")
                    if (
                        "something went wrong" in vis_b4 
                        or "we can't complete your request right now" in vis_b4 
                    ):
                        failed_rec = recovery_list[0] if recovery_list else None
                        log_signal.emit("🛑 [Microsoft] Phát hiện màn hình lỗi 'Something went wrong' tại Bước 4. Đang tắt Chrome để đổi email và chạy lại...")
                        raise MicrosoftSessionResetException("Dính lỗi 'Something went wrong' tại Bước 4", failed_recovery=failed_rec)

                    # Bỏ qua màn hình Passkey nếu xuất hiện ở bước này
                    if "fido" in page.url.lower() or "setting up your passkey" in vis_b4 or "create a passkey" in vis_b4:
                        btn_cancel = page.locator("button:has-text('Cancel'), input[value='Cancel'], #idBtn_Back, button:has-text('Hủy'), a:has-text('Cancel')")
                        if await btn_cancel.count() > 0:
                            await btn_cancel.first.click(timeout=3000)
                            await asyncio.sleep(1.5)
                            continue

                    accept_loc = page.locator(sel_accept).first
                    if await accept_loc.count() > 0 and await accept_loc.is_visible():
                        log_signal.emit(f"📝 Đã thấy bảng Accept, đang bấm...")
                        await accept_loc.click(timeout=5000)
                        await asyncio.sleep(2) 
                        continue
                    
                    if await page.is_visible(sel_skip):
                        log_signal.emit(f"🛡️ Nhấn Skip for now...")
                        await page.click(sel_skip, force=True)
                        await asyncio.sleep(2) 
                        continue 
                except MicrosoftSessionResetException:
                    raise
                except Exception:
                    continue
                
                stay_loc = page.locator(sel_stay).first
                if await stay_loc.count() > 0 and await stay_loc.is_visible():
                    btn_text = (await stay_loc.inner_text()).strip()
                    if btn_text in ["Yes", "Có", "Next", "Tiếp theo", "Tiếp tục"]:
                        await stay_loc.click()
                        continue

                if (not manual_otp_wait) and i in (8, 16):
                    log_signal.emit(f"🤖 [Gemini CLI] Bước 4 bị kẹt ở vòng {i} -> Gọi Gemini CLI phân tích màn hình...")
                    ai_res = await run_gemini_cli_fallback(
                        page, "Bước 4 (Cấp quyền / Stay signed in)", email, password, recovery_list, log_signal, pause_event
                    )
                    if ai_res == "acted":
                        continue
                    elif ai_res == "error":
                        break

            # LẤY CODE VÀ ĐỔI REFRESH TOKEN
            log_signal.emit(f"⏳ Đợi Redirect lấy Auth Code...")
            try:
                await page.wait_for_url("**/nativeclient?code=*", timeout=25000)
                final_url = page.url
            except Exception:
                log_signal.emit(f"🤖 [Gemini CLI] Quá thời gian chờ Auth Code -> Gọi Gemini CLI kiểm tra màn hình đang kẹt...")
                ai_res = await run_gemini_cli_fallback(
                    page, "Chờ Redirect lấy Auth Code", email, password, recovery_list, log_signal, pause_event
                )
                if ai_res == "acted":
                    try:
                        await page.wait_for_url("**/nativeclient?code=*", timeout=15000)
                        final_url = page.url
                    except Exception:
                        log_signal.emit(f"❌ Không bắt được URL chứa Code.")
                        return
                else:
                    log_signal.emit(f"❌ Không bắt được URL chứa Code.")
                    return

            if "code=" in final_url:
                auth_code = final_url.split("code=")[1].split("&")[0]
                auth_code = urllib.parse.unquote(auth_code) 
                log_signal.emit(f"✅ Đã bốc được Auth Code.")

                log_signal.emit(f"🔄 Đang đổi sang Refresh Token...")
                payload = {
                    "client_id": CLIENT_ID,
                    "scope": "offline_access https://graph.microsoft.com/Mail.Read",
                    "code": auth_code,
                    "redirect_uri": REDIRECT_URI,
                    "grant_type": "authorization_code"
                }

                response = requests.post(
                    "https://login.microsoftonline.com/common/oauth2/v2.0/token", 
                    data=payload, 
                    timeout=15
                )
                
                res_data = response.json()
                refresh_token = res_data.get('refresh_token')

                if refresh_token:
                    # Tự động cắt bỏ token cũ nhưng giữ lại thời gian tạo acc / ghi chú ở cuối nếu có
                    parts = [p.strip() for p in raw_input_str.split('|') if p.strip()]
                    _, _, email_idx = extract_email_and_password(raw_input_str)
                    uuid_re = re.compile(r'^[a-fA-F0-9]{8}-[a-fA-F0-9]{4}-[a-fA-F0-9]{4}-[a-fA-F0-9]{4}-[a-fA-F0-9]{12}$')
                    extra_tail = []

                    if email_idx != -1 and (email_idx + 1 < len(parts)):
                        base_parts = parts[:email_idx + 2]
                        base_str = "|".join(base_parts)
                        for p_tail in parts[email_idx + 2:]:
                            # Bỏ qua token cũ, client_id cũ, và email khôi phục cũ -> giữ lại thời gian tạo acc ở cuối
                            if p_tail.startswith("M.") or len(p_tail) > 50 or uuid_re.match(p_tail) or ("@" in p_tail and "." in p_tail):
                                continue
                            extra_tail.append(p_tail)
                    else:
                        base_str = raw_input_str.strip()

                    final_result = f"{base_str}|{refresh_token}|{CLIENT_ID}"
                    if extra_tail:
                        final_result = f"{final_result}|{'|'.join(extra_tail)}"
                    if used_recovery_email:
                        final_result = f"{final_result}|{used_recovery_email}"
                    log_signal.emit(f"💾 LẤY THÀNH CÔNG:")
                    result_signal.emit(final_result)

                    if close_after_oauth:
                        log_signal.emit("⚡ [Auto A→Z] Đã lưu OAuth2 thành công -> Tự động đóng Chrome phụ để chuyển sang mở GPM...")
                        return
                    
                    log_signal.emit(f"🌐 Đang mở Outlook.com để load giao diện hộp thư...")
                    try:
                        await page.goto("https://outlook.live.com/mail/0/", timeout=60000, wait_until="domcontentloaded")
                    except Exception:
                        # ERR_ABORTED thường do Outlook redirect SSO sang OWA, hoàn toàn bình thường
                        pass
                    log_signal.emit(f"🛑 Đã vào Outlook thành công. Trình duyệt đứng im tại đây.")
                    
                    while True:
                        await pause_event.wait()
                        await asyncio.sleep(1)
                else:
                    error_desc = res_data.get('error_description', 'Lỗi không xác định')
                    log_signal.emit(f"❌ Microsoft từ chối: {error_desc}")

        except MicrosoftSessionResetException:
            raise
        except Exception as e:
            log_signal.emit(f"⚠️ Lỗi trong trình duyệt: {str(e)[:50]}")
        finally:
            _ACTIVE_TMP_GPM_PROFILES.discard((gpm_base, tmp_gpm_id, tmp_gpm_name))
            try:
                requests.get(f"{gpm_base}/api/v3/profiles/close/{tmp_gpm_id}", timeout=5)
            except Exception:
                pass
            try:
                requests.get(f"{gpm_base}/api/v3/profiles/delete/{tmp_gpm_id}?mode=2", timeout=5)
            except Exception:
                pass
            log_signal.emit(f"🧹 [GPM Tạm] Đã đóng và xóa sạch profile tạm '{tmp_gpm_name}'.")


async def process_single_account(raw_input_str, email, password, recovery_list, log_signal, result_signal, pause_event, recovery_changed_signal=None, worker=None, close_after_oauth=False, manual_otp_wait=False):
    await pause_event.wait()
    if isinstance(recovery_list, str):
        current_recovery_list = [recovery_list] if recovery_list.strip() else []
    elif not recovery_list:
        current_recovery_list = []
    else:
        current_recovery_list = list(recovery_list)

    attempt_round = 1
    while True:
        if worker and getattr(worker, "_is_stopped", False):
            log_signal.emit("🛑 Đã dừng tiến trình theo yêu cầu của người dùng.")
            return

        await pause_event.wait()
        
        current_active = current_recovery_list[0].split('|')[0].strip() if current_recovery_list else "None"
        if attempt_round > 1:
            log_signal.emit(f"🔄 [Vòng lặp lần {attempt_round}] Đang mở Chrome mới với email khôi phục đã ghim: {current_active}...")
            await asyncio.sleep(2)

        try:
            await _run_single_account_session(raw_input_str, email, password, current_recovery_list, log_signal, result_signal, pause_event, close_after_oauth=close_after_oauth, manual_otp_wait=manual_otp_wait)
            return
        except MicrosoftSessionResetException as ms_err:
            if worker and getattr(worker, "_is_stopped", False):
                return

            log_signal.emit(f"🛑 [Reset Chrome] {str(ms_err)}. Đã đóng hoàn toàn trình duyệt Chrome cũ.")
            failed_target = ms_err.failed_recovery or (current_recovery_list[0] if current_recovery_list else None)

            # Xoay danh sách: Đẩy email lỗi xuống cuối, ghim email tiếp theo lên đầu vĩnh viễn (lưu file + cập nhật GUI)
            new_list = rotate_and_save_recovery_email(
                failed_recovery=failed_target,
                log_signal=log_signal,
                recovery_changed_signal=recovery_changed_signal
            )
            if new_list:
                current_recovery_list = new_list

            next_active = current_recovery_list[0].split('|')[0].strip() if current_recovery_list else ""
            log_signal.emit(f"📌 [Ghim Email Tiếp Theo] Đã ghim vĩnh viễn: '{next_active}'. Tiếp tục vòng lặp tự động vô tận...")
            attempt_round += 1
            if attempt_round > 2:
                log_signal.emit("🛑 [Dừng an toàn] Đã thử tối đa 2 vòng lặp nhưng vẫn không nhận được OTP hợp lệ (kiểm tra lại các email khôi phục bị hết hạn OAuth2 hoặc không khớp).")
                return
            await asyncio.sleep(2)
            continue
        except Exception as e:
            log_signal.emit(f"⚠️ Lỗi xử lý tài khoản: {str(e)[:80]}")
            return

# --- WORKER CHẠY LUỒNG RIÊNG ---
class AutomationWorker(QThread):
    log_signal = pyqtSignal(str)
    result_signal = pyqtSignal(str)
    finished_signal = pyqtSignal()
    recovery_changed_signal = pyqtSignal(str)

    def __init__(self, target_acc, recovery_list, close_after_oauth=False):
        super().__init__()
        self.target_acc = target_acc
        self.close_after_oauth = close_after_oauth
        if isinstance(recovery_list, list):
            self.recovery_list = recovery_list
        elif recovery_list:
            self.recovery_list = [recovery_list]
        else:
            self.recovery_list = []
        self.recovery_acc = self.recovery_list[0] if self.recovery_list else ""
        self.loop = None
        self.pause_event = None
        self._is_stopped = False

    def run(self):
        email, password, email_idx = extract_email_and_password(self.target_acc)
        if not email:
            self.log_signal.emit("❌ Không nhận diện được email trong chuỗi nhập (cần chứa ký tự @ và .com)!")
            self.finished_signal.emit()
            return
        if not password:
            self.log_signal.emit(f"❌ Không tìm thấy mật khẩu email ở phía sau email '{email}'!")
            self.finished_signal.emit()
            return

        self.log_signal.emit(f"🎯 Nhận diện thành công -> Email: {email} | Mật khẩu: {password}")

        if sys.platform == "win32":
            try:
                asyncio.set_event_loop_policy(asyncio.WindowsProactorEventLoopPolicy())
            except Exception:
                pass
        loop = asyncio.new_event_loop()
        asyncio.set_event_loop(loop)
        self.loop = loop
        self.pause_event = asyncio.Event()
        self.pause_event.set() 

        try:
            loop.run_until_complete(process_single_account(
                self.target_acc, email, password, self.recovery_list, 
                self.log_signal, self.result_signal, self.pause_event,
                recovery_changed_signal=self.recovery_changed_signal,
                worker=self,
                close_after_oauth=self.close_after_oauth
            ))
        except asyncio.CancelledError:
            pass
        except Exception as e:
            if not self._is_stopped:
                import traceback
                tb = traceback.format_exc()
                self.log_signal.emit(f"❌ Lỗi luồng: {str(e)}")
                safe_print(f"Lỗi luồng chi tiết:\n{tb}")
        finally:
            try:
                loop.close()
            except Exception:
                pass
            self.finished_signal.emit()

    def pause(self):
        if self.loop and self.loop.is_running() and self.pause_event:
            try:
                self.loop.call_soon_threadsafe(self.pause_event.clear)
            except Exception:
                pass

    def resume(self):
        if self.loop and self.loop.is_running() and self.pause_event:
            try:
                self.loop.call_soon_threadsafe(self.pause_event.set)
            except Exception:
                pass

    def stop(self):
        self._is_stopped = True
        if self.loop and self.loop.is_running():
            try:
                if self.pause_event:
                    self.loop.call_soon_threadsafe(self.pause_event.set)
                def _cancel_all():
                    for task in asyncio.all_tasks(self.loop):
                        task.cancel()
                self.loop.call_soon_threadsafe(_cancel_all)
            except Exception:
                pass


# ========================================================
# HỘP THOẠI DANH SÁCH (RECOVERY & TIKTOK)
# ========================================================

def get_random_avatar():
    if not os.path.isdir(AVATARS_DIR):
        return None
    valid_exts = (".png", ".jpg", ".jpeg", ".webp")
    imgs = [os.path.join(AVATARS_DIR, f) for f in os.listdir(AVATARS_DIR) if f.lower().endswith(valid_exts)]
    return random.choice(imgs) if imgs else None

def get_random_nickname():
    nicks = load_nicknames()
    return random.choice(nicks) if nicks else None


class TargetAccountsDialog(QDialog):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Quản Lý Danh Sách Tài Khoản Cần Lấy")
        self.resize(720, 500)
        self.setStyleSheet("""
            QDialog { background-color: #121212; color: #ffffff; }
            QLabel { color: #e0e0e0; font-size: 13px; }
            QTextEdit { background-color: #1e1e1e; color: #81c784; border: 1px solid #333; border-radius: 4px; font-family: Consolas, monospace; font-size: 12px; }
            QPushButton { border-radius: 4px; padding: 8px 16px; font-weight: bold; }
        """)

        layout = QVBoxLayout(self)
        
        lbl_info = QLabel("<b>Nhập danh sách tài khoản cần lấy (mỗi dòng 1 tài khoản):</b><br>"
                          "<span style='color: #4fc3f7;'><b>Hỗ trợ mọi định dạng:</b><br>"
                          "• Định dạng đầy đủ (nhiều dấu gạch đứng |||||): <code>userid|mk_tiktok|email_hotmail|mk_hotmail|token_cũ|clientId|ngày</code><br>"
                          "• Định dạng đơn giản: <code>email_hotmail|mk_hotmail</code><br>"
                          "Tool sẽ <b>giữ nguyên 100% toàn bộ chuỗi gốc</b> của bạn, tự động bóc tách chính xác email và mật khẩu Hotmail để chạy!</span>")
        lbl_info.setWordWrap(True)
        layout.addWidget(lbl_info)

        self.text_edit = QTextEdit()
        accounts = load_target_accounts()
        self.text_edit.setPlainText("\n".join(accounts))
        layout.addWidget(self.text_edit)

        btn_layout = QHBoxLayout()
        self.btn_save = QPushButton("💾 Lưu Danh Sách")
        self.btn_save.setStyleSheet("background-color: #1565c0; color: white;")
        self.btn_save.clicked.connect(self.save_and_close)

        self.btn_cancel = QPushButton("Đóng")
        self.btn_cancel.setStyleSheet("background-color: #424242; color: white;")
        self.btn_cancel.clicked.connect(self.reject)

        btn_layout.addStretch()
        btn_layout.addWidget(self.btn_save)
        btn_layout.addWidget(self.btn_cancel)
        layout.addLayout(btn_layout)

    def save_and_close(self):
        content = self.text_edit.toPlainText().strip()
        lines = [clean_account_string(line.strip()) for line in content.splitlines() if line.strip() and not line.strip().startswith("#")]
        save_target_accounts(lines)
        QMessageBox.information(self, "Thông báo", f"Đã lưu thành công {len(lines)} tài khoản cần lấy!")
        self.accept()


class ResultsDialog(QDialog):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Danh Sách Toàn Bộ Kết Quả Đã Lấy (results.txt)")
        self.resize(800, 520)
        self.setStyleSheet("""
            QDialog { background-color: #121212; color: #ffffff; }
            QLabel { color: #e0e0e0; font-size: 13px; }
            QTextEdit { background-color: #1e1e1e; color: #81c784; border: 1px solid #333; border-radius: 4px; font-family: Consolas, monospace; font-size: 12px; }
            QPushButton { border-radius: 4px; padding: 8px 16px; font-weight: bold; }
        """)

        layout = QVBoxLayout(self)
        
        results = self.load_all_results()
        count_lbl = f"<b>Tổng số tài khoản đã lấy thành công: <span style='color: #4caf50;'>{len(results)}</span> kết quả</b>"
        layout.addWidget(QLabel(count_lbl))

        self.text_edit = QTextEdit()
        self.text_edit.setPlainText("\n".join(results))
        layout.addWidget(self.text_edit)

        btn_layout = QHBoxLayout()
        
        self.btn_copy_all = QPushButton("📋 Copy Tất Cả")
        self.btn_copy_all.setStyleSheet("background-color: #2e7d32; color: white;")
        self.btn_copy_all.clicked.connect(self.copy_all)

        self.btn_open_file = QPushButton("📁 Mở File .txt")
        self.btn_open_file.setStyleSheet("background-color: #1565c0; color: white;")
        self.btn_open_file.clicked.connect(self.open_file_in_editor)

        self.btn_clear = QPushButton("🗑️ Xóa Lịch Sử")
        self.btn_clear.setStyleSheet("background-color: #c62828; color: white;")
        self.btn_clear.clicked.connect(self.clear_results)

        self.btn_close = QPushButton("Đóng")
        self.btn_close.setStyleSheet("background-color: #424242; color: white;")
        self.btn_close.clicked.connect(self.accept)

        btn_layout.addWidget(self.btn_copy_all)
        btn_layout.addWidget(self.btn_open_file)
        btn_layout.addWidget(self.btn_clear)
        btn_layout.addStretch()
        btn_layout.addWidget(self.btn_close)
        layout.addLayout(btn_layout)

    def load_all_results(self):
        candidate_paths = [
            RESULTS_FILE,
            os.path.join(APP_DIR, "results.txt"),
            os.path.join(APP_DIR, "dist", "results.txt"),
            os.path.join(os.path.dirname(APP_DIR), "results.txt"),
            r"E:\Outh2 hotmail\results.txt",
            r"E:\Outh2 hotmail\dist\results.txt",
        ]
        for p in candidate_paths:
            if p and os.path.isfile(p):
                try:
                    with open(p, "r", encoding="utf-8") as f:
                        lines = [l.strip() for l in f if l.strip()]
                        if lines:
                            return lines
                except Exception:
                    pass
        return []

    def copy_all(self):
        text = self.text_edit.toPlainText().strip()
        if text:
            QApplication.clipboard().setText(text)
            QMessageBox.information(self, "Thông báo", "Đã copy toàn bộ kết quả vào bộ nhớ tạm!")
        else:
            QMessageBox.warning(self, "Thông báo", "Chưa có kết quả nào để copy!")

    def open_file_in_editor(self):
        target = RESULTS_FILE if os.path.isfile(RESULTS_FILE) else (r"E:\Outh2 hotmail\results.txt" if os.path.isfile(r"E:\Outh2 hotmail\results.txt") else None)
        if not target or not os.path.isfile(target):
            target = RESULTS_FILE
            try:
                with open(target, "w", encoding="utf-8") as f:
                    f.write(self.text_edit.toPlainText().strip())
            except Exception:
                pass
        try:
            if sys.platform == "win32":
                os.startfile(target)
            else:
                subprocess.run(["xdg-open", target])
        except Exception as e:
            QMessageBox.warning(self, "Lỗi", f"Không thể mở file: {e}")

    def clear_results(self):
        res = QMessageBox.question(self, "Xác nhận", "Bạn có chắc chắn muốn xóa toàn bộ lịch sử kết quả trong results.txt không?",
                                   QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No)
        if res == QMessageBox.StandardButton.Yes:
            candidate_paths = [
                RESULTS_FILE,
                os.path.join(APP_DIR, "results.txt"),
                os.path.join(APP_DIR, "dist", "results.txt"),
                os.path.join(os.path.dirname(APP_DIR), "results.txt"),
                r"E:\Outh2 hotmail\results.txt",
                r"E:\Outh2 hotmail\dist\results.txt",
            ]
            for p in candidate_paths:
                if p and os.path.isfile(p):
                    try:
                        with open(p, "w", encoding="utf-8") as f:
                            f.write("")
                    except Exception:
                        pass
            self.text_edit.clear()
            if self.parent() and hasattr(self.parent(), "refresh_acc_combo"):
                self.parent().refresh_acc_combo()
            QMessageBox.information(self, "Thông báo", "Đã xóa toàn bộ kết quả cũ!")


class RecoveryRefreshWorker(QThread):
    """Luồng tự động đăng nhập lấy lại OAuth2 mới cho các email khôi phục bị hết hạn."""
    log_signal = pyqtSignal(str)
    updated_signal = pyqtSignal(str, str)  # email_lower, new_full_line
    finished_signal = pyqtSignal(int, int) # refreshed_count, failed_count

    def __init__(self, expired_lines, live_recovery_pool):
        super().__init__()
        self.expired_lines = expired_lines
        self.live_recovery_pool = live_recovery_pool
        self._is_stopped = False

    def stop(self):
        self._is_stopped = True

    def run(self):
        if sys.platform == "win32":
            try:
                asyncio.set_event_loop_policy(asyncio.WindowsProactorEventLoopPolicy())
            except Exception:
                pass
        loop = asyncio.new_event_loop()
        asyncio.set_event_loop(loop)
        pause_ev = asyncio.Event()
        pause_ev.set()

        refreshed = 0
        failed = 0
        try:
            for idx, line in enumerate(self.expired_lines, 1):
                if self._is_stopped:
                    break
                email, password, _ = extract_email_and_password(line)
                if not email or not password:
                    self.log_signal.emit(f"⚠️ [{idx}/{len(self.expired_lines)}] Bỏ qua dòng thiếu email/mật khẩu: {line[:40]}")
                    failed += 1
                    continue

                self.log_signal.emit(f"🚀 [{idx}/{len(self.expired_lines)}] Đang lấy lại OAuth2 mới cho: {email} (chế độ chờ nhập mã khôi phục tay & tự soi OAuth2)...")
                pool = [r for r in self.live_recovery_pool if email.lower() not in r.lower()]

                got_res = {"val": None}
                class _CapSig:
                    def __init__(self, fn): self.fn = fn
                    def emit(self, v): self.fn(v)

                def _on_res(val):
                    got_res["val"] = val

                try:
                    loop.run_until_complete(process_single_account(
                        line, email, password, pool,
                        self.log_signal, _CapSig(_on_res), pause_ev,
                        worker=self, close_after_oauth=True, manual_otp_wait=True
                    ))
                except Exception as ex:
                    self.log_signal.emit(f"❌ Lỗi khi lấy lại OAuth2 cho {email}: {str(ex)[:90]}")

                if got_res["val"]:
                    refreshed += 1
                    self.updated_signal.emit(email.lower(), got_res["val"])
                    # Thêm chính email vừa hồi sinh vào pool để dùng tiếp cho các email sau nếu cần
                    if got_res["val"] not in self.live_recovery_pool:
                        self.live_recovery_pool.append(got_res["val"])
                    self.log_signal.emit(f"✅ Đã cấp lại OAuth2 mới thành công cho: {email}")
                else:
                    failed += 1
                    self.log_signal.emit(f"❌ Chưa lấy được OAuth2 mới cho: {email}")
        finally:
            try:
                loop.close()
            except Exception:
                pass
            self.finished_signal.emit(refreshed, failed)


class RecoveryEmailsDialog(QDialog):
    _probe_log_signal = pyqtSignal(str)
    _probe_done_signal = pyqtSignal()
    _refresh_ready_signal = pyqtSignal(list, list)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Quản Lý Danh Sách Email Khôi Phục")
        self.resize(740, 560)
        self.refresh_worker = None
        self._probe_log_signal.connect(self._append_log)
        self._probe_done_signal.connect(self._on_probe_done)
        self._refresh_ready_signal.connect(self._on_refresh_prepared)
        self.setStyleSheet("""
            QDialog { background-color: #121212; color: #ffffff; }
            QLabel { color: #e0e0e0; font-size: 13px; }
            QTextEdit { background-color: #1e1e1e; color: #03dac6; border: 1px solid #333; border-radius: 4px; font-family: Consolas, monospace; font-size: 12px; }
            QPushButton { border-radius: 4px; padding: 8px 12px; font-weight: bold; }
        """)

        layout = QVBoxLayout(self)
        
        lbl_info = QLabel("<b>Nhập danh sách email khôi phục (mỗi dòng: tk|mk|outh2|clientId):</b><br><span style='color: #888;'>Khi gặp lỗi (hết OTP, bị chặn), tool sẽ tự động thử lần lượt các email tiếp theo trong danh sách.</span>")
        lbl_info.setWordWrap(True)
        layout.addWidget(lbl_info)

        self.text_edit = QTextEdit()
        emails = load_recovery_emails()
        self.text_edit.setPlainText("\n".join(emails))
        layout.addWidget(self.text_edit, stretch=1)

        self.status_log = QTextEdit()
        self.status_log.setReadOnly(True)
        self.status_log.setMaximumHeight(115)
        self.status_log.setStyleSheet("background-color: #0b0b0b; color: #b9f6ca; border: 1px solid #333; font-family: Consolas, monospace; font-size: 11px;")
        self.status_log.setPlaceholderText("Bấm '🔍 Kiểm Tra Live/Die' hoặc '🔄 Lấy Lại OAuth2 Hết Hạn' để kiểm tra và gia hạn tự động...")
        layout.addWidget(self.status_log)

        btn_layout = QHBoxLayout()
        self.btn_check_live = QPushButton("🔍 Kiểm Tra Live/Die")
        self.btn_check_live.setStyleSheet("background-color: #0277bd; color: white;")
        self.btn_check_live.clicked.connect(self.check_all_tokens)

        self.btn_refresh_expired = QPushButton("🔄 Lấy Lại OAuth2 Hết Hạn")
        self.btn_refresh_expired.setStyleSheet("background-color: #ef6c00; color: white;")
        self.btn_refresh_expired.clicked.connect(self.refresh_expired_tokens)

        self.btn_save = QPushButton("💾 Lưu Danh Sách")
        self.btn_save.setStyleSheet("background-color: #00897b; color: white;")
        self.btn_save.clicked.connect(self.save_and_close)

        self.btn_cancel = QPushButton("Đóng")
        self.btn_cancel.setStyleSheet("background-color: #424242; color: white;")
        self.btn_cancel.clicked.connect(self.reject)

        btn_layout.addWidget(self.btn_check_live)
        btn_layout.addWidget(self.btn_refresh_expired)
        btn_layout.addStretch()
        btn_layout.addWidget(self.btn_save)
        btn_layout.addWidget(self.btn_cancel)
        layout.addLayout(btn_layout)

    def _get_lines(self):
        return [ln.strip() for ln in self.text_edit.toPlainText().splitlines() if ln.strip() and not ln.strip().startswith("#")]

    def _append_log(self, msg):
        self.status_log.append(msg)
        self.status_log.moveCursor(QTextCursor.MoveOperation.End)
        if self.parent() and hasattr(self.parent(), "background_log_signal"):
            self.parent().background_log_signal.emit(msg)

    def _check_lines_live_status(self, lines):
        import concurrent.futures
        results = {}
        def _probe(ln):
            tk = get_graph_access_token_quick(ln)
            return ln, bool(tk)
        with concurrent.futures.ThreadPoolExecutor(max_workers=min(max(1, len(lines)), 8)) as ex:
            for ln, ok in ex.map(_probe, lines):
                results[ln] = ok
        return results

    def _on_probe_done(self):
        self.btn_check_live.setEnabled(True)

    def check_all_tokens(self):
        lines = self._get_lines()
        if not lines:
            self._append_log("⚠️ Danh sách email khôi phục đang trống!")
            return
        self.btn_check_live.setEnabled(False)
        self._append_log(f"🔍 Đang kiểm tra nhanh OAuth2 cho {len(lines)} email khôi phục...")

        def _run():
            try:
                res = self._check_lines_live_status(lines)
                live_cnt = sum(1 for v in res.values() if v)
                die_cnt = len(lines) - live_cnt
                for ln in lines:
                    em = ln.split('|')[0].strip()
                    tag = "✅ LIVE" if res.get(ln) else "❌ HẾT HẠN / LỖI"
                    self._probe_log_signal.emit(f"  • {em}: {tag}")
                self._probe_log_signal.emit(f"📊 Kết quả: {live_cnt} LIVE | {die_cnt} HẾT HẠN.")
            except Exception as ex:
                self._probe_log_signal.emit(f"❌ Lỗi khi kiểm tra OAuth2: {str(ex)[:120]}")
            finally:
                self._probe_done_signal.emit()

        threading.Thread(target=_run, daemon=True).start()

    def _on_refresh_prepared(self, live_lines, expired_lines):
        if not expired_lines:
            self._append_log(f"✅ Toàn bộ {len(live_lines)} email khôi phục đều đang LIVE! Không cần lấy lại.")
            self.btn_check_live.setEnabled(True)
            self.btn_refresh_expired.setEnabled(True)
            return

        self._append_log(f"🔄 Phát hiện {len(expired_lines)} email hết hạn -> Sẽ mở Chrome đăng nhập & tự soi OAuth2 sau khi bạn nhập mã khôi phục!")
        self.btn_refresh_expired.setText("🛑 Dừng Lấy Lại")
        self.btn_refresh_expired.setEnabled(True)

        self.refresh_worker = RecoveryRefreshWorker(expired_lines, list(live_lines))
        self.refresh_worker.log_signal.connect(self._append_log)
        self.refresh_worker.updated_signal.connect(self._on_recovery_line_refreshed)
        self.refresh_worker.finished_signal.connect(self._on_refresh_finished)
        self.refresh_worker.start()

    def refresh_expired_tokens(self):
        if self.refresh_worker and self.refresh_worker.isRunning():
            self.refresh_worker.stop()
            self._append_log("🛑 Đang dừng tiến trình lấy lại OAuth2...")
            self.btn_refresh_expired.setEnabled(False)
            return

        lines = self._get_lines()
        if not lines:
            self._append_log("⚠️ Danh sách email khôi phục đang trống!")
            return

        self.btn_check_live.setEnabled(False)
        self.btn_refresh_expired.setEnabled(False)
        self._append_log("🔍 Đang quét tìm các email khôi phục bị hết hạn OAuth2...")

        def _prepare():
            try:
                res = self._check_lines_live_status(lines)
                live_lines = [ln for ln in lines if res.get(ln)]
                expired_lines = [ln for ln in lines if not res.get(ln)]
                self._refresh_ready_signal.emit(live_lines, expired_lines)
            except Exception as ex:
                self._probe_log_signal.emit(f"❌ Lỗi quét OAuth2: {str(ex)[:120]}")
                self._refresh_ready_signal.emit([], [])

        threading.Thread(target=_prepare, daemon=True).start()

    def _on_recovery_line_refreshed(self, email_low, new_full_line):
        cur_lines = self._get_lines()
        new_lines = []
        replaced = False
        for ln in cur_lines:
            ln_em = ln.split('|')[0].strip().lower()
            if ln_em == email_low:
                new_lines.append(new_full_line)
                replaced = True
            else:
                new_lines.append(ln)
        if not replaced:
            new_lines.append(new_full_line)
        self.text_edit.setPlainText("\n".join(new_lines))
        save_recovery_emails(new_lines)
        if self.parent() and hasattr(self.parent(), "refresh_recovery_combo"):
            self.parent().refresh_recovery_combo()

    def _on_refresh_finished(self, ok_cnt, fail_cnt):
        self.btn_refresh_expired.setText("🔄 Lấy Lại OAuth2 Hết Hạn")
        self.btn_refresh_expired.setEnabled(True)
        self.btn_check_live.setEnabled(True)
        self._append_log(f"🏁 [Hoàn tất] Đã gia hạn thành công {ok_cnt} email | Thất bại {fail_cnt} email (đã tự lưu vào danh sách).")

    def closeEvent(self, event):
        if self.refresh_worker and self.refresh_worker.isRunning():
            self.refresh_worker.stop()
            self.refresh_worker.wait(1500)
        super().closeEvent(event)

    def save_and_close(self):
        lines = self._get_lines()
        save_recovery_emails(lines)
        QMessageBox.information(self, "Thông báo", f"Đã lưu thành công {len(lines)} email khôi phục!")
        self.accept()


class NicknamesDialog(QDialog):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Quản Lý Danh Sách Tên Nick (Random)")
        self.resize(500, 480)
        self.setStyleSheet("""
            QDialog { background-color: #121212; color: #ffffff; }
            QLabel { color: #e0e0e0; font-size: 13px; }
            QTextEdit { background-color: #1e1e1e; color: #ffcc80; border: 1px solid #333; border-radius: 4px; font-size: 13px; }
            QPushButton { border-radius: 4px; padding: 8px 16px; font-weight: bold; }
        """)

        layout = QVBoxLayout(self)
        
        lbl_info = QLabel("<b>Nhập danh sách tên nick để đổi ngẫu nhiên trên TikTok (mỗi dòng 1 tên):</b><br><span style='color: #888;'>Nếu danh sách trống, tool sẽ tự động bỏ qua bước đổi tên nick.</span>")
        lbl_info.setWordWrap(True)
        layout.addWidget(lbl_info)

        self.text_edit = QTextEdit()
        nicks = load_nicknames()
        self.text_edit.setPlainText("\n".join(nicks))
        layout.addWidget(self.text_edit)

        btn_layout = QHBoxLayout()
        self.btn_save = QPushButton("💾 Lưu Danh Sách")
        self.btn_save.setStyleSheet("background-color: #5c6bc0; color: white;")
        self.btn_save.clicked.connect(self.save_and_close)

        self.btn_cancel = QPushButton("Đóng")
        self.btn_cancel.setStyleSheet("background-color: #424242; color: white;")
        self.btn_cancel.clicked.connect(self.reject)

        btn_layout.addStretch()
        btn_layout.addWidget(self.btn_save)
        btn_layout.addWidget(self.btn_cancel)
        layout.addLayout(btn_layout)

    def save_and_close(self):
        content = self.text_edit.toPlainText().strip()
        lines = [line.strip() for line in content.splitlines() if line.strip() and not line.strip().startswith("#")]
        save_nicknames(lines)
        QMessageBox.information(self, "Thông báo", f"Đã lưu thành công {len(lines)} tên nick!")
        self.accept()

# ========================================================
# TỰ ĐỘNG DÒ API, KHỞI CHẠY GPM & GIẢI LICENSE
# ========================================================
def find_gpm_exe_path():
    """Tìm đường dẫn tệp thực thi GPMLogin.exe trên máy"""
    candidates = [
        r"C:\Users\DungAnh\AppData\Local\Programs\GPMLogin\GPMLogin.exe",
        os.path.join(os.environ.get("LOCALAPPDATA", ""), r"Programs\GPMLogin\GPMLogin.exe"),
        r"D:\GPMLogin\GPMLogin.exe",
        r"E:\GPMLogin\GPMLogin.exe",
        r"C:\Program Files\GPMLogin\GPMLogin.exe",
        r"C:\Program Files (x86)\GPMLogin\GPMLogin.exe"
    ]
    for c in candidates:
        if os.path.isfile(c):
            return c
    return None

def is_gpm_running():
    """Kiểm tra GPMLogin.exe có đang chạy không"""
    for p in psutil.process_iter(['name']):
        if (p.info['name'] or '').lower() == 'gpmlogin.exe':
            return True
    return False

def detect_gpm_api_url():
    """Tự động quét cổng API của GPM (từ file api_port.dat hoặc các cổng thông dụng)"""
    exe_path = find_gpm_exe_path()
    ports_to_try = []

    if exe_path:
        gpm_dir = os.path.dirname(exe_path)
        port_file = os.path.join(gpm_dir, "api_port.dat")
        if os.path.isfile(port_file):
            try:
                with open(port_file, "r", encoding="utf-8", errors="ignore") as f:
                    p = f.read().strip()
                    if p.isdigit():
                        ports_to_try.append(int(p))
            except Exception:
                pass

    for p in [13600, 19955, 50615, 9996]:
        if p not in ports_to_try:
            ports_to_try.append(p)

    for port in ports_to_try:
        url = f"http://127.0.0.1:{port}"
        try:
            resp = requests.get(f"{url}/api/v3/profiles", timeout=1)
            if resp.status_code == 200:
                return f"{url}/api/v3"
        except Exception:
            pass
        try:
            resp = requests.get(f"{url}/v2/profiles", timeout=1)
            if resp.status_code == 200:
                return f"{url}/api/v3"
        except Exception:
            pass

    return None

def auto_detect_or_launch_gpm(log_func=None, update_api_callback=None):
    """
    Tự động quét API của GPM.
    Nếu chưa có GPM thì tự khởi động GPM lên và tự giải License:
    - Gửi phím Enter
    - Kéo chuột xuống góc dưới cùng bên phải màn hình ấn Show Desktop
    - Quét cổng API và cập nhật vào tool
    """
    def log(msg):
        if log_func:
            log_func(msg)
        else:
            safe_print(msg)

    # 1. Nếu GPM đang chạy -> thử quét API ngay
    if is_gpm_running():
        log("🔍 GPMLogin đang chạy -> Đang tự động quét cổng API...")
        api_url = detect_gpm_api_url()
        if api_url:
            log(f"✅ Đã tự động nhận diện GPM Local API: {api_url}")
            if update_api_callback:
                update_api_callback(api_url)
            return api_url

    # 2. Nếu GPM chưa chạy (hoặc đang chạy nhưng không phản hồi API)
    log("🚀 Chưa có GPMLogin hoạt động -> Đang tự động bật GPMLogin...")
    exe_path = find_gpm_exe_path()
    if not exe_path:
        log("❌ Không tìm thấy file GPMLogin.exe trên máy để khởi động tự động!")
        return None

    try:
        subprocess.Popen([exe_path], cwd=os.path.dirname(exe_path))
    except Exception as e:
        log(f"❌ Lỗi khi khởi chạy GPMLogin: {e}")
        return None

    log("⏳ Đang chờ cửa sổ GPMLogin hiển thị (khoảng 3.5 giây)...")
    time.sleep(3.5)

    # Giải License: Ấn Enter
    log("🔑 Đang giải mã License: Tự động gửi phím Enter...")
    try:
        user32 = ctypes.windll.user32
        user32.keybd_event(0x0D, 0, 0, 0)
        time.sleep(0.08)
        user32.keybd_event(0x0D, 0, 2, 0)
    except Exception as e:
        log(f"⚠️ Lỗi gửi phím Enter: {e}")

    time.sleep(1.0)

    # Giải License: Dùng chuột kéo xuống góc dưới bên phải ấn Show Desktop
    log("🖱️ Đang di chuyển chuột xuống góc dưới phải màn hình để nhấn Show Desktop...")
    try:
        user32 = ctypes.windll.user32
        w = user32.GetSystemMetrics(0)
        h = user32.GetSystemMetrics(1)
        target_x = max(0, w - 2)
        target_y = max(0, h - 2)
        user32.SetCursorPos(target_x, target_y)
        time.sleep(0.2)
        user32.mouse_event(0x0002, 0, 0, 0, 0)
        time.sleep(0.08)
        user32.mouse_event(0x0004, 0, 0, 0, 0)
        time.sleep(0.4)
    except Exception as e:
        log(f"⚠️ Lỗi click Show Desktop: {e}")

    time.sleep(1.0)
    log("🔍 Đang quét cổng API của GPMLogin vừa khởi động...")
    
    api_url = None
    for sec in range(15):
        api_url = detect_gpm_api_url()
        if api_url:
            break
        time.sleep(1.0)

    if api_url:
        log(f"🎉 GPMLogin đã khởi động, vượt License và kết nối API thành công: {api_url}")
        if update_api_callback:
            update_api_callback(api_url)
        return api_url
    else:
        log("⚠️ Đã mở GPMLogin nhưng chưa phát hiện cổng API phản hồi. Bạn có thể bấm '🔍 Quét API' để thử lại.")
        return None

# ========================================================
# TỰ ĐỘNG TẠO PROFILE GPM (LOCAL API V2/V3)
# ========================================================
def get_gpm_base_url(api_url):
    """Chuẩn hóa URL GPM về dạng gốc http://127.0.0.1:PORT"""
    url = (api_url or "http://127.0.0.1:13600").strip().rstrip('/')
    if url.endswith('/api/v3'):
        return url[:-7]
    elif url.endswith('/api/v2'):
        return url[:-7]
    elif url.endswith('/v2'):
        return url[:-3]
    return url

def fetch_gpm_groups(api_url):
    """Lấy danh sách các nhóm trên GPM (API v3 /api/v3/groups)"""
    base_url = get_gpm_base_url(api_url)
    try:
        resp = requests.get(f"{base_url}/api/v3/groups", timeout=5)
        if resp.status_code == 200:
            data = resp.json()
            if data.get("success") and "data" in data:
                groups = [g.get("name") for g in data["data"] if g.get("name")]
                if groups:
                    return groups
    except Exception:
        pass
    return ["All", "US", "RU", "MX", "BL", "binance"]

def fetch_all_gpm_profiles(api_url):
    """Lấy toàn bộ danh sách profile hiện có trên GPM (dict: {profile_name: profile_id})"""
    base_url = get_gpm_base_url(api_url)
    profiles_dict = {}
    
    # 1. Thử lấy qua API v2 /v2/profiles
    try:
        resp = requests.get(f"{base_url}/v2/profiles?per_page=10000", timeout=10)
        if resp.status_code == 200:
            items = resp.json()
            if isinstance(items, list):
                for it in items:
                    name = str(it.get("name", "")).strip()
                    pid = str(it.get("id", "")).strip()
                    if name:
                        profiles_dict[name] = pid
                return profiles_dict
    except Exception:
        pass

    # 2. Thử phân trang qua API v3 /api/v3/profiles
    try:
        page = 1
        while True:
            resp = requests.get(f"{base_url}/api/v3/profiles", params={"page": page, "page_size": 100}, timeout=10)
            if resp.status_code == 200:
                payload = resp.json()
                batch = payload.get("data") or []
                for it in batch:
                    name = str(it.get("name", "")).strip()
                    pid = str(it.get("id", "")).strip()
                    if name:
                        profiles_dict[name] = pid
                total = (payload.get("pagination") or {}).get("total", 0)
                if not batch or len(batch) < 100 or len(profiles_dict) >= total:
                    break
                page += 1
            else:
                break
    except Exception:
        pass
    return profiles_dict

def find_gpm_profile(api_url, profile_name):
    """Tìm profile trên GPM theo tên: ưu tiên dùng search của GPM API v3, nếu không thấy sẽ phân trang quét toàn bộ."""
    if not profile_name or not api_url:
        return None
    base_url = get_gpm_base_url(api_url)
    target_name = profile_name.strip().lower()

    # 1. Thử tìm kiếm trực tiếp bằng tham số search qua API v3 (tốc độ cao 50ms)
    endpoints = [f"{base_url}/api/v3/profiles", f"{api_url.rstrip('/')}/profiles"]
    for ep in endpoints:
        try:
            r = requests.get(ep, params={"search": profile_name.strip()}, timeout=10)
            if r.status_code == 200:
                data = r.json().get("data") or []
                match = next((p for p in data if str(p.get("name", "")).strip().lower() == target_name), None)
                if match:
                    return match
        except Exception:
            pass

    # 2. Phân trang tìm kiếm nếu search không ra (hỗ trợ tài khoản có nhiều trang profile)
    try:
        page = 1
        while True:
            r = requests.get(f"{base_url}/api/v3/profiles", params={"page": page, "page_size": 100}, timeout=10)
            if r.status_code != 200:
                break
            payload = r.json()
            batch = payload.get("data") or []
            if not batch:
                break
            match = next((p for p in batch if str(p.get("name", "")).strip().lower() == target_name), None)
            if match:
                return match
            total = (payload.get("pagination") or {}).get("total", 0)
            if len(batch) < 100 or (total and page * 100 >= total):
                break
            page += 1
    except Exception:
        pass
    return None

def set_gpm_profile_mute_site(profile_subpath):
    """Cấu hình Native 'Mute site' (Block sound) cho domain tiktok.com trực tiếp vào Preferences của Chrome Profile GPM."""
    if not profile_subpath:
        return False
    roots = [r"E:\GPM", r"D:\GPM", r"C:\GPM", os.path.expanduser(r"~\AppData\Local\GPM")]
    for root in roots:
        pref_path = os.path.join(root, str(profile_subpath).strip(), "Default", "Preferences")
        pref_dir = os.path.dirname(pref_path)
        if os.path.isdir(pref_dir):
            data = {}
            if os.path.isfile(pref_path):
                try:
                    with open(pref_path, "r", encoding="utf-8") as f:
                        data = json.load(f)
                except Exception:
                    data = {}
            prof = data.setdefault("profile", {})
            cs = prof.setdefault("content_settings", {})
            exc = cs.setdefault("exceptions", {})
            snd = exc.setdefault("sound", {})
            # setting: 2 = Block sound (Native Chrome 'Mute site' biểu tượng loa gạch chéo)
            snd["https://www.tiktok.com:443,*"] = {"setting": 2}
            snd["https://[*.]tiktok.com:443,*"] = {"setting": 2}
            try:
                with open(pref_path, "w", encoding="utf-8") as f:
                    json.dump(data, f, ensure_ascii=False, indent=2)
                return True
            except Exception:
                pass
    return False

def create_single_gpm_profile(api_url, name, group="All", proxy="", canvas=True, font=True, webrtc=True, client_rect=True, webgl=True, audio=True):
    """Tạo 1 profile mới trên GPM với đầy đủ 4 chế độ Noise (Canvas, ClientRect, WebGL, Audio) đều ON"""
    base_url = get_gpm_base_url(api_url)

    # 1. Thử tạo qua API v3 (/api/v3/profiles/create) để bật đầy đủ cả 4 chế độ Noise ON
    try:
        v3_url = f"{base_url}/api/v3/profiles/create"
        payload = {
            "profile_name": name.strip(),
            "group_name": group.strip() if group else "All",
            "is_noise_canvas": bool(canvas),
            "is_noise_client_rect": bool(client_rect),
            "is_noise_webgl": bool(webgl),
            "is_noise_audio_context": bool(audio),
            "is_masked_font": bool(font),
            "is_masked_webgl_data": True,
            "webrtc_mode": 2 if webrtc else 1
        }
        if proxy and proxy.strip():
            payload["raw_proxy"] = proxy.strip()

        resp = requests.post(v3_url, json=payload, headers={"Content-Type": "application/json"}, timeout=15)
        if resp.status_code == 200:
            data = resp.json()
            if data.get("success") and data.get("data") and data["data"].get("id"):
                return data["data"]["id"]
    except Exception as e:
        safe_print(f"Lỗi tạo profile GPM v3: {e}")

    # 2. Dự phòng qua API v2 nếu v3 không phản hồi
    try:
        params = {
            "name": name.strip(),
            "group": group.strip() if group else "All",
            "canvas": "on" if canvas else "off",
            "font": "on" if font else "off",
            "webrtc": "on" if webrtc else "off",
            "is_noise_canvas": "on" if canvas else "off",
            "is_noise_client_rect": "on" if client_rect else "off",
            "is_noise_webgl": "on" if webgl else "off",
            "is_noise_audio_context": "on" if audio else "off"
        }
        if proxy and proxy.strip():
            params["proxy"] = proxy.strip()

        resp = requests.get(f"{base_url}/v2/create", params=params, timeout=15)
        if resp.status_code == 200:
            data = resp.json()
            if data.get("status") and data.get("profile_id"):
                return data["profile_id"]
    except Exception as e:
        safe_print(f"Lỗi gọi create profile GPM v2: {e}")
    return None

class GpmBulkCreateWorker(QThread):
    progress_signal = pyqtSignal(int, int, str)  # current, total, log_message
    log_signal = pyqtSignal(str)
    finished_signal = pyqtSignal(int, int, int) # created, skipped, failed

    def __init__(self, api_url, profile_names, group="All", proxy="", canvas=True, font=True, webrtc=True, client_rect=True, webgl=True, audio=True, skip_existing=True):
        super().__init__()
        self.api_url = api_url
        self.profile_names = profile_names
        self.group = group
        self.proxy = proxy
        self.canvas = canvas
        self.font = font
        self.webrtc = webrtc
        self.client_rect = client_rect
        self.webgl = webgl
        self.audio = audio
        self.skip_existing = skip_existing
        self.is_running = True

    def run(self):
        total = len(self.profile_names)
        if total == 0:
            self.log_signal.emit("⚠️ Không có tên profile nào được cung cấp.")
            self.finished_signal.emit(0, 0, 0)
            return

        self.log_signal.emit("🔍 Đang kết nối và kiểm tra danh sách profile trên GPM...")
        existing_profiles = fetch_all_gpm_profiles(self.api_url)
        self.log_signal.emit(f"📋 GPM hiện có {len(existing_profiles)} profile đang hoạt động.")

        created_count = 0
        skipped_count = 0
        failed_count = 0

        for i, name in enumerate(self.profile_names):
            if not self.is_running:
                self.log_signal.emit("🛑 Người dùng đã bấm dừng tiến trình tạo profile.")
                break

            current_idx = i + 1
            if self.skip_existing and name in existing_profiles:
                skipped_count += 1
                msg = f"[{current_idx}/{total}] ⏩ '{name}' đã có sẵn trên GPM -> Bỏ qua."
                self.log_signal.emit(msg)
                self.progress_signal.emit(current_idx, total, msg)
                continue

            self.log_signal.emit(f"[{current_idx}/{total}] 🔨 Đang tạo profile: {name} (Nhóm: {self.group})...")
            pid = create_single_gpm_profile(
                self.api_url,
                name,
                group=self.group,
                proxy=self.proxy,
                canvas=self.canvas,
                font=self.font,
                webrtc=self.webrtc,
                client_rect=self.client_rect,
                webgl=self.webgl,
                audio=self.audio
            )

            if pid:
                created_count += 1
                existing_profiles[name] = pid
                msg = f"[{current_idx}/{total}] ✅ Tạo thành công '{name}' (ID: {pid[:8]}...)"
                self.log_signal.emit(msg)
            else:
                failed_count += 1
                msg = f"[{current_idx}/{total}] ❌ Thất bại khi tạo: '{name}'"
                self.log_signal.emit(msg)

            self.progress_signal.emit(current_idx, total, msg)
            time.sleep(0.1)

        self.finished_signal.emit(created_count, skipped_count, failed_count)

    def stop(self):
        self.is_running = False

class GpmBulkCreatorDialog(QDialog):
    def __init__(self, api_url="http://127.0.0.1:13600/api/v3", default_profile="US-45-1", parent=None):
        super().__init__(parent)
        self.setWindowTitle("⚡ Tự Động Tạo Profile GPM Hàng Loạt")
        self.resize(650, 620)
        self.api_url = api_url
        self.worker = None

        self.setStyleSheet("""
            QDialog { background-color: #121212; color: #ffffff; }
            QLabel { color: #e0e0e0; font-size: 13px; }
            QLineEdit, QSpinBox, QComboBox { 
                background-color: #1e1e1e; color: #ffffff; 
                border: 1px solid #333; border-radius: 4px; padding: 6px; font-size: 13px; 
            }
            QComboBox::drop-down { border: none; }
            QTextEdit { 
                background-color: #1a1a1a; color: #03dac6; 
                border: 1px solid #333; border-radius: 4px; font-family: Consolas, monospace; font-size: 12px; 
            }
            QProgressBar {
                border: 1px solid #333; border-radius: 4px; text-align: center; color: white; background-color: #1e1e1e;
            }
            QProgressBar::chunk { background-color: #4caf50; border-radius: 3px; }
            QTabWidget::pane { border: 1px solid #333; background-color: #181818; border-radius: 4px; }
            QTabBar::tab { background: #262626; color: #bbb; padding: 8px 16px; border-top-left-radius: 4px; border-top-right-radius: 4px; margin-right: 2px; }
            QTabBar::tab:selected { background: #37474f; color: #ffffff; font-weight: bold; }
            QPushButton { border-radius: 4px; padding: 8px 16px; font-weight: bold; }
            QCheckBox { color: #e0e0e0; font-size: 12px; }
        """)

        layout = QVBoxLayout(self)

        # Header info
        lbl_head = QLabel("<b>TỰ ĐỘNG TẠO NHIỀU PROFILE GPM LOGIN VỚI FINGERPRINT SẠCH</b><br>"
                          "<span style='color: #888;'>Hỗ trợ tạo tự động theo dải nhóm (US-45-1 -> US-50-5) hoặc dán danh sách tùy chỉnh. "
                          "Tự động bật chống Canvas, Font, WebRTC bảo vệ tài khoản.</span>")
        lbl_head.setWordWrap(True)
        layout.addWidget(lbl_head)

        # Tabs
        self.tabs = QTabWidget()
        
        # --- TAB 1: Theo dải nhóm & slot ---
        tab_range = QWidget()
        tab_range_layout = QVBoxLayout(tab_range)

        # Phân tích prefix mặc định từ default_profile
        def_prefix = "US-"
        def_from_group = 45
        def_to_group = 50
        def_slots = 5
        if default_profile and "-" in default_profile:
            parts = default_profile.split("-")
            if len(parts) >= 2:
                def_prefix = f"{parts[0]}-"
                try:
                    def_from_group = int(parts[1])
                    def_to_group = def_from_group + 5
                except Exception:
                    pass

        row_prefix = QHBoxLayout()
        row_prefix.addWidget(QLabel("<b>Tiền tố tên (Prefix):</b>"))
        self.input_prefix = QLineEdit()
        self.input_prefix.setText(def_prefix)
        self.input_prefix.setPlaceholderText("Ví dụ: US- hoặc PK-")
        row_prefix.addWidget(self.input_prefix)
        tab_range_layout.addLayout(row_prefix)

        row_group_range = QHBoxLayout()
        row_group_range.addWidget(QLabel("<b>Từ nhóm số:</b>"))
        self.spin_from = QSpinBox()
        self.spin_from.setRange(1, 99999)
        self.spin_from.setValue(def_from_group)
        row_group_range.addWidget(self.spin_from)

        row_group_range.addWidget(QLabel("<b>Đến nhóm số:</b>"))
        self.spin_to = QSpinBox()
        self.spin_to.setRange(1, 99999)
        self.spin_to.setValue(def_to_group)
        row_group_range.addWidget(self.spin_to)

        row_group_range.addWidget(QLabel("<b>Slot mỗi nhóm:</b>"))
        self.spin_slots = QSpinBox()
        self.spin_slots.setRange(1, 50)
        self.spin_slots.setValue(def_slots)
        row_group_range.addWidget(self.spin_slots)
        tab_range_layout.addLayout(row_group_range)

        self.lbl_preview = QLabel()
        self.lbl_preview.setStyleSheet("color: #ffb74d; font-weight: bold; margin-top: 4px;")
        tab_range_layout.addWidget(self.lbl_preview)
        self.update_preview_label()

        self.input_prefix.textChanged.connect(self.update_preview_label)
        self.spin_from.valueChanged.connect(self.update_preview_label)
        self.spin_to.valueChanged.connect(self.update_preview_label)
        self.spin_slots.valueChanged.connect(self.update_preview_label)

        self.tabs.addTab(tab_range, "🔢 Theo Dải Số (Nhóm & Slot)")

        # --- TAB 2: Danh sách tên tùy chỉnh ---
        tab_custom = QWidget()
        tab_custom_layout = QVBoxLayout(tab_custom)
        tab_custom_layout.addWidget(QLabel("<b>Dán danh sách tên profile cần tạo (mỗi dòng 1 tên):</b>"))
        self.text_custom_names = QTextEdit()
        self.text_custom_names.setPlaceholderText("Ví dụ:\nUS-45-1\nUS-45-2\nPK-10-1\n...")
        tab_custom_layout.addWidget(self.text_custom_names)
        self.tabs.addTab(tab_custom, "📝 Danh Sách Tên Tự Do")

        layout.addWidget(self.tabs)

        # Cấu hình Fingerprint & Nhóm GPM
        grp_settings = QGroupBox("Cấu hình Profile & Anti-Detect")
        grp_settings.setStyleSheet("QGroupBox { color: #80cbc4; font-weight: bold; border: 1px solid #333; margin-top: 6px; padding-top: 10px; }")
        grp_layout = QVBoxLayout(grp_settings)

        row_gpm_opt = QHBoxLayout()
        row_gpm_opt.addWidget(QLabel("<b>Nhóm GPM (Group):</b>"))
        self.combo_group = QComboBox()
        self.combo_group.setEditable(True)
        self.load_groups()
        row_gpm_opt.addWidget(self.combo_group, stretch=1)

        btn_refresh_groups = QPushButton("🔄")
        btn_refresh_groups.setToolTip("Lấy lại danh sách nhóm từ GPM")
        btn_refresh_groups.setStyleSheet("background-color: #37474f; color: white; padding: 6px 10px;")
        btn_refresh_groups.clicked.connect(self.load_groups)
        row_gpm_opt.addWidget(btn_refresh_groups)

        row_gpm_opt.addWidget(QLabel("<b>Proxy:</b>"))
        self.input_proxy = QLineEdit()
        self.input_proxy.setPlaceholderText("Để trống nếu không dùng")
        row_gpm_opt.addWidget(self.input_proxy, stretch=1)
        grp_layout.addLayout(row_gpm_opt)

        row_checks_1 = QHBoxLayout()
        self.cb_canvas = QCheckBox("Canvas Noise")
        self.cb_canvas.setChecked(True)
        self.cb_client_rect = QCheckBox("Client Rect Noise")
        self.cb_client_rect.setChecked(True)
        self.cb_webgl = QCheckBox("WebGL Image Noise")
        self.cb_webgl.setChecked(True)
        self.cb_audio = QCheckBox("Audio Noise")
        self.cb_audio.setChecked(True)

        row_checks_1.addWidget(self.cb_canvas)
        row_checks_1.addWidget(self.cb_client_rect)
        row_checks_1.addWidget(self.cb_webgl)
        row_checks_1.addWidget(self.cb_audio)
        grp_layout.addLayout(row_checks_1)

        row_checks_2 = QHBoxLayout()
        self.cb_font = QCheckBox("Fake Font")
        self.cb_font.setChecked(True)
        self.cb_webrtc = QCheckBox("WebRTC Protection")
        self.cb_webrtc.setChecked(True)
        self.cb_skip_existing = QCheckBox("Bỏ qua nếu đã tồn tại")
        self.cb_skip_existing.setChecked(True)

        row_checks_2.addWidget(self.cb_font)
        row_checks_2.addWidget(self.cb_webrtc)
        row_checks_2.addWidget(self.cb_skip_existing)
        grp_layout.addLayout(row_checks_2)

        layout.addWidget(grp_settings)

        # Tiến trình & Log
        self.progress_bar = QProgressBar()
        self.progress_bar.setValue(0)
        self.progress_bar.setTextVisible(True)
        layout.addWidget(self.progress_bar)

        self.log_console = QTextEdit()
        self.log_console.setReadOnly(True)
        self.log_console.setMaximumHeight(150)
        layout.addWidget(self.log_console)

        # Nút hành động
        row_actions = QHBoxLayout()
        self.btn_start = QPushButton("🚀 Bắt Đầu Tạo Profiles")
        self.btn_start.setStyleSheet("background-color: #2e7d32; color: white; font-size: 13px;")
        self.btn_start.clicked.connect(self.start_creation)

        self.btn_stop = QPushButton("⏹ Dừng Lại")
        self.btn_stop.setStyleSheet("background-color: #c62828; color: white; font-size: 13px;")
        self.btn_stop.setEnabled(False)
        self.btn_stop.clicked.connect(self.stop_creation)

        self.btn_close = QPushButton("Đóng")
        self.btn_close.setStyleSheet("background-color: #424242; color: white; font-size: 13px;")
        self.btn_close.clicked.connect(self.close)

        row_actions.addWidget(self.btn_start, stretch=2)
        row_actions.addWidget(self.btn_stop, stretch=1)
        row_actions.addWidget(self.btn_close, stretch=1)
        layout.addLayout(row_actions)

    def update_preview_label(self):
        prefix = self.input_prefix.text().strip()
        f_group = self.spin_from.value()
        t_group = self.spin_to.value()
        slots = self.spin_slots.value()
        if f_group > t_group:
            self.lbl_preview.setText("⚠️ Số nhóm bắt đầu không được lớn hơn số nhóm kết thúc!")
            return
        total_groups = (t_group - f_group + 1)
        total_profiles = total_groups * slots
        start_name = f"{prefix}{f_group}-1"
        end_name = f"{prefix}{t_group}-{slots}"
        self.lbl_preview.setText(f"📊 Dự kiến tạo: {total_profiles} profiles ({start_name} -> {end_name})")

    def load_groups(self):
        cur_text = self.combo_group.currentText().strip()
        self.combo_group.clear()
        groups = fetch_gpm_groups(self.api_url)
        for g in groups:
            self.combo_group.addItem(g)
        if cur_text:
            idx = self.combo_group.findText(cur_text)
            if idx >= 0:
                self.combo_group.setCurrentIndex(idx)
            else:
                self.combo_group.setEditText(cur_text)
        else:
            idx = self.combo_group.findText("US")
            if idx >= 0:
                self.combo_group.setCurrentIndex(idx)

    def append_log(self, text):
        self.log_console.append(text)
        self.log_console.moveCursor(QTextCursor.MoveOperation.End)

    def start_creation(self):
        names_to_create = []
        if self.tabs.currentIndex() == 0:
            prefix = self.input_prefix.text().strip()
            f_group = self.spin_from.value()
            t_group = self.spin_to.value()
            slots = self.spin_slots.value()
            if f_group > t_group:
                QMessageBox.warning(self, "Lỗi dải số", "Nhóm bắt đầu phải nhỏ hơn hoặc bằng nhóm kết thúc!")
                return
            for g in range(f_group, t_group + 1):
                for s in range(1, slots + 1):
                    names_to_create.append(f"{prefix}{g}-{s}")
        else:
            raw = self.text_custom_names.toPlainText().strip()
            for line in raw.splitlines():
                c = line.strip()
                if c and not c.startswith("#"):
                    names_to_create.append(c)

        if not names_to_create:
            QMessageBox.warning(self, "Thông báo", "Vui lòng nhập hoặc cấu hình ít nhất 1 tên profile!")
            return

        group = self.combo_group.currentText().strip() or "All"
        proxy = self.input_proxy.text().strip()
        canvas = self.cb_canvas.isChecked()
        client_rect = self.cb_client_rect.isChecked()
        webgl = self.cb_webgl.isChecked()
        audio = self.cb_audio.isChecked()
        font = self.cb_font.isChecked()
        webrtc = self.cb_webrtc.isChecked()
        skip_existing = self.cb_skip_existing.isChecked()

        self.progress_bar.setRange(0, len(names_to_create))
        self.progress_bar.setValue(0)
        self.log_console.clear()
        self.append_log(f"🚀 Bắt đầu tạo {len(names_to_create)} profile trên GPM (Nhóm: {group})...")

        self.btn_start.setEnabled(False)
        self.btn_stop.setEnabled(True)

        self.worker = GpmBulkCreateWorker(
            api_url=self.api_url,
            profile_names=names_to_create,
            group=group,
            proxy=proxy,
            canvas=canvas,
            font=font,
            webrtc=webrtc,
            client_rect=client_rect,
            webgl=webgl,
            audio=audio,
            skip_existing=skip_existing
        )
        self.worker.log_signal.connect(self.append_log)
        self.worker.progress_signal.connect(self.on_worker_progress)
        self.worker.finished_signal.connect(self.on_worker_finished)
        self.worker.start()

    def on_worker_progress(self, current, total, msg):
        self.progress_bar.setValue(current)

    def on_worker_finished(self, created, skipped, failed):
        self.btn_start.setEnabled(True)
        self.btn_stop.setEnabled(False)
        self.append_log("=" * 45)
        self.append_log(f"🎉 HOÀN TẤT: Tạo mới: {created} | Bỏ qua: {skipped} | Thất bại: {failed}")
        QMessageBox.information(
            self,
            "Hoàn tất tạo Profile",
            f"Đã hoàn thành tiến trình!\n\n"
            f"• Tạo mới thành công: {created}\n"
            f"• Bỏ qua (đã có sẵn): {skipped}\n"
            f"• Thất bại: {failed}"
        )

    def stop_creation(self):
        if self.worker and self.worker.isRunning():
            self.worker.stop()
            self.btn_stop.setEnabled(False)
            self.append_log("⏳ Đang dừng tiến trình, vui lòng đợi xong profile hiện tại...")


# --- GIAO DIỆN CHÍNH (GUI) ---
class MainWindow(QWidget):
    background_log_signal = pyqtSignal(str)
    vpn_gpm_finished_signal = pyqtSignal()
    gpm_api_detected_signal = pyqtSignal(str)
    otp_received_signal = pyqtSignal(str)
    auto_advance_next_signal = pyqtSignal()
    trigger_change_name_avatar_signal = pyqtSignal()
    username_updated_signal = pyqtSignal(str, str)  # new_username, account_email

    def __init__(self):
        super().__init__()
        self.worker = None
        self.vpn_gpm_running = False
        self.otp_running = False
        self.tiktok_update_running = False
        self._auto_gpm_after_otp = False
        self._pending_auto_az_gpm = False
        self._auto_advance_after_profile_update = False
        self.active_gpm_profile = None
        self.account_gpm_map = {}
        self.gemini_watch_enabled = False
        self.gemini_auto_patch_on_fail = False
        self.user_record_running = False
        self.global_stop_event = threading.Event()
        self.global_pause_event = threading.Event()
        self.global_pause_event.set()
        self.otp_auto_timer = None
        self.background_log_signal.connect(self.update_log)
        self.vpn_gpm_finished_signal.connect(self.on_vpn_gpm_finished)
        self.gpm_api_detected_signal.connect(self.on_gpm_api_detected)
        self.otp_received_signal.connect(self.on_otp_received)
        self.auto_advance_next_signal.connect(self._on_auto_advance_next)
        self.trigger_change_name_avatar_signal.connect(self.trigger_change_name_avatar)
        self.username_updated_signal.connect(self._on_username_updated)
        self.initUI()

        # Tự động quét API / khởi động GPM & giải License sau 1.2s khi mở app
        QTimer.singleShot(1200, self.trigger_scan_or_launch_gpm)

    def wait_if_paused_or_stopped(self, sleep_seconds=0):
        """Đợi nếu đang Tạm Dừng; trả về True nếu đã bấm STOP."""
        if self.global_stop_event.is_set():
            return True
        if sleep_seconds > 0:
            end_time = time.time() + sleep_seconds
            while time.time() < end_time:
                if self.global_stop_event.is_set():
                    return True
                while not self.global_pause_event.is_set():
                    if self.global_stop_event.is_set():
                        return True
                    time.sleep(0.15)
                remaining = end_time - time.time()
                if remaining > 0:
                    time.sleep(min(0.15, remaining))
        else:
            while not self.global_pause_event.is_set():
                if self.global_stop_event.is_set():
                    return True
                time.sleep(0.15)
        return self.global_stop_event.is_set()

    def is_any_task_running(self):
        return bool(
            (self.worker and self.worker.isRunning())
            or self.vpn_gpm_running
            or self.otp_running
            or self.tiktok_update_running
            or (self.otp_auto_timer and self.otp_auto_timer.isActive())
        )

    def on_gpm_api_detected(self, api_url):
        if api_url:
            self.gpm_api_input.setText(api_url)

    def trigger_scan_or_launch_gpm(self):
        import threading
        def run():
            auto_detect_or_launch_gpm(
                log_func=self.background_log_signal.emit,
                update_api_callback=self.gpm_api_detected_signal.emit
            )
        threading.Thread(target=run, daemon=True).start()

    def initUI(self):
        self.setWindowTitle(f'Get OAuth2 Token & Outlook Loader - Hao Automation (v{APP_VERSION})')
        self.setFixedWidth(750)
        self.setFixedHeight(815)
        self.setStyleSheet("""
            QWidget {
                background-color: #121212;
                color: #e0e0e0;
                font-family: 'Segoe UI', Arial;
                font-size: 13px;
            }
            QLabel { 
                color: #bb86fc; 
                font-weight: bold; 
            }
            QLineEdit {
                background-color: #1e1e1e;
                border: 1px solid #333;
                border-radius: 4px;
                padding: 8px;
                color: #ffffff;
            }
            QPushButton {
                border-radius: 4px;
                padding: 10px;
                font-weight: bold;
            }
        """)

        main_layout = QVBoxLayout()

        # Ô 1: Nhập hoặc chọn tài khoản Hotmail cần lấy (tk|mk)
        acc_layout = QHBoxLayout()
        self.acc_combo = QComboBox()
        self.acc_combo.setEditable(True)
        self.acc_combo.setStyleSheet("""
            QComboBox { background-color: #1e1e1e; border: 1px solid #333; padding: 6px; border-radius: 4px; color: #ffffff; font-size: 12px; }
            QComboBox QAbstractItemView { background-color: #1e1e1e; color: #ffffff; selection-background-color: #1976d2; }
        """)
        self.acc_combo.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.acc_input = self.acc_combo.lineEdit()
        self.acc_input.setPlaceholderText("Dán hoặc chọn tài khoản (hỗ trợ cả chuỗi dài: userid|mk|email|mk|token...)")

        self.btn_prev_acc = QPushButton("◀")
        self.btn_prev_acc.setToolTip("Quay lại tài khoản trước trong danh sách")
        self.btn_prev_acc.setStyleSheet("padding: 8px 10px; background-color: #37474f; color: white; font-weight: bold; border-radius: 4px;")
        self.btn_prev_acc.clicked.connect(self.select_prev_account)

        self.btn_next_acc = QPushButton("▶")
        self.btn_next_acc.setToolTip("Chuyển sang tài khoản tiếp theo trong danh sách")
        self.btn_next_acc.setStyleSheet("padding: 8px 10px; background-color: #37474f; color: white; font-weight: bold; border-radius: 4px;")
        self.btn_next_acc.clicked.connect(self.select_next_account)

        self.btn_manage_accounts = QPushButton("📋 Danh Sách TK")
        self.btn_manage_accounts.setStyleSheet("padding: 8px 12px; background-color: #1565c0; color: white; font-weight: bold; border-radius: 4px;")
        self.btn_manage_accounts.setToolTip("Nhập danh sách tài khoản Hotmail cần lấy (mỗi dòng 1 tài khoản)")
        self.btn_manage_accounts.clicked.connect(self.open_target_accounts_dialog)

        acc_layout.addWidget(QLabel("<b>Tài khoản cần lấy:</b>"))
        acc_layout.addWidget(self.btn_prev_acc)
        acc_layout.addWidget(self.acc_combo, stretch=1)
        acc_layout.addWidget(self.btn_next_acc)
        acc_layout.addWidget(self.btn_manage_accounts)
        main_layout.addLayout(acc_layout)

        # Ô 2: Nhập / Chọn email khôi phục từ List
        recovery_layout = QHBoxLayout()
        self.recovery_combo = QComboBox()
        self.recovery_combo.setEditable(True)
        self.recovery_combo.lineEdit().setPlaceholderText("Chọn hoặc nhập email khôi phục: tk|mk|outh2|clientId")
        self.recovery_combo.setStyleSheet("""
            QComboBox { background-color: #1e1e1e; border: 1px solid #333; padding: 6px; border-radius: 4px; color: #03dac6; font-size: 12px; }
            QComboBox QAbstractItemView { background-color: #1e1e1e; color: #03dac6; selection-background-color: #00796b; }
        """)
        self.recovery_combo.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)

        self.btn_get_recovery_otp = QPushButton("📩 Lấy OTP")
        self.btn_get_recovery_otp.setStyleSheet("padding: 8px 12px; background-color: #0288d1; color: white; font-weight: bold; border-radius: 4px;")
        self.btn_get_recovery_otp.setToolTip("Lấy mã OTP thủ công cho email khôi phục đang được chọn")
        self.btn_get_recovery_otp.clicked.connect(self.fetch_recovery_otp_manual)

        self.btn_manage_recovery = QPushButton("📋 Danh Sách Email")
        self.btn_manage_recovery.setStyleSheet("padding: 8px 12px; background-color: #00796b; color: white; font-weight: bold; border-radius: 4px;")
        self.btn_manage_recovery.clicked.connect(self.open_recovery_dialog)

        recovery_layout.addWidget(QLabel("<b>Email Khôi Phục:</b>"))
        recovery_layout.addWidget(self.recovery_combo, stretch=1)
        recovery_layout.addWidget(self.btn_get_recovery_otp)
        recovery_layout.addWidget(self.btn_manage_recovery)
        main_layout.addLayout(recovery_layout)

        # Ô 3: Tên profile GPM cần mở sau khi VPN đã kết nối thành công + Số nhảy + Nút Nạp gán GPM
        gpm_layout = QHBoxLayout()
        self.gpm_profile_input = QLineEdit()
        self.gpm_profile_input.setPlaceholderText("Ví dụ: SA-75-1")
        self.gpm_profile_input.setText("")
        self.gpm_profile_input.setFixedWidth(165)
        self.gpm_profile_input.setStyleSheet("background-color: #1e1e1e; border: 1px solid #333; padding: 8px; border-radius: 4px; color: #ffcc80;")

        self.gpm_max_slot_spin = QSpinBox()
        self.gpm_max_slot_spin.setRange(1, 99)
        self.gpm_max_slot_spin.setValue(5)
        self.gpm_max_slot_spin.setFixedWidth(92)
        self.gpm_max_slot_spin.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.gpm_max_slot_spin.setToolTip("Số đuôi tối đa trước khi nhảy nhóm GPM (ví dụ điền 3: -1 → -2 → -3 rồi lên nhóm mới)")
        self.gpm_max_slot_spin.setStyleSheet("background-color: #1e1e1e; border: 1px solid #333; padding: 5px 6px; border-radius: 4px; color: #80cbc4; font-size: 14px; font-weight: bold;")

        self.btn_bind_accounts_gpm = QPushButton("🔗 Nạp")
        self.btn_bind_accounts_gpm.setStyleSheet("padding: 8px 12px; background-color: #0277bd; color: white; border-radius: 4px; font-weight: bold;")
        self.btn_bind_accounts_gpm.setToolTip("Nạp danh sách tài khoản và định danh sẵn từng User/Email gắn với đúng Profile GPM theo số nhảy")
        self.btn_bind_accounts_gpm.clicked.connect(self.bind_accounts_to_gpm_profiles)

        self.btn_bulk_create_gpm = QPushButton("⚡ Tạo Profile Auto")
        self.btn_bulk_create_gpm.setStyleSheet("padding: 8px 14px; background-color: #7b1fa2; color: white; border-radius: 4px; font-weight: bold;")
        self.btn_bulk_create_gpm.setToolTip("Mở công cụ tự động tạo profile GPM hàng loạt không cần bấm tay!")
        self.btn_bulk_create_gpm.clicked.connect(self.open_bulk_create_gpm_dialog)

        gpm_layout.addWidget(QLabel("<b>Profile GPM:</b>"))
        gpm_layout.addWidget(self.gpm_profile_input)
        gpm_layout.addWidget(QLabel("<b>Số nhảy:</b>"))
        gpm_layout.addWidget(self.gpm_max_slot_spin)
        gpm_layout.addWidget(self.btn_bind_accounts_gpm)
        gpm_layout.addWidget(self.btn_bulk_create_gpm, stretch=1)
        main_layout.addLayout(gpm_layout)

        # Ô 4: Local API GPM có thể thay đổi trực tiếp trên GUI
        gpm_api_layout = QHBoxLayout()
        self.gpm_api_input = QLineEdit()
        self.gpm_api_input.setPlaceholderText("Ví dụ: http://127.0.0.1:13600/api/v3")
        self.gpm_api_input.setText("http://127.0.0.1:13600/api/v3")
        self.gpm_api_input.setStyleSheet("background-color: #1e1e1e; border: 1px solid #333; padding: 8px; border-radius: 4px; color: #80cbc4;")
        
        self.btn_scan_gpm_api = QPushButton("🔍 Quét API / Mở GPM")
        self.btn_scan_gpm_api.setStyleSheet("padding: 8px 12px; background-color: #00695c; color: white; border-radius: 4px; font-weight: bold;")
        self.btn_scan_gpm_api.setToolTip("Tự động quét cổng API hoặc mở GPMLogin & vượt License nếu chưa chạy!")
        self.btn_scan_gpm_api.clicked.connect(self.trigger_scan_or_launch_gpm)

        gpm_api_layout.addWidget(QLabel("<b>GPM Local API:</b>"))
        gpm_api_layout.addWidget(self.gpm_api_input, stretch=1)
        gpm_api_layout.addWidget(self.btn_scan_gpm_api)
        main_layout.addLayout(gpm_api_layout)

        # Cấu hình TikTok Profile (Đổi avatar & tên nick)
        tiktok_profile_layout = QHBoxLayout()
        
        self.cb_change_nickname = QCheckBox("Đổi tên nick TikTok")
        self.cb_change_nickname.setChecked(True)
        self.cb_change_nickname.setStyleSheet("color: #e0e0e0; font-weight: bold;")
        
        self.btn_manage_nicknames = QPushButton("📝 List Tên Nick")
        self.btn_manage_nicknames.setStyleSheet("padding: 6px 12px; background-color: #5c6bc0; color: white; border-radius: 4px; font-weight: bold;")
        self.btn_manage_nicknames.clicked.connect(self.open_nicknames_dialog)

        self.cb_change_avatar = QCheckBox("Đổi Avatar TikTok")
        self.cb_change_avatar.setChecked(True)
        self.cb_change_avatar.setStyleSheet("color: #e0e0e0; font-weight: bold; margin-left: 15px;")
        
        self.btn_open_avatars_folder = QPushButton("📁 Thư mục Avatar")
        self.btn_open_avatars_folder.setStyleSheet("padding: 6px 12px; background-color: #8d6e63; color: white; border-radius: 4px; font-weight: bold;")
        self.btn_open_avatars_folder.clicked.connect(self.open_avatars_folder)

        tiktok_profile_layout.addWidget(self.cb_change_nickname)
        tiktok_profile_layout.addWidget(self.btn_manage_nicknames)
        tiktok_profile_layout.addWidget(self.cb_change_avatar)
        tiktok_profile_layout.addWidget(self.btn_open_avatars_folder)
        tiktok_profile_layout.addStretch()
        main_layout.addLayout(tiktok_profile_layout)



        # --- 1. DÒNG 1: Ô KẾT QUẢ + COPY KẾT QUẢ + LẤY OTP ---
        result_container = QVBoxLayout()
        result_container.addWidget(QLabel("<b>Kết quả (userid|tk|mk|outh2|clientId):</b>"))
        
        row1 = QHBoxLayout()
        self.result_output = QLineEdit()
        self.result_output.setReadOnly(True)
        self.result_output.setStyleSheet("background-color: #1a2e1a; border: 1px solid #2e7d32; padding: 6px; border-radius: 4px; color: #81c784; font-weight: bold;")
        
        btn_copy_res = QPushButton("Copy kết quả")
        btn_copy_res.setStyleSheet("background-color: #2e7d32; color: white; padding: 6px 12px; border-radius: 4px; font-weight: bold;")
        btn_copy_res.setToolTip("Copy kết quả của tài khoản vừa chạy")
        btn_copy_res.clicked.connect(self.copy_result)

        btn_all_results = QPushButton("📋 Tất Cả Kết Quả")
        btn_all_results.setStyleSheet("background-color: #00796b; color: white; padding: 6px 12px; border-radius: 4px; font-weight: bold;")
        btn_all_results.setToolTip("Mở danh sách toàn bộ kết quả đã lấy thành công trong results.txt")
        btn_all_results.clicked.connect(self.open_results_dialog)

        btn_get_otp_top = QPushButton("📩 Lấy OTP")
        btn_get_otp_top.setStyleSheet("background-color: #0288d1; color: white; padding: 6px 12px; border-radius: 4px; font-weight: bold;")
        btn_get_otp_top.setToolTip("Chỉ quét và copy mã OTP (không tự động mở GPM/VPN)")
        btn_get_otp_top.clicked.connect(lambda: self.fetch_and_copy_otp(auto_gpm=False))

        btn_get_otp_gpm_top = QPushButton("🚀 OTP + GPM")
        btn_get_otp_gpm_top.setStyleSheet("background-color: #6a1b9a; color: white; padding: 6px 12px; border-radius: 4px; font-weight: bold;")
        btn_get_otp_gpm_top.setToolTip("Lấy OTP xong tự động đếm 3s bật VPN + mở GPM")
        btn_get_otp_gpm_top.clicked.connect(lambda: self.fetch_and_copy_otp(auto_gpm=True))
        
        row1.addWidget(self.result_output)
        row1.addWidget(btn_copy_res)
        row1.addWidget(btn_all_results)
        row1.addWidget(btn_get_otp_top)
        row1.addWidget(btn_get_otp_gpm_top)
        result_container.addLayout(row1)
        main_layout.addLayout(result_container)

        # --- 2. DÒNG 2: COPY TÀI KHOẢN + COPY EMAIL + COPY MẬT KHẨU + COPY OTP + PLAY VPN+GPM + ĐỔI TÊN+AVATAR ---
        row2 = QHBoxLayout()
        
        btn_copy_tk = QPushButton("Copy Tài Khoản")
        btn_copy_tk.setStyleSheet("padding: 10px 6px; background-color: #00897b; color: white; font-weight: bold; border-radius: 4px;")
        btn_copy_tk.setToolTip("Copy tên tài khoản / username (ví dụ: user3358461781195)")
        btn_copy_tk.clicked.connect(self.copy_account_only)

        btn_copy_email = QPushButton("Copy Email")
        btn_copy_email.setStyleSheet("padding: 10px 6px; background-color: #0277bd; color: white; font-weight: bold; border-radius: 4px;")
        btn_copy_email.setToolTip("Copy địa chỉ Email Hotmail")
        btn_copy_email.clicked.connect(self.copy_email_only)

        btn_copy_mk = QPushButton("Copy Mật Khẩu")
        btn_copy_mk.setStyleSheet("padding: 10px 6px; background-color: #5e35b1; color: white; font-weight: bold; border-radius: 4px;")
        btn_copy_mk.setToolTip("Copy mật khẩu tài khoản")
        btn_copy_mk.clicked.connect(self.copy_password_only)

        btn_copy_otp = QPushButton("Copy OTP")
        btn_copy_otp.setStyleSheet("padding: 10px 6px; background-color: #d81b60; color: white; font-weight: bold; border-radius: 4px;")
        btn_copy_otp.setToolTip("Chỉ quét và copy mã OTP riêng (không chạy GPM)")
        btn_copy_otp.clicked.connect(lambda: self.fetch_and_copy_otp(auto_gpm=False))

        # Nút ở vị trí thứ 5: Copy Link & Đổi VPN sang US
        self.btn_play_vpn_gpm = QPushButton("Play VPN+GPM")
        self.btn_play_vpn_gpm.setStyleSheet("padding: 10px 6px; background-color: #37474f; color: white; font-weight: bold; border-radius: 4px;")
        self.btn_play_vpn_gpm.clicked.connect(self.copy_link_and_vpn)
        self.btn_play_vpn_gpm.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)

        # Nút ở vị trí thứ 6: Đổi Tên + Avatar TikTok
        self.btn_change_name_avatar = QPushButton("Đổi Tên + Avatar")
        self.btn_change_name_avatar.setStyleSheet("padding: 10px 6px; background-color: #e65100; color: white; font-weight: bold; border-radius: 4px;")
        self.btn_change_name_avatar.clicked.connect(self.trigger_change_name_avatar)
        self.btn_change_name_avatar.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)

        # Đưa cả 6 nút vào row2 với stretch=1 để cân đối hoàn toàn
        row2.addWidget(btn_copy_tk, stretch=1)
        row2.addWidget(btn_copy_email, stretch=1)
        row2.addWidget(btn_copy_mk, stretch=1)
        row2.addWidget(btn_copy_otp, stretch=1)
        row2.addWidget(self.btn_play_vpn_gpm, stretch=1)
        row2.addWidget(self.btn_change_name_avatar, stretch=1)
        main_layout.addLayout(row2)

        # --- DÒNG MỚI RIÊNG BIỆT: CHẾ ĐỘ ĐĂNG NHẬP GPM BẰNG EMAIL + MK + OTP HOTMAIL & AUTO A->Z ---
        row_auto = QHBoxLayout()

        self.btn_auto_az = QPushButton("⚡ AUTO A→Z (Lấy OAuth2 → GPM Email+OTP)")
        self.btn_auto_az.setStyleSheet("padding: 10px; background-color: #00897b; color: white; font-weight: bold; border-radius: 4px;")
        self.btn_auto_az.setToolTip("Bước 1: Lấy OAuth2 Hotmail & đóng Chrome phụ -> Bước 2: Bật VPN US + Mở GPM -> Bước 3: Điền Email + MK + OTP Hotmail vào TikTok & Chẩn đoán AI")
        self.btn_auto_az.clicked.connect(self.start_auto_az_process)
        self.btn_auto_az.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)

        self.btn_gpm_email_login = QPushButton("🔑 Login GPM (Email + MK + OTP)")
        self.btn_gpm_email_login.setStyleSheet("padding: 10px; background-color: #3949ab; color: white; font-weight: bold; border-radius: 4px;")
        self.btn_gpm_email_login.setToolTip("Dành cho nick đã có OAuth2: Bật VPN US -> Mở GPM Chrome -> Vào TikTok điền Email + MK + tự lấy OTP Hotmail + AI báo lỗi")
        self.btn_gpm_email_login.clicked.connect(self.start_gpm_email_otp_only)
        self.btn_gpm_email_login.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)

        row_auto.addWidget(self.btn_auto_az, stretch=1)
        row_auto.addWidget(self.btn_gpm_email_login, stretch=1)
        main_layout.addLayout(row_auto)

        # --- 3. DÒNG 3: PLAY + TẠM DỪNG + STOP + XÓA LOG + CẬP NHẬT ---
        row3 = QHBoxLayout()
        
        self.btn_start = QPushButton("PLAY")
        self.btn_start.setStyleSheet("padding: 10px; background-color: #4caf50; color: white; font-weight: bold; border-radius: 4px;")
        self.btn_start.clicked.connect(self.start_process)

        self.btn_pause = QPushButton("TẠM DỪNG")
        self.btn_pause.setStyleSheet("padding: 10px; background-color: #ff9800; color: white; font-weight: bold; border-radius: 4px;")
        self.btn_pause.clicked.connect(self.toggle_pause)

        self.btn_stop = QPushButton("STOP")
        self.btn_stop.setStyleSheet("padding: 10px; background-color: #cf6679; color: white; font-weight: bold; border-radius: 4px;")
        self.btn_stop.clicked.connect(self.stop_process)

        self.btn_clear = QPushButton("XÓA LOG")
        self.btn_clear.setStyleSheet("padding: 10px; background-color: #333; color: #bbb; border-radius: 4px; font-weight: bold;")
        self.btn_clear.clicked.connect(lambda: self.log_output.clear())

        self.btn_update = QPushButton("🔄 CẬP NHẬT")
        self.btn_update.setStyleSheet("padding: 10px; background-color: #1565c0; color: white; border-radius: 4px; font-weight: bold;")
        self.btn_update.clicked.connect(self.manual_check_update)

        self.btn_gemini_cli = QPushButton("🤖 Gemini CLI")
        self.btn_gemini_cli.setStyleSheet("padding: 10px; background-color: #4a148c; color: white; border-radius: 4px; font-weight: bold;")
        self.btn_gemini_cli.setToolTip("Kiểm tra trạng thái hoặc mở cửa sổ đăng nhập Gemini CLI")
        self.btn_gemini_cli.clicked.connect(self.open_gemini_cli_login)

        row3.addWidget(self.btn_start, stretch=1)
        row3.addWidget(self.btn_pause, stretch=1)
        row3.addWidget(self.btn_stop, stretch=1)
        row3.addWidget(self.btn_clear, stretch=1)
        row3.addWidget(self.btn_update, stretch=1)
        row3.addWidget(self.btn_gemini_cli, stretch=1)
        main_layout.addLayout(row3)

        # Khu vực hiển thị Log
        main_layout.addWidget(QLabel("<b>Trạng thái hệ thống:</b>"))
        self.log_output = QTextEdit()
        self.log_output.setReadOnly(True)
        self.log_output.setStyleSheet("""
            background-color: #000000; 
            color: #00ff00; 
            font-family: 'Consolas', monospace; 
            font-size: 10pt; 
            border-radius: 4px;
            padding: 10px;
            border: 1px solid #333;
        """)
        main_layout.addWidget(self.log_output)

        self.setLayout(main_layout)
        self.refresh_recovery_combo()
        self.load_settings_to_gui()

        # Tự động lưu cấu hình mỗi khi người dùng thay đổi giá trị trên giao diện
        self.acc_combo.currentIndexChanged.connect(self.on_acc_combo_index_changed)
        self.acc_combo.activated.connect(self.on_acc_combo_index_changed)
        self.acc_input.textChanged.connect(self.save_settings_from_gui)
        self.recovery_combo.currentTextChanged.connect(self.save_settings_from_gui)
        self.gpm_profile_input.textChanged.connect(self.save_settings_from_gui)
        self.gpm_max_slot_spin.valueChanged.connect(self.save_settings_from_gui)
        self.gpm_api_input.textChanged.connect(self.save_settings_from_gui)
        self.cb_change_nickname.toggled.connect(self.save_settings_from_gui)
        self.cb_change_avatar.toggled.connect(self.save_settings_from_gui)

    def get_current_raw_account(self):
        """Luôn lấy chuỗi tài khoản gốc đầy đủ (userid|email|mk|...), tự khôi phục nếu ô nhập đang hiện nhãn rút gọn '[user] email'."""
        txt = clean_account_string(self.acc_input.text().strip())
        if '|' in txt:
            return txt

        # Nếu không có dấu '|', kiểm tra itemData của dòng đang chọn trên combobox
        idx = self.acc_combo.currentIndex()
        if idx >= 0:
            raw_data = self.acc_combo.itemData(idx)
            if raw_data:
                clean_raw = clean_account_string(raw_data)
                em_in_txt = re.search(r'[a-zA-Z0-9_.+-]+@[a-zA-Z0-9-]+\.[a-zA-Z0-9-.]+', txt)
                if not txt or (em_in_txt and em_in_txt.group(0).lower() in clean_raw.lower()):
                    self.acc_input.blockSignals(True)
                    self.acc_input.setText(clean_raw)
                    self.acc_input.blockSignals(False)
                    return clean_raw

        # Dự phòng: tìm trong danh sách target_accounts.txt theo email xuất hiện trong chuỗi
        m_em = re.search(r'[a-zA-Z0-9_.+-]+@[a-zA-Z0-9-]+\.[a-zA-Z0-9-.]+', txt)
        if m_em:
            found_em = m_em.group(0).lower()
            for acc in load_target_accounts():
                c_acc = clean_account_string(acc)
                if found_em in c_acc.lower() and '|' in c_acc:
                    self.acc_input.blockSignals(True)
                    self.acc_input.setText(c_acc)
                    self.acc_input.blockSignals(False)
                    return c_acc
        return txt

    def _get_mapped_gpm_for_raw(self, raw):
        if not raw or not self.account_gpm_map:
            return None
        tk_user, _, em, _ = extract_tiktok_and_hotmail_creds(raw)
        if em and em.lower() in self.account_gpm_map:
            return self.account_gpm_map[em.lower()]
        if tk_user and tk_user.lower() in self.account_gpm_map:
            return self.account_gpm_map[tk_user.lower()]
        return None

    def _sync_gpm_for_account(self, raw):
        mapped = self._get_mapped_gpm_for_raw(raw)
        if mapped:
            self.gpm_profile_input.blockSignals(True)
            self.gpm_profile_input.setText(mapped)
            self.gpm_profile_input.blockSignals(False)
            return mapped
        return None

    def on_acc_combo_index_changed(self, index):
        if index >= 0:
            raw = self.acc_combo.itemData(index)
            if raw:
                QTimer.singleShot(0, lambda r=raw: self.acc_input.setText(r))
                mapped_gpm = self._sync_gpm_for_account(raw)
                self.save_settings_from_gui()
                
                # Tự động nạp kết quả đã lưu vào ô kết quả nếu tài khoản này đã có kết quả trong results.txt
                em, _, _ = extract_email_and_password(raw)
                if em:
                    saved_res = find_result_by_email(em)
                    if saved_res:
                        self.result_output.setText(saved_res)
                        gpm_info = f" | GPM: {mapped_gpm}" if mapped_gpm else ""
                        self.log_output.append(f"🔍 [Lịch sử] Đã tự động nạp kết quả OAuth2 của {em}{gpm_info} vào ô kết quả.")
                    else:
                        self.result_output.clear()

    def refresh_acc_combo(self, select_account=None, prefer_first_if_missing=False):
        target = clean_account_string(select_account) if select_account else clean_account_string(self.acc_combo.currentText())
        self.acc_combo.blockSignals(True)
        self.acc_combo.clear()
        
        accounts = load_target_accounts()
        completed_emails = load_successful_account_emails()
        
        selected_index = -1
        m_target_em = re.search(r'[a-zA-Z0-9_.+-]+@[a-zA-Z0-9-]+\.[a-zA-Z0-9-.]+', target or "")
        target_em_low = m_target_em.group(0).lower() if m_target_em else ""

        for idx, acc in enumerate(accounts):
            clean_acc = clean_account_string(acc)
            em, _, _ = extract_email_and_password(clean_acc)
            is_ok = bool(em and em.lower() in completed_emails)
            status_tag = "✅ [OK]" if is_ok else "⏳"
            
            parts = [p.strip() for p in clean_acc.split('|') if p.strip()]
            user_prefix = ""
            if em and parts:
                em_idx = -1
                for i, p in enumerate(parts):
                    if p.lower() == em.lower():
                        em_idx = i
                        break
                if em_idx > 0:
                    user_prefix = f"[{parts[0]}] "

            if em:
                mapped_gpm = self._get_mapped_gpm_for_raw(clean_acc)
                gpm_tag = f"[{mapped_gpm}] " if mapped_gpm else ""
                display_text = f"{status_tag} {gpm_tag}{user_prefix}{em}"
            else:
                display_text = f"{status_tag} {clean_acc[:60]}..."

            self.acc_combo.addItem(display_text, userData=clean_acc)
            
            if target:
                target_clean = clean_account_string(target).lower()
                acc_clean = clean_acc.lower()
                if target_clean == acc_clean or (em and (em.lower() == target_em_low or em.lower() in target_clean)):
                    selected_index = idx

        self.acc_combo.blockSignals(False)
        
        if selected_index >= 0:
            self.acc_combo.blockSignals(True)
            self.acc_combo.setCurrentIndex(selected_index)
            self.acc_combo.blockSignals(False)
            raw_val = self.acc_combo.itemData(selected_index)
            if raw_val:
                self.acc_input.setText(raw_val)
        elif accounts and (prefer_first_if_missing or '|' not in (target or '')):
            self.acc_combo.blockSignals(True)
            self.acc_combo.setCurrentIndex(0)
            self.acc_combo.blockSignals(False)
            raw_val = self.acc_combo.itemData(0)
            if raw_val:
                self.acc_input.setText(raw_val)
        elif target:
            self.acc_combo.setEditText(target)
        elif accounts:
            self.acc_combo.blockSignals(True)
            self.acc_combo.setCurrentIndex(0)
            self.acc_combo.blockSignals(False)
            raw_val = self.acc_combo.itemData(0)
            if raw_val:
                self.acc_input.setText(raw_val)

    def select_prev_account(self):
        cur_idx = self.acc_combo.currentIndex()
        if cur_idx > 0:
            self.acc_combo.setCurrentIndex(cur_idx - 1)
            raw = self.acc_combo.itemData(cur_idx - 1)
            if raw:
                self.acc_input.setText(raw)
            mapped_gpm = self._sync_gpm_for_account(raw)
            em, _, _ = extract_email_and_password(raw or "")
            show_name = em or (raw[:40] if raw else "")
            if em:
                saved_res = find_result_by_email(em)
                if saved_res:
                    self.result_output.setText(saved_res)
                else:
                    self.result_output.clear()
            gpm_info = f" | GPM: {mapped_gpm}" if mapped_gpm else ""
            self.log_output.append(f"◀ [Tài khoản] Đã quay lại tài khoản trước ({cur_idx}/{self.acc_combo.count()}): {show_name}{gpm_info}")
        else:
            self.log_output.append("ℹ️ Đang ở tài khoản đầu tiên trong danh sách.")

    def select_next_account(self):
        cur_idx = self.acc_combo.currentIndex()
        count = self.acc_combo.count()
        if cur_idx + 1 < count:
            self.acc_combo.setCurrentIndex(cur_idx + 1)
            raw = self.acc_combo.itemData(cur_idx + 1)
            if raw:
                self.acc_input.setText(raw)
            mapped_gpm = self._sync_gpm_for_account(raw)
            em, _, _ = extract_email_and_password(raw or "")
            show_name = em or (raw[:40] if raw else "")
            if em:
                saved_res = find_result_by_email(em)
                if saved_res:
                    self.result_output.setText(saved_res)
                else:
                    self.result_output.clear()
            gpm_info = f" | GPM: {mapped_gpm}" if mapped_gpm else ""
            self.log_output.append(f"▶ [Tài khoản] Đã chuyển tới tài khoản tiếp theo ({cur_idx + 2}/{count}): {show_name}{gpm_info}")
        else:
            self.log_output.append("ℹ️ Đang ở tài khoản cuối cùng trong danh sách.")

    def advance_target_account(self):
        cur_idx = self.acc_combo.currentIndex()
        count = self.acc_combo.count()
        if count == 0:
            return False
        next_idx = cur_idx + 1
        if next_idx < count:
            self.acc_combo.setCurrentIndex(next_idx)
            raw = self.acc_combo.itemData(next_idx)
            if raw:
                self.acc_input.setText(raw)
            mapped_gpm = self._sync_gpm_for_account(raw)
            em, _, _ = extract_email_and_password(raw or "")
            show_name = em or (raw[:40] if raw else "")
            if em:
                saved_res = find_result_by_email(em)
                if saved_res:
                    self.result_output.setText(saved_res)
                else:
                    self.result_output.clear()
            gpm_info = f" | GPM: {mapped_gpm}" if mapped_gpm else ""
            self.log_output.append(f"🔁 [Tài khoản tiếp theo] Đã tự động chuyển sang tài khoản ({next_idx + 1}/{count}): {show_name}{gpm_info}")
            return bool(mapped_gpm)
        else:
            self.log_output.append(f"🏁 [Tài khoản] Đã hoàn thành duyệt hết {count} tài khoản trong danh sách!")
            return False

    def open_target_accounts_dialog(self):
        dlg = TargetAccountsDialog(self)
        if dlg.exec():
            self.refresh_acc_combo(prefer_first_if_missing=True)
            self.log_output.append(f"📋 Đã cập nhật danh sách tài khoản ({len(load_target_accounts())} tài khoản).")

    def open_results_dialog(self):
        dlg = ResultsDialog(self)
        dlg.exec()

    def load_settings_to_gui(self):
        cfg = load_gui_config()
        if cfg and isinstance(cfg.get("account_gpm_map"), dict):
            self.account_gpm_map = {str(k).lower(): str(v) for k, v in cfg["account_gpm_map"].items() if k and v}
        saved_acc = cfg.get("acc_input") if cfg else None
        self.refresh_acc_combo(select_account=saved_acc)
        self.refresh_recovery_combo()
        if cfg:
            if "gpm_max_slot" in cfg and cfg["gpm_max_slot"]:
                try:
                    val_slot = max(1, min(99, int(cfg["gpm_max_slot"])))
                    self.gpm_max_slot_spin.blockSignals(True)
                    self.gpm_max_slot_spin.setValue(val_slot)
                    self.gpm_max_slot_spin.blockSignals(False)
                except Exception:
                    pass
            if "gpm_profile" in cfg and cfg["gpm_profile"]:
                saved_p = str(cfg["gpm_profile"]).strip()
                if saved_p and saved_p != "US-45-1":
                    self.gpm_profile_input.setText(saved_p)
            if "gpm_api" in cfg and cfg["gpm_api"]:
                self.gpm_api_input.setText(cfg["gpm_api"])
            if "cb_change_nickname" in cfg:
                self.cb_change_nickname.setChecked(bool(cfg["cb_change_nickname"]))
            if "cb_change_avatar" in cfg:
                self.cb_change_avatar.setChecked(bool(cfg["cb_change_avatar"]))
            if "recovery_email" in cfg and cfg["recovery_email"]:
                rec = cfg["recovery_email"]
                idx = self.recovery_combo.findText(rec)
                if idx >= 0:
                    self.recovery_combo.setCurrentIndex(idx)
                else:
                    self.recovery_combo.setEditText(rec)
        # Nếu tài khoản đang chọn đã được gán GPM thì hiển thị đúng GPM đó
        cur_raw = self.get_current_raw_account()
        if cur_raw:
            self._sync_gpm_for_account(cur_raw)
        if cfg:
            self.gemini_watch_enabled = bool(cfg.get("gemini_watch_enabled", False))
            self.gemini_auto_patch_on_fail = bool(cfg.get("gemini_auto_patch_on_fail", False))
            self._update_gemini_btn_style()

        # Nếu Profile GPM vẫn đang trống, tự động nhận diện profile có sẵn từ GPM API
        if not self.gpm_profile_input.text().strip():
            try:
                api_url = self.gpm_api_input.text().strip() or "http://127.0.0.1:13600/api/v3"
                resp = requests.get(f"{api_url}/profiles", timeout=1.5)
                if resp.status_code == 200:
                    p_data = resp.json().get("data", [])
                    if p_data and isinstance(p_data, list):
                        first_prof = p_data[0].get("name")
                        if first_prof:
                            self.gpm_profile_input.setText(first_prof)
            except Exception:
                pass

    def save_settings_from_gui(self, *args):
        try:
            raw_acc = clean_account_string(self.acc_input.text().strip())
            if '|' not in raw_acc and self.acc_combo.currentIndex() >= 0:
                item_raw = self.acc_combo.itemData(self.acc_combo.currentIndex())
                if item_raw:
                    raw_acc = clean_account_string(item_raw)
            cfg = load_gui_config()
            cfg.update({
                "acc_input": raw_acc,
                "recovery_email": self.recovery_combo.currentText().strip(),
                "gpm_profile": self.gpm_profile_input.text().strip(),
                "gpm_max_slot": int(self.gpm_max_slot_spin.value()),
                "account_gpm_map": self.account_gpm_map,
                "gpm_api": self.gpm_api_input.text().strip(),
                "cb_change_nickname": self.cb_change_nickname.isChecked(),
                "cb_change_avatar": self.cb_change_avatar.isChecked()
            })
            save_gui_config(cfg)
        except Exception:
            pass

    def closeEvent(self, event):
        self.save_settings_from_gui()
        super().closeEvent(event)

    def refresh_recovery_combo(self, select_email=None):
        target = select_email.strip() if select_email else self.recovery_combo.currentText().strip()
        self.recovery_combo.clear()
        emails = load_recovery_emails()
        for em in emails:
            self.recovery_combo.addItem(em)
        if target:
            idx = self.recovery_combo.findText(target)
            if idx >= 0:
                self.recovery_combo.setCurrentIndex(idx)
            else:
                self.recovery_combo.setEditText(target)
        elif emails:
            self.recovery_combo.setCurrentIndex(0)

    def on_recovery_email_changed(self, new_email_str):
        self.refresh_recovery_combo(select_email=new_email_str)

    def fetch_recovery_otp_manual(self):
        """Lấy OTP thủ công cho email khôi phục đang được chọn trong recovery_combo"""
        rec_text = self.recovery_combo.currentText().strip()
        if not rec_text:
            self.log_output.append("⚠️ Vui lòng chọn hoặc nhập email khôi phục để lấy OTP!")
            return

        em, _, _ = extract_email_and_password(rec_text)
        show_em = em or "email khôi phục"
        
        outh2, client_id = parse_oauth2_and_client_id(rec_text)
        if not outh2:
            self.log_output.append(f"❌ Không tìm thấy mã OAuth2 trong email khôi phục '{show_em}' (cần tk|mk|outh2|clientId)!")
            return

        target_str = f"dummy|dummy|{outh2}|{client_id}"
        self.log_output.append(f"🔍 [Thủ công] Đang quét tìm mã OTP mới cho email khôi phục: {show_em}...")
        
        def run():
            class ThreadSignal:
                def __init__(self, emit_fn):
                    self.emit_fn = emit_fn
                def emit(self, msg):
                    self.emit_fn(msg)

            sig = ThreadSignal(self.background_log_signal.emit)
            try:
                otp = get_outlook_otp_via_api(target_str, sig)
                if otp:
                    self.background_log_signal.emit(f"🎯 [Thủ công] Bắt được mã OTP: {otp}")
                    QApplication.clipboard().setText(otp)
                    self.background_log_signal.emit(f"📋 Đã tự động copy OTP {otp} vào bộ nhớ tạm thành công!")
                else:
                    self.background_log_signal.emit(f"⚠️ [Thủ công] Không tìm thấy mã OTP nào trong hộp thư của {show_em}!")
            except Exception as e:
                self.background_log_signal.emit(f"❌ [Thủ công] Lỗi khi lấy OTP: {str(e)}")

        threading.Thread(target=run, daemon=True).start()

    def open_recovery_dialog(self):
        dlg = RecoveryEmailsDialog(self)
        if dlg.exec():
            self.refresh_recovery_combo()
            self.log_output.append(f"📋 Đã cập nhật danh sách email khôi phục ({len(load_recovery_emails())} email).")

    def open_nicknames_dialog(self):
        dlg = NicknamesDialog(self)
        if dlg.exec():
            nicks = load_nicknames()
            self.log_output.append(f"📝 Đã cập nhật danh sách tên nick ({len(nicks)} tên).")

    def open_bulk_create_gpm_dialog(self):
        current_profile = self.gpm_profile_input.text().strip()
        api_url = self.gpm_api_input.text().strip()
        dlg = GpmBulkCreatorDialog(api_url=api_url, default_profile=current_profile, parent=self)
        dlg.exec()

    def open_avatars_folder(self):
        os.makedirs(AVATARS_DIR, exist_ok=True)
        try:
            if sys.platform == "win32":
                os.startfile(AVATARS_DIR)
            else:
                subprocess.run(["xdg-open", AVATARS_DIR])
            self.log_output.append(f"📁 Đã mở thư mục avatar: {AVATARS_DIR}")
        except Exception as e:
            self.log_output.append(f"⚠️ Không thể mở thư mục avatar: {e}")

    def get_recovery_list(self):
        current_input = self.recovery_combo.currentText().strip()
        emails = load_recovery_emails()
        
        result_list = []
        if current_input:
            result_list.append(current_input)
            
        for em in emails:
            if em not in result_list:
                result_list.append(em)
                
        return result_list

    def run_tiktok_profile_update(self, remote_address, chosen_nick, chosen_avatar, profile_id=None, api_url=None, account_email=None, chosen_username=None):
        """Tự động hoàn toàn từ Trang chủ -> Vào Profile -> Bấm Edit profile -> Thay Avatar, Tên Nick & Username -> Bấm Lưu qua CDP."""
        if not chosen_nick and not chosen_avatar and not chosen_username:
            return

        def update_thread():
            try:
                self.background_log_signal.emit(f"🔄 [TikTok] Đang kết nối tới trình duyệt qua CDP ({remote_address})...")
                patch_playwright_driver()
                from playwright.sync_api import sync_playwright

                with sync_playwright() as p:
                    # 1. Kết nối trực tiếp vào GPM Chrome đang mở (kèm cơ chế thử lại nếu Chrome đang bận/khởi động)
                    browser = None
                    last_conn_err = None
                    for conn_attempt in range(1, 61):
                        try:
                            browser = p.chromium.connect_over_cdp(remote_address, timeout=4000)
                            if browser:
                                break
                        except Exception as ce:
                            last_conn_err = ce
                            if conn_attempt % 5 == 0:
                                self.background_log_signal.emit(f"⏳ [TikTok] Đang đợi Chrome khởi động & mở cổng CDP ({conn_attempt}/60s)...")
                            time.sleep(1)

                    if not browser:
                        self.background_log_signal.emit(f"⚠️ [TikTok] Không thể kết nối CDP ({remote_address}) sau 60s: {last_conn_err}")
                        return

                    self.background_log_signal.emit(f"✅ [TikTok] Đã kết nối CDP thành công tới Chrome (sau {conn_attempt}s)!")

                    contexts = browser.contexts
                    if not contexts:
                        self.background_log_signal.emit("⚠️ [TikTok] Không tìm thấy browser context trên GPM.")
                        return

                    context = contexts[0]
                    pages = context.pages

                    # Tìm tab TikTok đang mở hoặc lấy tab hiện tại
                    target_page = None
                    for pg in pages:
                        if "tiktok.com" in pg.url:
                            target_page = pg
                            break

                    if not target_page:
                        if pages:
                            target_page = pages[0]
                            self.background_log_signal.emit("🌐 [TikTok] Đang mở trang tiktok.com...")
                            target_page.goto("https://www.tiktok.com/", wait_until="domcontentloaded", timeout=30000)
                        else:
                            target_page = context.new_page()
                            self.background_log_signal.emit("🌐 [TikTok] Đang mở trang tiktok.com...")
                            target_page.goto("https://www.tiktok.com/", wait_until="domcontentloaded", timeout=30000)

                    # 2. BƯỚC 1: TỰ ĐỘNG VÀO TRANG CÁ NHÂN (PROFILE) TỪ TRANG CHỦ
                    self.background_log_signal.emit(f"🔍 [TikTok] Đang ở URL: {target_page.url}")
                    target_page.wait_for_timeout(2500)
                    dismiss_tiktok_popups(target_page, self.background_log_signal)

                    # Kiểm tra xem đã ở sẵn trong Profile chưa (URL có chứa /@)
                    if "/@" not in target_page.url:
                        self.background_log_signal.emit("🚀 [Bước 1: Từ Trang chủ] Đang tự động tìm lối vào Profile...")
                        
                        # Chờ tối đa 6 giây để TikTok nạp các nút điều hướng
                        for _ in range(6):
                            dismiss_tiktok_popups(target_page, self.background_log_signal)
                            btn_check = target_page.locator('a[data-e2e="nav-profile"], button[aria-label="Profile"], a[href*="/@"], #header-more-menu-icon, div[data-e2e="profile-icon"]')
                            if btn_check.count() > 0:
                                break
                            target_page.wait_for_timeout(1000)

                        # Cách 1: Nút Profile ở thanh điều hướng trái (theo đúng HTML người dùng gửi)
                        profile_btn = target_page.locator('a[data-e2e="nav-profile"]')
                        if not profile_btn.count():
                            profile_btn = target_page.locator('button[aria-label="Profile"]')
                        if not profile_btn.count():
                            profile_btn = target_page.locator('a[href*="/@"]')

                        clicked_nav = False
                        if profile_btn.count() > 0:
                            profile_href = profile_btn.first.get_attribute("href")
                            self.background_log_signal.emit(f"👆 [TikTok] Tìm thấy nút Profile ({profile_href or 'nav-profile'}). Đang chuyển hướng...")
                            try:
                                if profile_href:
                                    full_url = profile_href if profile_href.startswith("http") else f"https://www.tiktok.com{profile_href}"
                                    target_page.goto(full_url, wait_until="domcontentloaded", timeout=30000)
                                    clicked_nav = True
                                else:
                                    profile_btn.first.click(timeout=5000)
                                    clicked_nav = True
                            except Exception:
                                try:
                                    profile_btn.first.click(timeout=5000)
                                    clicked_nav = True
                                except Exception:
                                    pass

                        # Cách 2: Nếu chưa vào được, bấm vào Avatar góc trên bên phải (header-more-menu-icon)
                        if not clicked_nav and "/@" not in target_page.url:
                            header_icon = target_page.locator('#header-more-menu-icon, div[data-e2e="profile-icon"], div[class*="DivAvatarContainer"]')
                            if header_icon.count() > 0:
                                self.background_log_signal.emit("👆 [TikTok] Nhấp vào icon Avatar góc trên bên phải để mở menu...")
                                try:
                                    header_icon.first.click(timeout=4000)
                                    target_page.wait_for_timeout(1000)
                                    view_prof = target_page.locator('a[href*="/@"], li:has-text("View profile"), div:has-text("View profile")')
                                    if view_prof.count() > 0:
                                        view_prof.first.click(timeout=4000)
                                except Exception as err:
                                    self.background_log_signal.emit(f"⚠️ [TikTok] Menu avatar: {err}")

                    # Chờ trang Profile tải xong
                    target_page.wait_for_timeout(3500)
                    self.background_log_signal.emit(f"📍 [Bước 2: Trang cá nhân] Đã vào: {target_page.url}")
                    self.background_log_signal.emit("⏳ [TikTok] Đang đợi trang cá nhân và nút 'Edit profile' sẵn sàng...")
                    
                    edit_btn_sel = '[data-e2e="edit-profile-entrance"], button:has-text("Edit profile"), button:has-text("Sửa hồ sơ"), [data-e2e="edit-profile-endpoint"], button:has-text("Edit")'
                    for wait_idx in range(1, 16):
                        dismiss_tiktok_popups(target_page, self.background_log_signal)
                        btn_cand = target_page.locator(edit_btn_sel)
                        if btn_cand.count() > 0:
                            try:
                                if btn_cand.first.is_visible():
                                    self.background_log_signal.emit(f"✅ [TikTok] Nút 'Edit profile' đã sẵn sàng (sau {wait_idx}s)!")
                                    break
                            except Exception:
                                pass
                        target_page.wait_for_timeout(1000)

                    # Biến cờ đánh dấu thành công
                    final_success = False

                    # Hàm hỗ trợ mở popup Edit profile với cơ chế chờ đợi và retry kiên nhẫn
                    def open_edit_dialog(desc="chỉnh sửa"):
                        dismiss_tiktok_popups(target_page, self.background_log_signal)
                        self.background_log_signal.emit(f"🔍 [TikTok] Đang tìm nút 'Edit profile' để {desc}...")
                        
                        popup = target_page.locator('div[data-e2e="edit-profile-popup"], div[aria-label="Edit profile"]')
                        if popup.count() > 0:
                            try:
                                if popup.first.is_visible():
                                    self.background_log_signal.emit("ℹ️ [TikTok] Popup 'Edit profile' đã mở sẵn.")
                                    return True
                            except Exception:
                                pass

                        for attempt in range(1, 13):
                            dismiss_tiktok_popups(target_page, self.background_log_signal)
                            edit_btn = target_page.locator(edit_btn_sel)
                            if edit_btn.count() > 0:
                                try:
                                    if edit_btn.first.is_visible():
                                        self.background_log_signal.emit(f"👆 [TikTok] Đã tìm thấy nút 'Edit profile'. Đang mở popup để {desc}...")
                                        edit_btn.first.click(timeout=5000)
                                        # Chờ popup thực sự xuất hiện
                                        for _ in range(6):
                                            if popup.count() > 0 and popup.first.is_visible():
                                                target_page.wait_for_timeout(1000)
                                                return True
                                            target_page.wait_for_timeout(500)
                                        return True
                                except Exception:
                                    pass

                            if attempt % 3 == 0:
                                target_page.mouse.wheel(0, 80)

                            icon_edit = target_page.locator('[data-e2e="edit-profile-icon"]')
                            if icon_edit.count() > 0:
                                try:
                                    if icon_edit.first.is_visible():
                                        self.background_log_signal.emit(f"👆 [TikTok] Nhấp vào icon sửa hồ sơ để {desc}...")
                                        icon_edit.first.click(timeout=5000)
                                        target_page.wait_for_timeout(1500)
                                        return True
                                except Exception:
                                    pass

                            target_page.wait_for_timeout(1000)

                        self.background_log_signal.emit(f"⚠️ [TikTok] Không thấy nút 'Edit profile' để {desc}.")
                        return False

                    # Hàm hỗ trợ tự động phát hiện và bấm nút 'Confirm' trên modal xác nhận (đặc biệt là 7 ngày đổi Nickname)
                    def handle_confirm_modal(timeout_rounds=8):
                        """
                        Phát hiện và tự động bấm nút 'Confirm' trên modal xác nhận (đặc biệt là đổi Nickname 7 ngày):
                        <div data-e2e="set-username-popup"> -> <button data-e2e="set-username-popup-confirm">Confirm</button>
                        """
                        for _ in range(timeout_rounds):
                            try:
                                clicked_res = target_page.evaluate('''() => {
                                    // 0. Ưu tiên số 1: Trúng đích tuyệt đối theo thuộc tính chuẩn data-e2e của TikTok
                                    const directBtn = document.querySelector('button[data-e2e="set-username-popup-confirm"], [data-e2e="set-username-popup"] button[data-e2e="set-username-popup-confirm"], [data-e2e="set-username-popup"] button:not([data-e2e="set-username-popup-cancel"])');
                                    if (directBtn) {
                                        ['pointerdown', 'mousedown', 'pointerup', 'mouseup', 'click'].forEach(evt => {
                                            try { directBtn.dispatchEvent(new MouseEvent(evt, { bubbles: true, cancelable: true, view: window })); } catch(e) {}
                                        });
                                        try { directBtn.click(); } catch(e) {}
                                        return { ok: true, source: 'data-e2e-exact', text: directBtn.innerText || 'Confirm' };
                                    }

                                    // 1. Quét tìm container hoặc modal chứa text '7 days' hoặc '7 ngày' hoặc 'Set nickname' hoặc 'Change nickname'
                                    const containers = Array.from(document.querySelectorAll('[data-e2e="set-username-popup"], div, section, aside, form, dialog, [role="dialog"], [role="alertdialog"]'));
                                    for (const c of containers) {
                                        const text = (c.innerText || c.textContent || '').toLowerCase();
                                        if ((text.includes('7 days') || text.includes('7 ngày') || text.includes('set nickname') || text.includes('change nickname')) && (text.includes('cancel') || text.includes('hủy') || text.includes('confirm') || text.includes('xác nhận'))) {
                                            const btns = Array.from(c.querySelectorAll('button, [role="button"]'));
                                            for (const b of btns) {
                                                const bTxt = (b.innerText || b.textContent || '').trim().toLowerCase();
                                                if (bTxt === 'cancel' || bTxt === 'hủy' || bTxt === 'huỷ' || bTxt === 'close') continue;
                                                if (bTxt === 'confirm' || bTxt === 'xác nhận' || bTxt === 'change' || bTxt.includes('confirm') || bTxt.includes('xác nhận') || bTxt.includes('change') || bTxt.includes('set') || bTxt.includes('đổi')) {
                                                    ['pointerdown', 'mousedown', 'pointerup', 'mouseup', 'click'].forEach(evt => {
                                                        try { b.dispatchEvent(new MouseEvent(evt, { bubbles: true, cancelable: true, view: window })); } catch(e) {}
                                                    });
                                                    try { b.click(); } catch(e) {}
                                                    return { ok: true, source: 'modal_container', text: bTxt };
                                                }
                                            }
                                        }
                                    }

                                    // 2. Quét trực tiếp TẤT CẢ các thẻ button trên toàn bộ DOM (không giới hạn container)
                                    const allButtons = Array.from(document.querySelectorAll('button, div[role="button"]'));
                                    for (const b of allButtons) {
                                        const bTxt = (b.innerText || b.textContent || '').trim().toLowerCase();
                                        if (bTxt === 'confirm' || bTxt === 'xác nhận') {
                                            ['pointerdown', 'mousedown', 'pointerup', 'mouseup', 'click'].forEach(evt => {
                                                try { b.dispatchEvent(new MouseEvent(evt, { bubbles: true, cancelable: true, view: window })); } catch(e) {}
                                            });
                                            try { b.click(); } catch(e) {}
                                            return { ok: true, source: 'exact_confirm_button', text: bTxt };
                                        }
                                    }

                                    // 3. Quét button có chữ confirm hoặc xác nhận (includes)
                                    for (const b of allButtons) {
                                        const bTxt = (b.innerText || b.textContent || '').trim().toLowerCase();
                                        if (bTxt.includes('cancel') || bTxt.includes('hủy') || bTxt.includes('huỷ')) continue;
                                        if (bTxt.includes('confirm') || bTxt.includes('xác nhận')) {
                                            ['pointerdown', 'mousedown', 'pointerup', 'mouseup', 'click'].forEach(evt => {
                                                try { b.dispatchEvent(new MouseEvent(evt, { bubbles: true, cancelable: true, view: window })); } catch(e) {}
                                            });
                                            try { b.click(); } catch(e) {}
                                            return { ok: true, source: 'includes_confirm_button', text: bTxt };
                                        }
                                    }

                                    return null;
                                }''')
                                if clicked_res and isinstance(clicked_res, dict) and clicked_res.get('ok'):
                                    self.background_log_signal.emit(f"👆 [TikTok] Đã bấm xác nhận nút '{clicked_res.get('text', 'Confirm')}' (Thông báo 7 ngày) qua HTML DOM thành công!")
                                    target_page.wait_for_timeout(1500)
                                    return True
                            except Exception:
                                pass

                            try:
                                confirm_loc = target_page.locator('button[data-e2e="set-username-popup-confirm"], button:has-text("Confirm"), button:has-text("Xác nhận")')
                                if confirm_loc.count() > 0 and confirm_loc.first.is_visible():
                                    confirm_loc.first.click(force=True, timeout=1500)
                                    self.background_log_signal.emit("👆 [TikTok] Đã click nút Confirm (Thông báo 7 ngày) qua Playwright locator thành công!")
                                    target_page.wait_for_timeout(1500)
                                    return True
                            except Exception:
                                pass

                            target_page.wait_for_timeout(800)
                        return False

                    # Hàm hỗ trợ bấm nút Save và xử lý confirm modal bằng HTML DOM
                    def click_save_dialog(save_action_name="Lưu"):
                        self.background_log_signal.emit(f"💾 [TikTok] Đang chờ nút Save sẵn sàng ({save_action_name})...")
                        dismiss_tiktok_popups(target_page, self.background_log_signal)
                        save_clicked = False
                        for _ in range(10):
                            try:
                                res_save = target_page.evaluate('''() => {
                                    const popup = document.querySelector('div[data-e2e="edit-profile-popup"], div[aria-label="Edit profile"]') || document;
                                    const saveBtn = popup.querySelector('button[data-e2e="edit-profile-save"]') || Array.from(popup.querySelectorAll('button')).find(b => {
                                        const t = (b.innerText || '').trim().toLowerCase();
                                        return t === 'save' || t === 'lưu';
                                    });
                                    if (saveBtn) {
                                        if (saveBtn.disabled) return { disabled: true };
                                        ['pointerdown', 'mousedown', 'pointerup', 'mouseup', 'click'].forEach(evt => {
                                            try { saveBtn.dispatchEvent(new MouseEvent(evt, { bubbles: true, cancelable: true, view: window })); } catch(e) {}
                                        });
                                        try { saveBtn.click(); } catch(e) {}
                                        return { ok: true };
                                    }
                                    return { not_found: true };
                                }''')
                                if isinstance(res_save, dict) and res_save.get('ok'):
                                    save_clicked = True
                                    self.background_log_signal.emit(f"✅ [TikTok] Đã bấm nút Save ({save_action_name}) qua HTML DOM thành công!")
                                    break
                            except Exception:
                                pass
                            target_page.wait_for_timeout(1000)

                        if not save_clicked:
                            self.background_log_signal.emit(f"⚠️ [TikTok] Fallback click nút Save ({save_action_name})...")
                            save_btn = target_page.locator('div[data-e2e="edit-profile-popup"] button[data-e2e="edit-profile-save"], button[data-e2e="edit-profile-save"]')
                            if save_btn.count() > 0:
                                try:
                                    save_btn.first.click(force=True, timeout=3000)
                                    save_clicked = True
                                except Exception:
                                    pass

                        target_page.wait_for_timeout(1500)

                        if save_clicked:
                            # Chờ và bấm modal xác nhận nếu có (Confirm 7 ngày) HOÀN TOÀN BẰNG HTML DOM
                            handle_confirm_modal(timeout_rounds=7)

                            self.background_log_signal.emit(f"⏳ [TikTok] Đang đợi TikTok lưu dữ liệu ({save_action_name}) lên máy chủ...")
                            target_page.wait_for_timeout(3500)
                            try:
                                target_page.locator('div[data-e2e="edit-profile-popup"]').wait_for(state="detached", timeout=6000)
                            except Exception:
                                pass
                            target_page.wait_for_timeout(2000)
                            return True
                        else:
                            self.background_log_signal.emit(f"⚠️ [TikTok] Không tìm thấy nút Save để {save_action_name}.")
                            return False

                    # Biến cờ đánh dấu từng công đoạn
                    avatar_success = True if not (chosen_avatar and os.path.isfile(chosen_avatar)) else False
                    nick_success = True if not chosen_nick else False
                    username_success = True if not chosen_username else False

                    # =========================================================================
                    # PHẦN 1: THAY ĐỔI, LƯU RIÊNG & KIỂM TRA AVATAR
                    # =========================================================================
                    if chosen_avatar and os.path.isfile(chosen_avatar):
                        abs_avatar = os.path.abspath(chosen_avatar)

                        def perform_avatar_upload(attempt_num=1):
                            self.background_log_signal.emit(f"🖼️ [Phần 1: Thay Avatar] Bắt đầu tải ảnh đại diện: '{os.path.basename(abs_avatar)}' (Lần thử {attempt_num}/2)...")
                            
                            if not open_edit_dialog("thay đổi Avatar"):
                                self.background_log_signal.emit("⚠️ [TikTok] Không thể mở hộp thoại 'Edit profile' để đổi Avatar.")
                                return False

                            file_input = target_page.locator('div[data-e2e="edit-profile-popup"] input[type="file"], input[type="file"]')
                            for _ in range(8):
                                if file_input.count() > 0:
                                    break
                                target_page.wait_for_timeout(500)

                            if file_input.count() == 0:
                                self.background_log_signal.emit("⚠️ [TikTok] Không tìm thấy ô input[type='file'] để nạp avatar.")
                                return False

                            try:
                                file_input.first.set_input_files(abs_avatar, timeout=7000)
                                self.background_log_signal.emit("✅ [TikTok] Đã chọn file ảnh thành công! Đang chờ popup cắt ảnh...")
                                target_page.wait_for_timeout(2500)

                                # Tìm và bấm nút Apply của modal cắt ảnh HOÀN TOÀN BẰNG CẤU TRÚC HTML DOM THUẦN TÚY (chống bấm nhầm vào popup shop)
                                self.background_log_signal.emit("👆 [TikTok] Tìm và bấm nút Apply (Cắt ảnh) qua cấu trúc HTML DOM...")
                                clicked_apply = False
                                for apply_try in range(1, 10):
                                    dismiss_tiktok_popups(target_page, self.background_log_signal)
                                    try:
                                        res_apply = target_page.evaluate('''() => {
                                            // 1. Dò tìm chính xác container của modal cắt ảnh (chứa component zoom/transform)
                                            const cropperComp = document.querySelector('.react-transform-component, [class*="cropper"], [class*="Cropper"], [class*="zoom-slider"]');
                                            let cropperDialog = null;
                                            if (cropperComp) {
                                                cropperDialog = cropperComp.closest('div[role="dialog"], [class*="modal"], [class*="Modal"], div[class*="dialog"]') || cropperComp.parentElement;
                                            }
                                            if (!cropperDialog) {
                                                const dialogs = Array.from(document.querySelectorAll('div[role="dialog"]'));
                                                cropperDialog = dialogs.find(d => {
                                                    const txt = (d.innerText || '').toLowerCase();
                                                    return (txt.includes('apply') || txt.includes('áp dụng')) && (txt.includes('cancel') || txt.includes('hủy') || txt.includes('zoom'));
                                                });
                                            }

                                            const container = cropperDialog || document;
                                            const btns = Array.from(container.querySelectorAll('button'));
                                            for (const b of btns) {
                                                const t = (b.innerText || b.textContent || '').trim().toLowerCase();
                                                if (t === 'apply' || t === 'áp dụng') {
                                                    ['pointerdown', 'mousedown', 'pointerup', 'mouseup', 'click'].forEach(evtType => {
                                                        try { b.dispatchEvent(new MouseEvent(evtType, { bubbles: true, cancelable: true, view: window })); } catch(e) {}
                                                    });
                                                    try { b.click(); } catch(e) {}
                                                    return { ok: true, text: t };
                                                }
                                            }
                                            return { ok: false };
                                        }''')

                                        if isinstance(res_apply, dict) and res_apply.get('ok'):
                                            clicked_apply = True
                                            self.background_log_signal.emit("✅ [TikTok] Đã bấm nút Apply cắt ảnh trực tiếp qua HTML DOM thành công!")
                                            break
                                    except Exception:
                                        pass
                                    target_page.wait_for_timeout(1000)

                                if not clicked_apply:
                                    self.background_log_signal.emit("⚠️ [TikTok] Không tìm thấy nút Apply trong HTML của modal cắt ảnh.")

                                # Chờ popup cắt ảnh đóng lại hoàn toàn để không che khuất form
                                try:
                                    target_page.locator('.react-transform-component').wait_for(state="detached", timeout=6000)
                                except Exception:
                                    pass
                                target_page.wait_for_timeout(2000)

                                # BẤM LƯU RIÊNG AVATAR!
                                self.background_log_signal.emit("💾 [TikTok] Đang lưu riêng Avatar...")
                                if not click_save_dialog("Avatar"):
                                    self.background_log_signal.emit("⚠️ [TikTok] Không thể bấm lưu Avatar.")
                                    return False

                                self.background_log_signal.emit("✅ [TikTok] Đã hoàn tất gửi lệnh lưu Avatar!")
                                
                                # KIỂM TRA RIÊNG AVATAR
                                self.background_log_signal.emit("🔍 [TikTok] [Kiểm tra Avatar] Đang kiểm tra xem ảnh đại diện đã cập nhật chưa...")
                                target_page.wait_for_timeout(3000)
                                
                                for check_av in range(1, 4):
                                    is_not_default = False
                                    try:
                                        is_not_default = target_page.evaluate('''() => {
                                            const imgs = Array.from(document.querySelectorAll('span[class*="Avatar"] img, div[class*="Avatar"] img, [data-e2e="user-avatar"] img, header img, img[class*="ImgAvatar"]'));
                                            for (const img of imgs) {
                                                const src = (img.currentSrc || img.src || '').toLowerCase();
                                                if (!src || src.startsWith('data:image/svg')) continue;
                                                
                                                const defaultKeywords = ['musically-maliva-obj', '1594805258216454', 'default-avatar', 'avatar-default', 'musically-default', 'default_avatar', 'headshot', 'placeholder', 'empty'];
                                                if (defaultKeywords.some(kw => src.includes(kw))) continue;

                                                // Nếu ảnh có src từ CDN của TikTok
                                                if (src.includes('tiktokcdn') || src.includes('avt') || src.includes('tos-') || src.includes('image') || src.includes('tiktok')) {
                                                    return true;
                                                }
                                            }
                                            return false;
                                        }''')
                                    except Exception:
                                        pass

                                    if is_not_default:
                                        self.background_log_signal.emit("✅ [TikTok] [Kiểm tra Avatar] Đã xác nhận: Ảnh đại diện đã được cập nhật thành công (đã khác avatar mặc định)!")
                                        return True

                                    if check_av < 3:
                                        self.background_log_signal.emit(f"🔄 [TikTok] (Lần {check_av}/3) Đang F5 (Reload) lại trang để kiểm tra Avatar...")
                                        try:
                                            target_page.reload(wait_until="domcontentloaded", timeout=25000)
                                            target_page.wait_for_timeout(3500)
                                        except Exception as reload_err:
                                            self.background_log_signal.emit(f"⚠️ [TikTok] Lỗi khi F5 reload: {reload_err}")

                                return False
                            except Exception as err:
                                self.background_log_signal.emit(f"⚠️ [TikTok] Lỗi khi upload/cắt avatar: {err}")
                                return False

                        # Thử tải avatar lần 1
                        avatar_success = perform_avatar_upload(attempt_num=1)
                        # Nếu lần 1 chưa nhận diện được, tự động retry lần 2 ngay lập tức
                        if not avatar_success:
                            self.background_log_signal.emit("🔄 [TikTok] Avatar chưa nhận diện thành công -> Tự động thử lại lần 2 ngay lập tức...")
                            target_page.wait_for_timeout(2000)
                            avatar_success = perform_avatar_upload(attempt_num=2)
                    
                    target_page.wait_for_timeout(2000)

                    # =========================================================================
                    # PHẦN 2: THAY ĐỔI, LƯU RIÊNG & KIỂM TRA TÊN NICK
                    # =========================================================================
                    if chosen_nick:
                        self.background_log_signal.emit(f"📝 [Phần 2: Thay Tên Nick] Bắt đầu điền tên mới: '{chosen_nick}'...")
                        
                        open_edit_dialog("thay đổi Tên Nick")
                        
                        # Tự động phát hiện và định vị chính xác ô Name bằng CẤU TRÚC HTML THUẦN TÚY
                        found_name_input = False
                        try:
                            found_name_input = target_page.evaluate('''() => {
                                const dialog = document.querySelector('div[data-e2e="edit-profile-popup"], div[aria-label="Edit profile"]') || document.body;
                                
                                // 1. Dò theo thuộc tính chuẩn placeholder="Name" hoặc data-e2e của TikTok
                                let inp = dialog.querySelector('input[placeholder="Name"], [data-e2e="edit-profile-name-input"] input, input[data-e2e="edit-profile-name-input"]');
                                
                                // 2. Dò theo cấu trúc cây DOM trong dialog (loại trừ file, hidden, search)
                                if (!inp) {
                                    const textInputs = Array.from(dialog.querySelectorAll('input:not([type="file"]):not([type="hidden"]):not([type="search"])'));
                                    if (textInputs.length === 1) {
                                        inp = textInputs[0];
                                    } else if (textInputs.length > 1) {
                                        // Loại trừ ô Username (hàng chứa ký tự @ hoặc link tiktok.com)
                                        inp = textInputs.find(i => {
                                            const row = i.closest('div[class*="DivItem"], div[class*="ItemContainer"]') || i.parentElement;
                                            const txt = row ? row.innerText : '';
                                            return !txt.includes('@') && !txt.includes('tiktok.com');
                                        });
                                        // Hoặc tìm ô có placeholder Name hoặc /30
                                        if (!inp) {
                                            inp = textInputs.find(i => {
                                                const ph = (i.getAttribute('placeholder') || '').toLowerCase();
                                                return ph === 'name' || ph === 'tên';
                                            });
                                        }
                                        // Fallback vị trí DOM: Trong popup TikTok, ô Name luôn là ô input text cuối cùng
                                        if (!inp) {
                                            inp = textInputs[textInputs.length - 1];
                                        }
                                    }
                                }

                                if (inp) {
                                    inp.setAttribute('data-target-nick-input', 'true');
                                    return true;
                                }
                                return false;
                            }''')
                        except Exception as eval_err:
                            self.background_log_signal.emit(f"⚠️ [TikTok] Lỗi quét HTML ô Name: {eval_err}")

                        # Locator Playwright liên kết trực tiếp vào thẻ HTML đã được nhận diện
                        nick_elem = None
                        if found_name_input:
                            target_locator = target_page.locator('input[data-target-nick-input="true"]')
                            if target_locator.count() > 0:
                                nick_elem = target_locator.first

                        if not nick_elem:
                            fallback_locator = target_page.locator('div[data-e2e="edit-profile-popup"] input[placeholder="Name"], div[data-e2e="edit-profile-popup"] input:not([type="file"])')
                            if fallback_locator.count() > 0:
                                nick_elem = fallback_locator.last

                        if nick_elem:
                            try:
                                nick_elem.click(force=True, timeout=3000)
                                target_page.wait_for_timeout(300)

                                # Xóa và gõ tên mới vào đúng ô Name
                                nick_elem.fill("")
                                target_page.wait_for_timeout(200)
                                nick_elem.fill(chosen_nick)
                                target_page.wait_for_timeout(300)

                                # Đồng bộ giá trị vào React native state và dọn dẹp attribute tạm
                                target_page.evaluate('''(val) => {
                                    const inp = document.querySelector('input[data-target-nick-input="true"]') || document.querySelector('div[data-e2e="edit-profile-popup"] input[placeholder="Name"]');
                                    if (inp) {
                                        inp.focus();
                                        const setter = Object.getOwnPropertyDescriptor(window.HTMLInputElement.prototype, "value").set;
                                        if (setter) {
                                            setter.call(inp, val);
                                        } else {
                                            inp.value = val;
                                        }
                                        inp.dispatchEvent(new Event('input', { bubbles: true }));
                                        inp.dispatchEvent(new Event('change', { bubbles: true }));
                                        inp.removeAttribute('data-target-nick-input');
                                    }
                                }''', chosen_nick)
                                target_page.wait_for_timeout(500)

                                self.background_log_signal.emit(f"✅ [TikTok] Đã điền tên nick thành công theo HTML: '{chosen_nick}'.")
                                
                                # BẤM LƯU RIÊNG TÊN NICK!
                                self.background_log_signal.emit("💾 [TikTok] Đang lưu riêng Tên Nick...")
                                if click_save_dialog("Tên Nick"):
                                    self.background_log_signal.emit("✅ [TikTok] Đã hoàn tất gửi lệnh lưu Tên Nick!")

                                    # KIỂM TRA RIÊNG TÊN NICK (CHECK NAME)
                                    self.background_log_signal.emit(f"🔍 [TikTok] [Kiểm tra Tên Nick] Đang kiểm tra xem tên '{chosen_nick}' đã cập nhật chưa...")
                                    for check_attempt in range(1, 4):
                                        target_page.wait_for_timeout(1500)

                                        # KIỂM TRA TRƯỚC KHI F5 RELOAD: Nếu modal Confirm (7 ngày) vẫn còn hiển thị thì bấm ngay lập tức!
                                        if handle_confirm_modal(timeout_rounds=2):
                                            self.background_log_signal.emit("👆 [TikTok] Đã phát hiện và bấm bổ sung nút Confirm (7 ngày)! Đang đợi máy chủ lưu...")
                                            target_page.wait_for_timeout(3500)
                                        
                                        current_title = ""
                                        try:
                                            current_title = target_page.title()
                                        except Exception:
                                            pass

                                        current_content = ""
                                        try:
                                            current_content = target_page.content()
                                        except Exception:
                                            pass

                                        nick_matched = (chosen_nick.lower() in current_title.lower()) or (chosen_nick.lower() in current_content.lower())

                                        if nick_matched:
                                            nick_success = True
                                            self.background_log_signal.emit(f"✅ [TikTok] [Kiểm tra Tên Nick] Đã xác nhận: Tên '{chosen_nick}' đã cập nhật thành công!")
                                            break
                                        else:
                                            self.background_log_signal.emit(f"🔄 [TikTok] (Lần {check_attempt}/3) Kiểm tra HTML chưa thấy tên '{chosen_nick}', đang F5 (Reload) lại trang...")
                                            try:
                                                target_page.reload(wait_until="domcontentloaded", timeout=25000)
                                                target_page.wait_for_timeout(3500)
                                            except Exception as reload_err:
                                                self.background_log_signal.emit(f"⚠️ [TikTok] Lỗi khi F5 reload: {reload_err}")
                                else:
                                    self.background_log_signal.emit("⚠️ [TikTok] Không thể bấm lưu Tên Nick.")

                            except Exception as err:
                                self.background_log_signal.emit(f"⚠️ [TikTok] Lỗi khi điền và lưu tên: {err}")
                        else:
                            self.background_log_signal.emit("⚠️ [TikTok] Không tìm thấy ô nhập tên nick qua cấu trúc HTML.")

                    # =========================================================================
                    # PHẦN 3: THAY ĐỔI, ĐỢI TÍCH XANH & LƯU USERNAME (ID)
                    # =========================================================================
                    if chosen_username:
                        target_page.wait_for_timeout(1500)
                        for uname_try in range(1, 4):
                            candidate_uname = chosen_username if uname_try == 1 else generate_username_from_nickname(chosen_nick)
                            self.background_log_signal.emit(f"🆔 [Phần 3: Đổi Username] Thử điền Username (Lần {uname_try}/3): '{candidate_uname}'...")

                            if not open_edit_dialog("thay đổi Username"):
                                break

                            found_uname_input = False
                            try:
                                found_uname_input = target_page.evaluate('''() => {
                                    const dialog = document.querySelector('div[data-e2e="edit-profile-popup"], div[aria-label="Edit profile"]') || document.body;
                                    let inp = dialog.querySelector('input[placeholder="Username"], [data-e2e="edit-profile-username-input"] input, input[data-e2e="edit-profile-username-input"]');
                                    if (!inp) {
                                        const textInputs = Array.from(dialog.querySelectorAll('input:not([type="file"]):not([type="hidden"]):not([type="search"])'));
                                        inp = textInputs.find(i => {
                                            const row = i.closest('div[class*="DivItem"], div[class*="ItemContainer"]') || i.parentElement;
                                            const txt = (row ? row.innerText : '').toLowerCase();
                                            return txt.includes('@') || txt.includes('tiktok.com') || txt.includes('username');
                                        });
                                        if (!inp && textInputs.length >= 2) inp = textInputs[0];
                                    }
                                    if (inp) {
                                        inp.setAttribute('data-target-username-input', 'true');
                                        return true;
                                    }
                                    return false;
                                }''')
                            except Exception as u_err:
                                self.background_log_signal.emit(f"⚠️ [TikTok] Lỗi quét HTML ô Username: {u_err}")

                            if not found_uname_input:
                                self.background_log_signal.emit("⚠️ [TikTok] Không tìm thấy ô nhập Username trong popup Edit profile.")
                                break

                            uname_loc = target_page.locator('input[data-target-username-input="true"]').first
                            try:
                                uname_loc.click(force=True, timeout=3000)
                                target_page.wait_for_timeout(250)
                                uname_loc.fill("")
                                target_page.wait_for_timeout(150)
                                uname_loc.fill(candidate_uname)
                                target_page.evaluate('''(val) => {
                                    const inp = document.querySelector('input[data-target-username-input="true"]');
                                    if (inp) {
                                        inp.focus();
                                        const setter = Object.getOwnPropertyDescriptor(window.HTMLInputElement.prototype, "value").set;
                                        if (setter) setter.call(inp, val); else inp.value = val;
                                        inp.dispatchEvent(new Event('input', { bubbles: true }));
                                        inp.dispatchEvent(new Event('change', { bubbles: true }));
                                    }
                                }''', candidate_uname)
                            except Exception as fill_u_err:
                                self.background_log_signal.emit(f"⚠️ [TikTok] Lỗi điền Username: {fill_u_err}")
                                continue

                            # Đợi TikTok kiểm tra username hợp lệ & hiện dấu tích xanh (hoặc nút Save mở khóa)
                            self.background_log_signal.emit(f"⏳ [TikTok] Đang đợi kiểm tra Username '{candidate_uname}' load ra dấu tích...")
                            uname_valid = False
                            uname_taken = False
                            for chk in range(10):
                                target_page.wait_for_timeout(800)
                                try:
                                    chk_res = target_page.evaluate('''() => {
                                        const dialog = document.querySelector('div[data-e2e="edit-profile-popup"], div[aria-label="Edit profile"]') || document.body;
                                        const inp = dialog.querySelector('input[data-target-username-input="true"]');
                                        const row = inp ? (inp.closest('div[class*="DivItem"], div[class*="ItemContainer"]') || inp.parentElement.parentElement) : dialog;
                                        const rowTxt = (row ? row.innerText : '').toLowerCase();
                                        const hasErr = !!(row && row.querySelector('[class*="Error" i], [data-e2e*="error" i]')) ||
                                                       rowTxt.includes("isn't available") || rowTxt.includes("not available") ||
                                                       rowTxt.includes("already") || rowTxt.includes("không khả dụng") || rowTxt.includes("đã được sử dụng");
                                        const hasCheckSvg = !!(row && row.querySelector('svg[class*="Check" i], svg[data-e2e*="check" i], path[fill*="#0BE09B" i], path[fill*="#20D5EC" i], svg[color*="green" i], [class*="Success" i]'));
                                        const saveBtn = dialog.querySelector('button[data-e2e="edit-profile-save"]') || Array.from(dialog.querySelectorAll('button')).find(b => {
                                            const t = (b.innerText || '').trim().toLowerCase();
                                            return t === 'save' || t === 'lưu';
                                        });
                                        const saveEnabled = !!(saveBtn && !saveBtn.disabled);
                                        return { hasErr, hasCheckSvg, saveEnabled };
                                    }''')
                                    if isinstance(chk_res, dict):
                                        if chk_res.get("hasErr"):
                                            uname_taken = True
                                            break
                                        if chk_res.get("hasCheckSvg") or (chk >= 2 and chk_res.get("saveEnabled")):
                                            uname_valid = True
                                            self.background_log_signal.emit(f"✅ [TikTok] Username '{candidate_uname}' đã hiện tích hợp lệ!")
                                            break
                                except Exception:
                                    pass

                            try:
                                target_page.evaluate("() => { const i = document.querySelector('input[data-target-username-input=\"true\"]'); if (i) i.removeAttribute('data-target-username-input'); }")
                            except Exception:
                                pass

                            if uname_taken or not uname_valid:
                                self.background_log_signal.emit(f"⚠️ [TikTok] Username '{candidate_uname}' chưa hợp lệ/bị trùng -> Thử random số khác...")
                                continue

                            if click_save_dialog("Username"):
                                self.background_log_signal.emit(f"🔍 [TikTok] Đang xác nhận Username mới '{candidate_uname}'...")
                                for u_chk in range(1, 4):
                                    target_page.wait_for_timeout(1500)
                                    if handle_confirm_modal(timeout_rounds=2):
                                        target_page.wait_for_timeout(3000)
                                    cur_url_low = (target_page.url or "").lower()
                                    cur_html_low = ""
                                    try:
                                        cur_html_low = target_page.content().lower()
                                    except Exception:
                                        pass
                                    if candidate_uname.lower() in cur_url_low or candidate_uname.lower() in cur_html_low:
                                        username_success = True
                                        chosen_username = candidate_uname
                                        self.background_log_signal.emit(f"✅ [TikTok] Đã đổi Username thành công: @{chosen_username}!")
                                        if account_email:
                                            self.username_updated_signal.emit(chosen_username, account_email)
                                        break
                                    try:
                                        target_page.reload(wait_until="domcontentloaded", timeout=25000)
                                        target_page.wait_for_timeout(3000)
                                    except Exception:
                                        pass
                                if username_success:
                                    break

                    # =========================================================================
                    # TỔNG KẾT & QUYẾT ĐỊNH ĐÓNG TRÌNH DUYỆT
                    # =========================================================================
                    final_success = avatar_success and nick_success and username_success

                    # KẾT THÚC TIẾN TRÌNH: CHỈ ĐÓNG CHROME KHI THỰC SỰ THÀNH CÔNG, LỖI THÌ GIỮ NGUYÊN
                    if final_success:
                        self.background_log_signal.emit("🎉 [TikTok] QUY TRÌNH ĐỔI TÊN & AVATAR ĐÃ HOÀN TẤT THÀNH CÔNG!")
                        self.background_log_signal.emit("🛑 [TikTok] Đang đóng trình duyệt Chrome...")
                        try:
                            browser.close()
                            self.background_log_signal.emit("🛑 [TikTok] Đã đóng Chrome thành công!")
                        except Exception as close_err:
                            self.background_log_signal.emit(f"⚠️ [TikTok] Lỗi khi đóng Chrome: {close_err}")

                        if profile_id and api_url:
                            try:
                                base_api = api_url.rstrip('/')
                                requests.get(f"{base_api}/profiles/close/{profile_id}", timeout=5)
                                requests.get(f"{base_api}/api/v3/profiles/close/{profile_id}", timeout=5)
                            except Exception:
                                pass

                        # TỰ ĐỘNG TẮT / NGẮT KẾT NỐI EXPRESSVPN + XÓA CARD ẢO SAU KHI DÙNG XONG VÀ ĐÃ ĐÓNG CHROME
                        self.background_log_signal.emit("🌐 [VPN] Đang tự động ngắt kết nối ExpressVPN...")
                        try:
                            cmd_path = r'cd /d "C:\Program Files\ExpressVPN" && .\expressvpnctl'
                            subprocess.run(f'{cmd_path} disconnect', shell=True, capture_output=True, timeout=15)
                            self.background_log_signal.emit("✅ [VPN] Đã tự động ngắt kết nối ExpressVPN thành công!")
                            self._cleanup_stale_virtual_vpn_adapters()
                        except Exception as vpn_err:
                            self.background_log_signal.emit(f"⚠️ [VPN] Không thể ngắt kết nối ExpressVPN: {vpn_err}")

                        if self._auto_advance_after_profile_update:
                            self._auto_advance_after_profile_update = False
                            self.auto_advance_next_signal.emit()
                    else:
                        self._auto_advance_after_profile_update = False
                        error_reasons = []
                        if chosen_avatar and not avatar_success:
                            error_reasons.append("Chưa đổi được Avatar")
                        if chosen_nick and not nick_success:
                            error_reasons.append(f"Chưa cập nhật được tên '{chosen_nick}'")
                        if chosen_username and not username_success:
                            error_reasons.append(f"Chưa đổi được Username '{chosen_username}'")
                        reason_str = ", ".join(error_reasons) if error_reasons else "Thông tin chưa cập nhật"
                        self.background_log_signal.emit(f"❌ [TikTok] ĐỔI THÔNG TIN THẤT BẠI: {reason_str}.")
                        if self.gemini_watch_enabled:
                            self._capture_tiktok_html_for_gemini(target_page, "Đổi Avatar/Tên/Username thất bại", reason_str, run_ai=True)
                        self.background_log_signal.emit("⚠️ [TikTok] GIỮ NGUYÊN TRÌNH DUYỆT CHROME để bạn kiểm tra, KHÔNG đóng Chrome!")

            except Exception as ex:
                self._auto_advance_after_profile_update = False
                self.background_log_signal.emit(f"⚠️ [TikTok] Lỗi quy trình cập nhật hồ sơ: {str(ex)}")

        threading.Thread(target=update_thread, daemon=True).start()

    def _get_expressvpn_us_slugs(self, cmd_path):
        """Lấy danh sách toàn bộ server US từ ExpressVPN để xoay IP sạch khi dính Maximum attempts."""
        fallback_us = [
            "usa-denver", "usa-seattle", "usa-atlanta", "usa-boston", "usa-houston",
            "usa-phoenix", "usa-salt-lake-city", "usa-las-vegas", "usa-portland-oregon",
            "usa-minneapolis", "usa-philadelphia", "usa-charlotte", "usa-nashville",
            "usa-tampa-1", "usa-washington-dc", "usa-detroit", "usa-indianapolis",
            "usa-new-york", "usa-los-angeles-1", "usa-san-francisco", "usa-miami",
            "usa-chicago", "usa-dallas",
        ]
        try:
            reg_res = subprocess.run(f'{cmd_path} get regions', shell=True, capture_output=True, text=True, timeout=8)
            dynamic_us = [
                ln.strip() for ln in (reg_res.stdout or "").splitlines()
                if ln.strip().startswith("usa-")
            ]
            if dynamic_us:
                random.shuffle(dynamic_us)
                return dynamic_us
        except Exception:
            pass
        random.shuffle(fallback_us)
        return fallback_us

    def _cleanup_stale_virtual_vpn_adapters(self):
        """Xóa các card mạng ảo VPN cũ/ngắt kết nối (VPN Client Adapter, TAP-Windows, OpenVPN, Wintun cũ...) + Flush DNS trước khi bật VPN."""
        if sys.platform != "win32":
            return
        ps_script = r'''
$ErrorActionPreference = 'SilentlyContinue'
$patterns = @('vpn client adapter', 'tap-windows', 'tap0901', 'tap-proton', 'openvpn data channel', 'wintun', 'wireguard', 'expressvpn')
$exclude = @('vmware', 'virtualbox', 'intel(', 'realtek', 'wi-fi', 'wifi', 'bluetooth', 'wan miniport', 'kernel debug', 'teredo', '6to4', 'ip-https')
$netMap = @{}
Get-NetAdapter -IncludeHidden | ForEach-Object { $netMap[$_.PnPDeviceID] = $_.Status }
$removed = @()
$denied = 0
Get-PnpDevice -Class Net | ForEach-Object {
    $name = [string]$_.FriendlyName
    $low = $name.ToLower()
    $isMatch = $false
    foreach ($p in $patterns) { if ($low -like "*$p*") { $isMatch = $true; break } }
    if (-not $isMatch) { return }
    foreach ($ex in $exclude) { if ($low -like "*$ex*") { return } }
    $adStatus = $netMap[$_.InstanceId]
    $isStale = ($_.Status -ne 'OK') -or ($adStatus -eq 'Disconnected') -or ($adStatus -eq 'Not Present') -or (-not $adStatus)
    if ($low -like '*vpn client adapter*' -or $low -like '*tap-windows*' -or $low -like '*openvpn data channel*' -or $isStale) {
        $out = & pnputil /remove-device "$($_.InstanceId)" 2>&1 | Out-String
        if ($LASTEXITCODE -eq 0) {
            $removed += $name
        } elseif ($out -match 'Access is denied|administrator|5') {
            $denied++
        }
    }
}
& ipconfig /flushdns | Out-Null
Write-Output ("REMOVED=" + ($removed -join '; ') + "|DENIED=" + $denied)
'''
        try:
            cflags = getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)
            res = subprocess.run(
                ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", ps_script],
                capture_output=True, text=True, timeout=15, creationflags=cflags
            )
            out = (res.stdout or "").strip()
            removed_str = ""
            denied_cnt = 0
            for ln in out.splitlines():
                if ln.startswith("REMOVED="):
                    parts = ln.split("|DENIED=")
                    removed_str = parts[0].replace("REMOVED=", "").strip()
                    if len(parts) > 1 and parts[1].isdigit():
                        denied_cnt = int(parts[1])
            if removed_str:
                self.background_log_signal.emit(f"🧹 [Card Ảo] Đã xóa card mạng ảo VPN cũ & Flush DNS: {removed_str}")
            elif denied_cnt > 0:
                self.background_log_signal.emit(f"⚠️ [Card Ảo] Phát hiện {denied_cnt} card ảo cũ nhưng cần chạy Tool với quyền Administrator để xóa PnP (đã Flush DNS).")
            else:
                self.background_log_signal.emit("🧹 [Card Ảo] Không có card mạng ảo VPN thừa nào — đã Flush DNS sạch sẽ.")
        except Exception as e:
            self.background_log_signal.emit(f"⚠️ [Card Ảo] Ghi chú dọn card ảo: {str(e)[:90]}")

    def connect_vpn_us_background(self, profile_name, api_url, account_password=None, login_mode="qrcode", tiktok_email=None, oauth_recovery_str=None):
        """Đổi VPN sang US; nếu đăng nhập TikTok bị Maximum number -> tự tắt Chrome, đổi VPN US khác và chạy lại."""
        self.log_output.append("🌐 [VPN] Bắt đầu tiến trình đổi IP sang US qua ExpressVPN...")
        
        def run_vpn():
            try:
                cmd_path = r'cd /d "C:\Program Files\ExpressVPN" && .\expressvpnctl'
                us_slugs = self._get_expressvpn_us_slugs(cmd_path)
                max_vpn_rotations = 5
                vpn_rotations = 0
                conn_failures = 0

                for server_slug in us_slugs:
                    if self.wait_if_paused_or_stopped():
                        return
                    self.background_log_signal.emit(f"🌐 [VPN US] Đang kết nối ExpressVPN tới: {server_slug.upper()}...")
                    
                    subprocess.run(f'{cmd_path} disconnect', shell=True, capture_output=True, timeout=15)
                    # Đợi ExpressVPN ngắt hẳn (từ VN hoặc cụm khác) rồi mới connect sang Mỹ
                    for _ in range(12):
                        if self.wait_if_paused_or_stopped(0.8):
                            return
                        st_d = subprocess.run(f'{cmd_path} status', shell=True, capture_output=True, text=True, timeout=8)
                        low_d = (st_d.stdout or "").lower()
                        if "not connected" in low_d or "disconnected" in low_d:
                            break
                    if self.wait_if_paused_or_stopped(1.0):
                        return
                    subprocess.run(f'{cmd_path} connect "{server_slug}"', shell=True, capture_output=True, timeout=20)
                    
                    # Chờ tối đa 16s để ExpressVPN kết nối ổn định
                    is_connected = False
                    for _ in range(8):
                        if self.wait_if_paused_or_stopped(2):
                            return
                        res = subprocess.run(f'{cmd_path} status', shell=True, capture_output=True, text=True, timeout=10)
                        status_text = (res.stdout or "").strip()
                        low_st = status_text.lower()
                        if ("connected to " in low_st or "connectionstate: connected" in low_st) and "disconnected" not in low_st and "disconnecting" not in low_st:
                            is_connected = True
                            break
                    
                    if not is_connected:
                        conn_failures += 1
                        self.background_log_signal.emit(f"⚠️ [VPN] Server {server_slug} phản hồi chậm, đang thử cụm US khác...")
                        if conn_failures >= 4 and vpn_rotations == 0:
                            self.background_log_signal.emit("❌ [VPN] Không thể kết nối tới các cụm IP US; không mở GPM.")
                            return
                        continue

                    conn_failures = 0
                    # Đợi 2s cho card mạng/DNS ExpressVPN ổn định hẳn trước khi mở GPM Chrome
                    if self.wait_if_paused_or_stopped(2):
                        return
                    self.background_log_signal.emit(f"🌍 [Bước 2] VPN đã kết nối US ({server_slug.upper()}) thành công!")
                    gpm_res = self.open_gpm_profile_and_tiktok(
                        profile_name, api_url,
                        account_password=account_password,
                        login_mode=login_mode,
                        tiktok_email=tiktok_email,
                        oauth_recovery_str=oauth_recovery_str
                    )
                    if gpm_res == "retry_vpn":
                        subprocess.run(f'{cmd_path} disconnect', shell=True, capture_output=True, timeout=15)
                        self._cleanup_stale_virtual_vpn_adapters()
                        vpn_rotations += 1
                        if vpn_rotations >= max_vpn_rotations:
                            self.background_log_signal.emit(
                                f"🛑 [VPN US] Đã thử đổi {max_vpn_rotations} cụm IP US liên tiếp nhưng TikTok vẫn báo 'Maximum number' -> Tạm dừng nick này để an toàn!"
                            )
                            return
                        self.background_log_signal.emit(
                            f"🔄 [Xoay IP US {vpn_rotations}/{max_vpn_rotations}] Đã tắt Chrome GPM -> Đang đổi sang cụm ExpressVPN US mới để đăng nhập lại..."
                        )
                        if self.wait_if_paused_or_stopped(2):
                            return
                        continue
                    return
            except Exception as e:
                self.background_log_signal.emit(f"❌ [VPN] Lỗi thực thi ExpressVPN: {str(e)}")
            finally:
                self.vpn_gpm_finished_signal.emit()

        # Chạy bằng luồng phụ tránh đơ app
        import threading
        threading.Thread(target=run_vpn, daemon=True).start()

    def _on_username_updated(self, new_username, account_email):
        """Lưu kết quả mới dạng new_username|mk_tiktok|email|mk_hotmail|token|client_id sau khi đổi Username thành công."""
        if not new_username or not account_email:
            return
        raw_acc = self.get_current_raw_account()
        cur_res = self.result_output.text().strip()
        _, tk_pass, em, hm_pass = extract_tiktok_and_hotmail_creds(raw_acc)
        if not em:
            em = account_email
        if not hm_pass:
            _, hm_pass, _ = extract_email_and_password(cur_res or find_result_by_email(em) or "")
        if not tk_pass:
            tk_pass = hm_pass

        outh2, client_id = parse_oauth2_and_client_id(cur_res or find_result_by_email(em) or raw_acc)
        if outh2 and client_id:
            new_line = f"{new_username}|{tk_pass}|{em}|{hm_pass}|{outh2}|{client_id}"
        else:
            new_line = f"{new_username}|{tk_pass}|{em}|{hm_pass}"

        self.result_output.setText(new_line)
        replace_result_by_email(em, new_line)

        if em.lower() in self.account_gpm_map:
            self.account_gpm_map[new_username.lower()] = self.account_gpm_map[em.lower()]
            self.save_settings_from_gui()

        self.log_output.append(f"💾 [Kết quả mới] Đã lưu Username mới vào results.txt: {new_username}|{tk_pass}|{em}|...")

    def _on_auto_advance_next(self):
        """Tự động chuyển sang tài khoản tiếp theo & profile GPM tiếp theo khi đăng nhập thành công."""
        if self.global_stop_event.is_set():
            return
        if not self.advance_target_account():
            self.advance_gpm_profile()

    def _finish_tiktok_post_login(self, target_tab, browser, target, api_url, already_logged_in, auto_advance=False):
        """Xử lý sau khi đăng nhập TikTok: tắt tiếng, đổi Tên/Avatar (nếu tích) hoặc đóng GPM + tắt VPN + sang nick mới."""
        try:
            target_tab.evaluate("window.__mute_tiktok && window.__mute_tiktok()")
            target_tab.keyboard.press("m")
        except Exception:
            pass
        self.background_log_signal.emit("🔇 [TikTok] Đã tắt tiếng hoàn toàn (Mute site).")

        if already_logged_in:
            do_nick = self.cb_change_nickname.isChecked()
            do_avatar = self.cb_change_avatar.isChecked()
            if do_nick or do_avatar:
                self._auto_advance_after_profile_update = bool(auto_advance)
                self.background_log_signal.emit("🚀 [Tự động] Đã đăng nhập TikTok thành công -> Tự động chuyển sang Đổi Tên Nick & Avatar sau 2s...")
                if self.wait_if_paused_or_stopped(2):
                    return
                self.trigger_change_name_avatar_signal.emit()
            else:
                self.background_log_signal.emit("ℹ️ [TikTok] Đã đăng nhập TikTok thành công (Tùy chọn Đổi tên/Avatar đang tắt).")
                self.background_log_signal.emit("🛑 [TikTok] Đang đóng trình duyệt Chrome GPM...")
                try:
                    browser.close()
                    self.background_log_signal.emit("🛑 [TikTok] Đã đóng Chrome thành công!")
                except Exception as close_err:
                    self.background_log_signal.emit(f"⚠️ [TikTok] Lỗi khi đóng Chrome: {close_err}")

                if target and target.get("id"):
                    try:
                        base_api = api_url.rstrip('/')
                        requests.get(f"{base_api}/profiles/close/{target['id']}", timeout=5)
                        requests.get(f"{base_api}/api/v3/profiles/close/{target['id']}", timeout=5)
                    except Exception:
                        pass

                self.background_log_signal.emit("🌐 [VPN] Đang tự động ngắt kết nối ExpressVPN...")
                try:
                    cmd_path = r'cd /d "C:\Program Files\ExpressVPN" && .\expressvpnctl'
                    subprocess.run(f'{cmd_path} disconnect', shell=True, capture_output=True, timeout=15)
                    self.background_log_signal.emit("✅ [VPN] Đã tự động ngắt kết nối ExpressVPN thành công!")
                    self._cleanup_stale_virtual_vpn_adapters()
                except Exception as vpn_err:
                    self.background_log_signal.emit(f"⚠️ [VPN] Không thể ngắt kết nối ExpressVPN: {vpn_err}")

                self.background_log_signal.emit("🎉 [Hoàn tất] Đã hoàn thành đăng nhập TikTok thành công!")
                if auto_advance:
                    self.auto_advance_next_signal.emit()
        else:
            self.background_log_signal.emit("⚠️ [TikTok] Chưa hoàn tất đăng nhập tự động -> Giữ nguyên cửa sổ GPM Chrome để bạn kiểm tra.")

    def _human_move_and_click(self, page, locator):
        """Di chuột mượt theo quỹ đạo ngẫu nhiên tới phần tử và click tự nhiên như người thật."""
        try:
            locator.scroll_into_view_if_needed(timeout=2000)
        except Exception:
            pass
        box = None
        try:
            box = locator.bounding_box()
        except Exception:
            box = None
        if box and box.get("width", 0) > 2 and box.get("height", 0) > 2:
            tx = box["x"] + box["width"] * random.uniform(0.28, 0.72)
            ty = box["y"] + box["height"] * random.uniform(0.28, 0.72)
            try:
                page.mouse.move(tx, ty, steps=random.randint(10, 18))
                time.sleep(random.uniform(0.10, 0.24))
                page.mouse.down()
                time.sleep(random.uniform(0.04, 0.11))
                page.mouse.up()
                return True
            except Exception:
                pass
        try:
            locator.click(timeout=2500)
            return True
        except Exception:
            return False

    def _human_type_text(self, page, locator, text):
        """Click vào ô nhập như người thật, xóa cũ và gõ từng phím với độ trễ ngẫu nhiên (đủ event keydown/input/keyup)."""
        self._human_move_and_click(page, locator)
        time.sleep(random.uniform(0.18, 0.38))
        try:
            existing = locator.input_value(timeout=500)
            if existing:
                page.keyboard.press("Control+A")
                time.sleep(random.uniform(0.06, 0.14))
                page.keyboard.press("Backspace")
                time.sleep(random.uniform(0.10, 0.22))
        except Exception:
            pass
        for idx, ch in enumerate(str(text or "")):
            page.keyboard.type(ch, delay=random.randint(35, 95))
            if idx > 0 and idx % random.randint(6, 10) == 0:
                time.sleep(random.uniform(0.06, 0.16))

    def _fill_tiktok_otp_box(self, target_tab, otp_code):
        """Điền 6 số OTP vào ô mã xác minh trên TikTok theo thao tác người thật."""
        otp_sel = (
            'input[placeholder*="6-digit" i], input[placeholder*="code" i], input[placeholder*="mã" i], '
            'input[autocomplete="one-time-code"], div[class*="code-input" i] input, div[data-e2e*="code" i] input'
        )
        loc = target_tab.locator(otp_sel)
        cnt = loc.count()
        if cnt >= 6:
            self._human_move_and_click(target_tab, loc.first)
            time.sleep(random.uniform(0.20, 0.40))
            for d in str(otp_code):
                target_tab.keyboard.type(d, delay=random.randint(75, 155))
        elif cnt > 0:
            self._human_type_text(target_tab, loc.first, str(otp_code))
        else:
            for d in str(otp_code):
                target_tab.keyboard.type(d, delay=random.randint(75, 155))

        time.sleep(random.uniform(0.65, 1.15))
        for btn_sel in [
            'button[data-e2e="login-button"]',
            'button[type="submit"]',
            'button:has-text("Log in")',
            'button:has-text("Next")',
            'button:has-text("Continue")',
            'button:has-text("Đăng nhập")',
            'button:has-text("Tiếp")',
        ]:
            try:
                b = target_tab.locator(btn_sel).first
                if b.count() > 0 and b.is_visible(timeout=300) and b.is_enabled():
                    self._human_move_and_click(target_tab, b)
                    return
            except Exception:
                pass
        try:
            target_tab.keyboard.press("Enter")
        except Exception:
            pass

    def _submit_tiktok_email_credentials(self, target_tab, tiktok_email, tiktok_pass, sig):
        """Mở trang chủ TikTok lấy cookie tự nhiên (ttwid/msToken) rồi bấm Log in -> Email + Mật khẩu."""
        self.background_log_signal.emit("🌐 [TikTok Email] Đang vào trang chủ https://www.tiktok.com/ để lấy cookie tự nhiên (tránh Maximum)...")
        try:
            if "tiktok.com" not in (target_tab.url or "").lower():
                target_tab.goto("https://www.tiktok.com/", wait_until="domcontentloaded", timeout=60000)
        except Exception as ge:
            self.background_log_signal.emit(f"⚠️ [TikTok Email] Ghi chú tải trang chủ: {ge}")

        if self.wait_if_paused_or_stopped(random.uniform(3.2, 4.5)):
            return None
        try:
            target_tab.bring_to_front()
        except Exception:
            pass
        dismiss_tiktok_popups(target_tab, self.background_log_signal)

        # Đợi tối đa 15s cho trang chủ tiktok.com render xong nút Log in (hoặc avatar nếu đã login)
        top_login_sels = [
            '#header-login-button',
            'button[data-e2e="top-login-button"]',
            'button[aria-label="Log in"]',
            'button:has-text("Log in")',
            'button:has-text("Đăng nhập")',
        ]
        for w_top in range(15):
            if self.wait_if_paused_or_stopped():
                return None
            dismiss_tiktok_popups(target_tab, self.background_log_signal)
            if target_tab.locator('a[data-e2e="nav-profile"], div[data-e2e="profile-icon"], img[class*="ImgAvatar"]').count() > 0:
                self.background_log_signal.emit("ℹ️ [TikTok] Tài khoản đã đăng nhập sẵn trên profile GPM này!")
                return "already_logged_in"
            if target_tab.locator('input[type="password"]').count() > 0:
                break
            clicked_top = False
            for top_login_sel in top_login_sels:
                try:
                    tl = target_tab.locator(top_login_sel).first
                    if tl.count() > 0 and tl.is_visible(timeout=250):
                        self.background_log_signal.emit("👆 [TikTok Email] Đã thấy nút 'Log in' trên trang chủ -> Bấm mở bảng đăng nhập...")
                        self._human_move_and_click(target_tab, tl)
                        self.wait_if_paused_or_stopped(random.uniform(1.6, 2.5))
                        clicked_top = True
                        break
                except Exception:
                    pass
            if clicked_top:
                break
            if self.wait_if_paused_or_stopped(1):
                return None

        # Chọn 'Use phone / email / username' -> 'Log in with email or username' ngay trong modal (TUYỆT ĐỐI KHÔNG goto thẳng /login/phone-or-email/email)
        for step_click in range(5):
            if target_tab.locator('input[type="password"]').count() > 0:
                break
            clicked_channel = False
            for ch_sel in [
                '[data-e2e="channel-item"]:has-text("Use phone / email / username")',
                '[data-e2e="channel-item"]:has-text("Sử dụng số điện thoại")',
                'div[role="link"]:has-text("Use phone / email / username")',
                'a[href*="/login/phone-or-email/email"]',
                'a:has-text("Log in with email or username")',
                'a:has-text("Đăng nhập bằng email")',
                'a:has-text("Log in with email")',
            ]:
                try:
                    sw = target_tab.locator(ch_sel).first
                    if sw.count() > 0 and sw.is_visible(timeout=300):
                        self._human_move_and_click(target_tab, sw)
                        self.wait_if_paused_or_stopped(random.uniform(1.2, 2.0))
                        clicked_channel = True
                        break
                except Exception:
                    pass
            if not clicked_channel:
                if self.wait_if_paused_or_stopped(1):
                    return None

        email_sel = 'input[name="username"], input[placeholder*="Email" i], input[type="email"], input[autocomplete="username"]'
        pass_sel = 'input[type="password"], input[placeholder*="Password" i], input[placeholder*="Mật khẩu" i]'

        form_ready = False
        for wait_s in range(1, 22):
            if self.wait_if_paused_or_stopped():
                return None
            dismiss_tiktok_popups(target_tab, self.background_log_signal)
            try:
                if target_tab.locator('a[data-e2e="nav-profile"], div[data-e2e="profile-icon"], img[class*="ImgAvatar"]').count() > 0:
                    self.background_log_signal.emit("ℹ️ [TikTok] Tài khoản đã đăng nhập sẵn trên profile GPM này!")
                    return "already_logged_in"

                # Nếu TikTok nhảy về tab Phone hoặc danh sách kênh login -> tự bấm chuyển sang Email
                for switch_sel in [
                    'a[href*="/login/phone-or-email/email"]',
                    'a:has-text("Log in with email or username")',
                    'a:has-text("Đăng nhập bằng email")',
                    '[data-e2e="channel-item"]:has-text("Use phone / email / username")',
                ]:
                    sw = target_tab.locator(switch_sel).first
                    if sw.count() > 0 and sw.is_visible(timeout=200):
                        sw.click(timeout=1500, force=True)
                        target_tab.wait_for_timeout(800)
                        break

                if self._is_tiktok_max_attempts(target_tab):
                    self.background_log_signal.emit("⚠️ [TikTok Rate-Limit] Trang đăng nhập báo 'Maximum number of attempts' -> Tắt Chrome & đổi VPN US khác!")
                    return "retry_vpn"

                if target_tab.locator(email_sel).count() > 0 and target_tab.locator(pass_sel).count() > 0:
                    form_ready = True
                    break
            except Exception:
                pass
            if wait_s == 12:
                diagnose_and_assist_tiktok_sync(target_tab, "Chờ form điền Email + Mật khẩu", sig)
            if self.wait_if_paused_or_stopped(1):
                return None

        if not form_ready:
            self.background_log_signal.emit("❌ [TikTok Email] Không tìm thấy ô nhập Email/Mật khẩu sau 20s -> Gọi AI phân tích...")
            diagnose_and_assist_tiktok_sync(target_tab, "Không thấy ô nhập Email+MK", sig)
            return "failed"

        self.background_log_signal.emit(f"✍️ [TikTok Email] Đang thao tác tự nhiên điền Email '{tiktok_email}' và Mật khẩu TikTok...")
        # Di chuột tự nhiên trên trang và nghỉ nhẹ giống người thật đang nhìn form
        try:
            target_tab.mouse.move(random.randint(380, 620), random.randint(210, 320), steps=random.randint(8, 14))
        except Exception:
            pass
        if self.wait_if_paused_or_stopped(random.uniform(0.9, 1.5)):
            return None

        em_inp = target_tab.locator(email_sel).first
        pw_inp = target_tab.locator(pass_sel).first
        self._human_type_text(target_tab, em_inp, tiktok_email)
        if self.wait_if_paused_or_stopped(random.uniform(0.75, 1.35)):
            return None
        self._human_type_text(target_tab, pw_inp, tiktok_pass)
        if self.wait_if_paused_or_stopped(random.uniform(0.9, 1.6)):
            return None

        clicked_login = False
        for btn_sel in ['button[data-e2e="login-button"]', 'button[type="submit"]', 'button:has-text("Log in")', 'button:has-text("Đăng nhập")']:
            try:
                btn = target_tab.locator(btn_sel).first
                if btn.count() > 0 and btn.is_visible(timeout=300) and btn.is_enabled():
                    if self._human_move_and_click(target_tab, btn):
                        clicked_login = True
                        break
            except Exception:
                pass
        if not clicked_login:
            pw_inp.press("Enter")
        self.background_log_signal.emit("🚀 [TikTok Email] Đã bấm Log in -> Đang theo dõi OTP / Captcha / Trạng thái đăng nhập...")
        return "submitted"

    def _is_tiktok_max_attempts(self, target_tab, extra_text=""):
        """Kiểm tra nhanh lỗi 'Maximum number of attempts reached' / 'Too many attempts' trên trang TikTok."""
        keywords = ("maximum number", "too many attempts", "số lần thử tối đa", "quá nhiều lần thử", "quá số lần")
        low_extra = (extra_text or "").lower()
        if any(k in low_extra for k in keywords):
            return low_extra[:120]
        try:
            hit = target_tab.evaluate('''() => {
                const kws = ['maximum number', 'too many attempts', 'số lần thử tối đa', 'quá nhiều lần thử'];
                const nodes = document.querySelectorAll('div[type="error"], [data-e2e="login-error"], [role="alert"], [class*="Toast" i], [class*="Error" i]');
                for (const el of nodes) {
                    const t = (el.innerText || '').trim();
                    const tl = t.toLowerCase();
                    if (kws.some(k => tl.includes(k))) return t;
                }
                const bodyTxt = (document.body ? document.body.innerText : '').toLowerCase();
                for (const k of kws) {
                    if (bodyTxt.includes(k)) return k;
                }
                return '';
            }''')
            return hit or ""
        except Exception:
            return ""

    def _close_gpm_for_vpn_retry(self, browser, target, api_url):
        """Đóng sạch trình duyệt GPM Chrome để chuẩn bị đổi sang cụm VPN US mới."""
        self.background_log_signal.emit("🛑 [GPM] Đang tắt trình duyệt Chrome để đổi sang cụm VPN US khác...")
        try:
            if browser:
                browser.close()
        except Exception:
            pass
        if target and target.get("id"):
            try:
                base_api = api_url.rstrip('/')
                requests.get(f"{base_api}/profiles/close/{target['id']}", timeout=5)
                requests.get(f"{base_api}/api/v3/profiles/close/{target['id']}", timeout=5)
            except Exception:
                pass
        self.active_gpm_profile = None
        self.wait_if_paused_or_stopped(2.5)

    def _login_tiktok_email_otp_on_tab(self, target_tab, tiktok_email, tiktok_pass, oauth_recovery_str):
        """Đăng nhập TikTok trên GPM bằng Email + MK + OTP Hotmail (kèm AI chẩn đoán lỗi)."""
        class _LogSig:
            def __init__(self, emit_fn):
                self.emit = emit_fn
        sig = _LogSig(self.background_log_signal.emit)

        sub_state = self._submit_tiktok_email_credentials(target_tab, tiktok_email, tiktok_pass, sig)
        if sub_state is None:
            return None
        if sub_state == "already_logged_in":
            return True
        if sub_state == "retry_vpn":
            return "retry_vpn"
        if sub_state != "submitted":
            return False

        captcha_notified = False
        send_code_clicked = False
        otp_filled = False
        ai_calls = 0
        idle_sec = 0

        for step_sec in range(1, 96):
            if self.wait_if_paused_or_stopped(1):
                return None
            dismiss_tiktok_popups(target_tab, self.background_log_signal)
            try:
                target_tab.evaluate("window.__mute_tiktok && window.__mute_tiktok()")
            except Exception:
                pass

            try:
                curr_url = target_tab.url.lower()
                logged_in_dom = target_tab.locator(
                    'a[data-e2e="nav-profile"], div[data-e2e="profile-icon"], img[class*="ImgAvatar"], #header-more-menu-icon'
                ).count() > 0
                if logged_in_dom and "/login" not in curr_url:
                    self.background_log_signal.emit(f"🎉 [TikTok Email] ĐÃ ĐĂNG NHẬP THÀNH CÔNG (sau {step_sec}s)! URL: {target_tab.url}")
                    return True

                # 0. Kiểm tra ngay nếu dính 'Maximum number of attempts reached' -> báo tắt Chrome đổi VPN US khác!
                max_hit = self._is_tiktok_max_attempts(target_tab)
                if max_hit:
                    self.background_log_signal.emit(f"⚠️ [TikTok Rate-Limit] Phát hiện '{max_hit}' -> Sẽ tắt Chrome và đổi sang VPN US khác ngay!")
                    if self.gemini_watch_enabled:
                        self._capture_tiktok_html_for_gemini(target_tab, "Login Email+OTP bị Rate-Limit", max_hit, run_ai=False)
                    return "retry_vpn"

                # 1. Phát hiện Captcha -> báo rõ lên Log để người dùng kéo/giải tay trên GPM, KHÔNG tự giải/bypass
                has_captcha = target_tab.evaluate('''() => {
                    const sel = '#captcha-verify-image, .captcha_verify_container, .secsdk-captcha-wrapper, [id*="captcha" i], div[class*="captcha_verify" i]';
                    for (const el of document.querySelectorAll(sel)) {
                        const r = el.getBoundingClientRect();
                        if (r.width > 20 && r.height > 20) return true;
                    }
                    const txt = (document.body ? document.body.innerText : '').toLowerCase();
                    return txt.includes('drag the slider') || txt.includes('fit the puzzle') || txt.includes('select 2 objects') || txt.includes('kéo thanh trượt');
                }''')
                if has_captcha:
                    if not captcha_notified:
                        self.background_log_signal.emit("🧩 [Captcha TikTok] Phát hiện Captcha trên GPM Chrome — Vui lòng giải tay trên cửa sổ Chrome, tool đang chờ bạn giải xong để tự chạy tiếp!")
                        captcha_notified = True
                    idle_sec = 0
                    continue
                elif captcha_notified:
                    self.background_log_signal.emit("✅ [Captcha TikTok] Đã qua màn hình Captcha -> Tiếp tục kiểm tra OTP / Đăng nhập!")
                    captcha_notified = False

                # 2. Nếu hiện bảng chọn phương thức xác minh ("Verify it's really you") -> chọn Email
                for email_ch_sel in ['[data-e2e="channel-item"]:has-text("Email")', 'div[role="button"]:has-text("Email")', 'div[role="link"]:has-text("Email")']:
                    ch = target_tab.locator(email_ch_sel).first
                    if ch.count() > 0 and ch.is_visible(timeout=200):
                        ch.click(timeout=1500, force=True)
                        self.background_log_signal.emit("📲 [TikTok OTP] Đã chọn xác minh qua Email!")
                        target_tab.wait_for_timeout(1000)
                        idle_sec = 0
                        break

                # 3. Kiểm tra màn hình yêu cầu mã OTP 6 số gửi về Hotmail
                otp_loc = target_tab.locator(
                    'input[placeholder*="6-digit" i], input[placeholder*="code" i], input[placeholder*="mã" i], '
                    'input[autocomplete="one-time-code"], div[class*="code-input" i] input'
                )
                send_btn = target_tab.locator('button[data-e2e="send-code-button"], button:has-text("Send code"), div[role="button"]:has-text("Send code"), button:has-text("Gửi mã")').first
                if (otp_loc.count() > 0 or (send_btn.count() > 0 and send_btn.is_visible(timeout=200))) and not otp_filled:
                    if send_btn.count() > 0 and send_btn.is_visible(timeout=200) and not send_code_clicked:
                        try:
                            if send_btn.is_enabled():
                                send_btn.click(timeout=2000, force=True)
                                self.background_log_signal.emit("📲 [TikTok OTP] Đã bấm nút gửi mã xác minh về Hotmail!")
                                if self.wait_if_paused_or_stopped(1.5):
                                    return None
                                max_otp_hit = self._is_tiktok_max_attempts(target_tab)
                                if max_otp_hit:
                                    self.background_log_signal.emit(f"⚠️ [TikTok Rate-Limit] Bị chặn gửi OTP ('{max_otp_hit}') -> Tắt Chrome & đổi sang VPN US khác!")
                                    return "retry_vpn"
                        except Exception:
                            pass
                        send_code_clicked = True

                    if not oauth_recovery_str:
                        self.background_log_signal.emit("⚠️ [TikTok OTP] TikTok yêu cầu mã xác minh Email nhưng chưa có OAuth2 Hotmail của nick này!")
                        return False

                    self.background_log_signal.emit("📩 [TikTok OTP] Phát hiện ô nhập 6 số OTP -> Đợi 4s rồi quét OAuth2 hộp thư Hotmail...")
                    if self.wait_if_paused_or_stopped(4):
                        return None
                    otp_code = get_outlook_otp_via_api(
                        oauth_recovery_str, sig,
                        stop_event=self.global_stop_event,
                        pause_event=self.global_pause_event,
                        prefer_sender="tiktok"
                    )
                    if otp_code:
                        self.background_log_signal.emit(f"🎯 [TikTok OTP] Đã lấy được OTP TikTok: {otp_code} -> Tự động điền vào GPM Chrome!")
                        self._fill_tiktok_otp_box(target_tab, otp_code)
                        otp_filled = True
                        idle_sec = 0
                        continue
                    else:
                        self.background_log_signal.emit("❌ [TikTok OTP] Không tìm thấy mã OTP TikTok mới trong hộp thư Hotmail!")
                        return False

                # 4. Kiểm tra dòng chữ báo lỗi đỏ trên TikTok hoặc kẹt > 14s -> Gọi AI (agy.exe) chẩn đoán tiếng Việt
                err_txt = target_tab.evaluate('''() => {
                    const errs = document.querySelectorAll('div[type="error"], [data-e2e="login-error"], span[class*="Error" i], div[class*="ErrorText" i]');
                    for (const el of errs) {
                        const t = (el.innerText || '').trim();
                        if (t.length > 2) return t;
                    }
                    return "";
                }''')
                if err_txt and self._is_tiktok_max_attempts(target_tab, extra_text=err_txt):
                    self.background_log_signal.emit(f"⚠️ [TikTok Rate-Limit] Phát hiện '{err_txt}' -> Tắt Chrome & đổi sang VPN US khác!")
                    return "retry_vpn"

                idle_sec += 1
                if (err_txt or idle_sec >= 14) and ai_calls < 2:
                    ai_calls += 1
                    idle_sec = 0
                    if err_txt:
                        self.background_log_signal.emit(f"⚠️ [TikTok Cảnh báo trên web]: {err_txt}")
                    self.background_log_signal.emit("🤖 [AI Chẩn đoán] Đang gọi Antigravity CLI (agy.exe) phân tích nguyên nhân trên màn hình TikTok...")
                    ai_res = diagnose_and_assist_tiktok_sync(target_tab, "Đăng nhập Email+MK+OTP", sig)
                    diag_str = (ai_res or {}).get("diagnosis", "")
                    if self._is_tiktok_max_attempts(target_tab, extra_text=f"{err_txt} {diag_str}"):
                        self.background_log_signal.emit("🔄 [AI Chẩn đoán] Xác định dính giới hạn 'Maximum number of attempts' -> Tắt Chrome & đổi VPN US khác!")
                        return "retry_vpn"
                    if ai_res and ai_res.get("action") == "error":
                        self.background_log_signal.emit("🛑 [AI Kết luận] Tài khoản/mật khẩu hoặc giới hạn phiên gặp lỗi -> Dừng tự động để bạn kiểm tra.")
                        return False
                    if err_txt and (not ai_res or ai_res.get("action") != "acted"):
                        return False
            except Exception as loop_err:
                err_low = str(loop_err).lower()
                if "target page, context or browser has been closed" in err_low or "targetclosederror" in err_low or "connection" in err_low:
                    try:
                        if target_tab.is_closed():
                            ctx_pages = [pg for pg in target_tab.context.pages if not pg.is_closed() and "tiktok.com" in pg.url.lower()]
                            if ctx_pages:
                                target_tab = ctx_pages[0]
                                continue
                            self.background_log_signal.emit("⚠️ [GPM/CDP] Tab hoặc trình duyệt GPM Chrome đã bị đóng/mất kết nối giữa chừng!")
                            return False
                    except Exception:
                        self.background_log_signal.emit("⚠️ [GPM/CDP] Mất kết nối CDP tới trình duyệt GPM Chrome!")
                        return False

        self.background_log_signal.emit("⚠️ [TikTok Email] Hết 95s chờ đăng nhập Email+OTP -> Gọi AI phân tích trạng thái cuối...")
        diagnose_and_assist_tiktok_sync(target_tab, "Hết thời gian chờ đăng nhập", sig)
        return False

    def _run_clean_no_cdp_email_otp_login(self, remote_address, target, api_url, tiktok_email, account_password, oauth_recovery_str):
        """
        Chế độ SẠCH 0% Playwright CDP lúc đăng nhập TikTok để thoát 100% lỗi Maximum:
        - Chỉ mở trang chủ https://www.tiktok.com/ qua HTTP /json/new (không gắn debugger Runtime.enable).
        - Tự động quét OTP Hotmail ngầm & copy sẵn vào Clipboard khi thấy bạn vào màn hình Login.
        - Tự động theo dõi /json/list (HTTP thuần): khi thấy đã vào được nick -> tự nối tiếp Đổi Avatar + Tên + Username!
        """
        class _LogSig:
            def __init__(self, emit_fn):
                self.emit = emit_fn
        sig = _LogSig(self.background_log_signal.emit)

        # 1. Mở trang chủ tiktok.com qua HTTP /json/new (0% Playwright, 0% Runtime.enable)
        opened_clean = False
        for _ in range(10):
            if self.wait_if_paused_or_stopped():
                return None
            try:
                tabs = requests.get(f"{remote_address}/json/list", timeout=2).json()
                if any("tiktok.com" in (t.get("url") or "").lower() for t in tabs):
                    opened_clean = True
                    break
                r_new = requests.put(f"{remote_address}/json/new?https://www.tiktok.com/", timeout=3)
                if r_new.status_code == 200:
                    opened_clean = True
                    break
            except Exception:
                time.sleep(0.8)

        self.background_log_signal.emit(
            "🛡️ [Chế độ Sạch 0% CDP] Đã mở sạch Chrome GPM & trang chủ tiktok.com (không gắn Playwright để tránh 100% lỗi Maximum)!"
        )
        self.background_log_signal.emit(
            f"📋 Thông tin đăng nhập: Email = {tiktok_email} | MK TikTok = {account_password}"
        )
        self.background_log_signal.emit(
            "👉 Bạn bấm 'Log in' → chọn 'Use phone / email / username' → 'Log in with email or username' rồi dán Email + MK (dùng nút Copy Email / Copy Mật Khẩu trên tool)."
        )

        saw_login_url = False
        otp_watcher_started = False
        logged_in_confirmed = False

        def _watch_tiktok_otp():
            if not oauth_recovery_str:
                return
            self.background_log_signal.emit("📩 [OTP Ngầm] Đang tự động canh hộp thư Hotmail chờ mã 6 số TikTok gửi về...")
            otp_code = get_outlook_otp_via_api(
                oauth_recovery_str, sig,
                stop_event=self.global_stop_event,
                pause_event=self.global_pause_event,
                prefer_sender="tiktok"
            )
            if otp_code and not self.global_stop_event.is_set():
                prev_auto = self._auto_gpm_after_otp
                self._auto_gpm_after_otp = False
                self.otp_received_signal.emit(otp_code)
                self._auto_gpm_after_otp = prev_auto
                self.background_log_signal.emit(
                    f"🎯 [OTP TikTok]: {otp_code} — Đã copy sẵn vào Clipboard, bạn chỉ việc Ctrl+V vào Chrome!"
                )

        # 2. Theo dõi URL qua HTTP /json/list (tối đa 180s) — hoàn toàn không gắn Playwright CDP!
        for sec in range(180):
            if self.wait_if_paused_or_stopped(1):
                return None
            try:
                tabs = requests.get(f"{remote_address}/json/list", timeout=2).json()
                tt_urls = [(t.get("url") or "").lower() for t in tabs if "tiktok.com" in (t.get("url") or "").lower()]
                if any("/login" in u for u in tt_urls):
                    saw_login_url = True
                    if not otp_watcher_started and oauth_recovery_str:
                        otp_watcher_started = True
                        threading.Thread(target=_watch_tiktok_otp, daemon=True).start()
                elif saw_login_url and tt_urls:
                    # Đã thoát khỏi /login sang trang chính (foryou / @username / home)
                    if any(("/@" in u or "foryou" in u or u.rstrip("/").endswith("tiktok.com")) for u in tt_urls):
                        logged_in_confirmed = True
                        break
            except Exception:
                pass

        if logged_in_confirmed:
            self.background_log_signal.emit("🎉 [TikTok] Đã đăng nhập thành công trên Chrome GPM sạch!")
            do_nick = self.cb_change_nickname.isChecked()
            do_avatar = self.cb_change_avatar.isChecked()
            if do_nick or do_avatar:
                self._auto_advance_after_profile_update = True
                self.background_log_signal.emit("🚀 [Tự động] Đang chuyển sang Đổi Avatar + Tên Nick + Username sau 2s...")
                if self.wait_if_paused_or_stopped(2):
                    return None
                self.trigger_change_name_avatar_signal.emit()
            else:
                if target and target.get("id"):
                    try:
                        base_api = api_url.rstrip('/')
                        requests.get(f"{base_api}/profiles/close/{target['id']}", timeout=5)
                    except Exception:
                        pass
                try:
                    cmd_path = r'cd /d "C:\Program Files\ExpressVPN" && .\expressvpnctl'
                    subprocess.run(f'{cmd_path} disconnect', shell=True, capture_output=True, timeout=15)
                    self._cleanup_stale_virtual_vpn_adapters()
                except Exception:
                    pass
                self.auto_advance_next_signal.emit()
            return "done"

        self.background_log_signal.emit("⏳ [GPM] Hết 180s chờ đăng nhập — giữ nguyên cửa sổ Chrome GPM để bạn tiếp tục hoặc bấm 'Đổi Tên + Avatar' khi xong.")
        return "done"

    def open_gpm_profile_and_tiktok(self, profile_name, api_url, account_password=None, login_mode="qrcode", tiktok_email=None, oauth_recovery_str=None):
        """Tìm profile theo đúng tên, mở bằng GPM API v3 rồi mở TikTok qua CDP."""
        if not account_password:
            acc_text = self.get_current_raw_account() or self.result_output.text().strip()
            _, account_password, _ = extract_email_and_password(acc_text)

        if not is_gpm_running():
            self.background_log_signal.emit("🚀 Phát hiện GPMLogin chưa mở -> Đang tự động mở và giải License...")
            new_api = auto_detect_or_launch_gpm(log_func=self.background_log_signal.emit)
            if new_api:
                api_url = new_api
                self.gpm_api_detected_signal.emit(new_api)

        api_url = api_url.rstrip('/')
        try:
            if self.wait_if_paused_or_stopped():
                return
            self.background_log_signal.emit(f"🧭 [Bước 3] Đang tìm profile GPM: {profile_name}")
            target = find_gpm_profile(api_url, profile_name)
            if self.wait_if_paused_or_stopped():
                return
            if not target:
                self.background_log_signal.emit(f"⚡ Profile '{profile_name}' chưa có trên GPM -> Đang tự động gọi API tạo mới...")
                cfg = load_gui_config()
                target_group = cfg.get("gpm_group", "US") or "US"
                new_pid = create_single_gpm_profile(
                    api_url, 
                    profile_name, 
                    group=target_group, 
                    canvas=True, 
                    client_rect=True, 
                    webgl=True, 
                    audio=True, 
                    font=True, 
                    webrtc=True
                )
                if new_pid:
                    self.background_log_signal.emit(f"✅ Đã tự động tạo profile '{profile_name}' (Nhóm: {target_group}) với đầy đủ Anti-Detect (Canvas, ClientRect, WebGL, Audio Noise, FakeFont, WebRTC) thành công!")
                    target = {"id": new_pid, "name": profile_name}
                else:
                    raise RuntimeError(f"Không tìm thấy và không thể tự động tạo profile: {profile_name}")

            if self.wait_if_paused_or_stopped():
                return
            # Cấu hình Native 'Mute site' (Block sound) vào file Preferences của Profile GPM trước khi mở
            if target and target.get("profile_path"):
                if set_gpm_profile_mute_site(target.get("profile_path")):
                    self.background_log_signal.emit(f"🔇 [GPM] Đã bật Native 'Mute site' (Block sound) cho TikTok trong profile {target.get('name')}!")

            response = requests.get(
                f"{api_url}/profiles/start/{target['id']}",
                params={"win_pos": "10,10", "win_size": "480,760"},
                timeout=30
            )
            response.raise_for_status()
            payload = response.json()
            if not payload.get("success"):
                raise RuntimeError(payload.get("message", "GPM từ chối mở profile"))

            self.active_gpm_profile = (api_url, target['id'])
            remote_address = (payload.get("data") or {}).get("remote_debugging_address")
            if not remote_address:
                raise RuntimeError("GPM không trả về remote_debugging_address")

            if not remote_address.startswith(("http://", "https://")):
                remote_address = f"http://{remote_address}"

            # Đợi 3 giây sau khi bật Chrome để Chrome và extension ExpressVPN ổn định
            self.background_log_signal.emit("⏳ [GPM] Đã khởi động Chrome -> Đang đợi 3s để Chrome và tiện ích (ExpressVPN) ổn định...")
            if self.wait_if_paused_or_stopped(3):
                return

            # NHÁNH SẠCH 0% PLAYWRIGHT CDP LÚC LOGIN: Tránh 100% lỗi Maximum của TikTok!
            if login_mode == "email_otp":
                return self._run_clean_no_cdp_email_otp_login(
                    remote_address, target, api_url, tiktok_email, account_password, oauth_recovery_str
                )

            # 1. Kết nối Playwright tới trình duyệt GPM TRƯỚC TIÊN để cài đặt Mute ngay từ đầu
            try:
                patch_playwright_driver()
                from playwright.sync_api import sync_playwright
                with sync_playwright() as p:
                    # Chờ Chrome mở cổng CDP và thử kết nối nhiều lần tránh ECONNREFUSED
                    browser = None
                    last_conn_err = None
                    for conn_attempt in range(1, 61):
                        if self.wait_if_paused_or_stopped():
                            return
                        try:
                            browser = p.chromium.connect_over_cdp(remote_address, timeout=4000)
                            if browser:
                                break
                        except Exception as ce:
                            last_conn_err = ce
                            if conn_attempt % 5 == 0:
                                self.background_log_signal.emit(f"⏳ [GPM] Đang đợi Chrome mở cổng CDP ({conn_attempt}/60s)...")
                            if self.wait_if_paused_or_stopped(1):
                                return

                    if not browser:
                        raise Exception(f"Trình duyệt GPM chưa sẵn sàng kết nối CDP ({remote_address}) sau 60s: {last_conn_err}")

                    self.background_log_signal.emit(f"✅ [GPM] Đã kết nối CDP thành công tới Chrome (sau {conn_attempt}s)!")

                    contexts = browser.contexts
                    if contexts:
                        context = contexts[0]
                        # Tìm tab đang có hoặc tạo mới (bỏ qua tab của ExpressVPN / Chrome extension)
                        target_tab = None
                        for pg in context.pages:
                            u = pg.url.lower()
                            if "expressvpn" in u or "chrome-extension://" in u:
                                continue
                            if "tiktok.com" in u:
                                target_tab = pg
                                break
                        if not target_tab:
                            for pg in context.pages:
                                u = pg.url.lower()
                                if "expressvpn" in u or "chrome-extension://" in u:
                                    continue
                                if pg.url in ("about:blank", "chrome://newtab/", ""):
                                    target_tab = pg
                                    break
                            if not target_tab:
                                target_tab = context.new_page()

                        # NHÁNH MỚI: CHẾ ĐỘ ĐĂNG NHẬP TIKTOK BẰNG EMAIL + MẬT KHẨU + OTP HOTMAIL (+ AI CHẨN ĐOÁN)
                        # Không tiêm add_init_script / AudioContext / set_viewport_size để giữ nguyên 100% vân tay gốc của GPM!
                        if login_mode == "email_otp":
                            try:
                                target_tab.bring_to_front()
                            except Exception:
                                pass
                            login_ok = self._login_tiktok_email_otp_on_tab(
                                target_tab, tiktok_email, account_password, oauth_recovery_str
                            )
                            if login_ok is None:
                                return None
                            if login_ok == "retry_vpn":
                                self._close_gpm_for_vpn_retry(browser, target, api_url)
                                return "retry_vpn"
                            self._finish_tiktok_post_login(
                                target_tab, browser, target, api_url, bool(login_ok), auto_advance=True
                            )
                            return "done"

                        # 2. Cài đặt script Mute vĩnh viễn và triệt để TRƯỚC KHI nạp trang tiktok.com (dành cho luồng QR)
                        mute_init_script = '''(() => {
                            // Mute mặc định tất cả media element ngay khi khởi tạo
                            try {
                                HTMLMediaElement.prototype.defaultMuted = true;
                                const origPlay = HTMLMediaElement.prototype.play;
                                HTMLMediaElement.prototype.play = function() {
                                    this.muted = true;
                                    this.volume = 0;
                                    return origPlay.apply(this, arguments);
                                };
                            } catch (e) {}

                            // Tạm dừng AudioContext
                            try {
                                if (window.AudioContext) {
                                    const origA = window.AudioContext;
                                    window.AudioContext = function(...args) {
                                        const ctx = new origA(...args);
                                        try { ctx.suspend(); } catch (e) {}
                                        return ctx;
                                    };
                                }
                                if (window.webkitAudioContext) {
                                    const origW = window.webkitAudioContext;
                                    window.webkitAudioContext = function(...args) {
                                        const ctx = new origW(...args);
                                        try { ctx.suspend(); } catch (e) {}
                                        return ctx;
                                    };
                                }
                            } catch (e) {}

                            // Lắng nghe DOM: hễ có video/audio xuất hiện là mute lập tức
                            try {
                                const obs = new MutationObserver((mutations) => {
                                    for (const m of mutations) {
                                        for (const node of m.addedNodes) {
                                            if (node.nodeName === 'VIDEO' || node.nodeName === 'AUDIO') {
                                                node.muted = true;
                                                node.volume = 0;
                                            } else if (node.querySelectorAll) {
                                                node.querySelectorAll('video, audio').forEach(el => {
                                                    el.muted = true;
                                                    el.volume = 0;
                                                });
                                            }
                                        }
                                    }
                                });
                                if (document.documentElement) {
                                    obs.observe(document.documentElement, { childList: true, subtree: true });
                                } else {
                                    document.addEventListener('DOMContentLoaded', () => {
                                        obs.observe(document.documentElement, { childList: true, subtree: true });
                                    });
                                }
                            } catch (e) {}

                            // Hàm mute liên tục
                            window.__mute_tiktok = () => {
                                try {
                                    document.querySelectorAll('video, audio').forEach(el => {
                                        el.muted = true;
                                        el.volume = 0;
                                    });
                                    const volSelectors = [
                                        '[data-key-interaction="video_mute"] button',
                                        'button[aria-label="Volume"]',
                                        '[data-key-interaction="video_mute"]',
                                        'button[aria-label="Mute"]',
                                        'div[class*="DivVolumeControlContainer"]'
                                    ];
                                    for (const s of volSelectors) {
                                        const volEl = document.querySelector(s);
                                        if (volEl) {
                                            const isMuted = volEl.getAttribute('aria-pressed') === 'true' ||
                                                            volEl.getAttribute('aria-label') === 'Muted' ||
                                                            volEl.querySelector('path[d*="M29.3"]');
                                            if (!isMuted) {
                                                volEl.click();
                                            }
                                        }
                                    }
                                } catch (e) {}
                            };
                            window.__mute_tiktok();
                            if (!window.__mute_interval) {
                                window.__mute_interval = setInterval(window.__mute_tiktok, 100);
                            }
                        })();'''

                        # Cài script chặn tiếng cho toàn bộ trình duyệt
                        try:
                            context.add_init_script(mute_init_script)
                        except Exception:
                            pass
                        try:
                            cdp_sess = context.new_cdp_session(target_tab)
                            cdp_sess.send("Page.addScriptToEvaluateOnNewDocument", {"source": mute_init_script})
                        except Exception:
                            pass

                        # 3. Đưa tab TikTok lên trước, giữ nguyên kích thước cửa sổ gọn 480x760 (không ép viewport 1280 làm che QR)
                        try:
                            target_tab.bring_to_front()
                        except Exception:
                            pass

                        # 4. MỞ TRỰC TIẾP TRANG QR CODE CỦA TIKTOK KHI ĐÃ CÀI ĐẶT TẮT TIẾNG TỪ ĐẦU
                        self.background_log_signal.emit("🔇 [TikTok] Đã kích hoạt chế độ Tắt tiếng (Mute) ngay từ đầu. Đang nạp trực tiếp https://www.tiktok.com/login/qrcode...")
                        try:
                            target_tab.goto("https://www.tiktok.com/login/qrcode", wait_until="domcontentloaded", timeout=60000)
                        except Exception as goto_err:
                            self.background_log_signal.emit(f"⚠️ [TikTok] Ghi chú nạp URL: {goto_err}")

                        # Đếm 3 giây sau khi chuyển sang tiktok qrcode và ép tab TikTok hiển thị trên cùng (tránh bị ExpressVPN cướp focus)
                        self.background_log_signal.emit("⏳ [TikTok] Đang đợi 3s để ổn định trang và giữ tab TikTok trên cùng...")
                        if self.wait_if_paused_or_stopped(3):
                            return
                        try:
                            target_tab.bring_to_front()
                        except Exception:
                            pass

                        self.background_log_signal.emit("⏳ [TikTok] Đang đợi trang đăng nhập mã QR tải hoàn tất...")

                        # 5. CHỜ TRANG LOAD ĐẦY ĐỦ VÀ HIỂN THỊ MÃ QR (Tối đa 90 giây)
                        qr_ready = False
                        already_logged_in = False
                        for attempt in range(1, 91):
                            if self.wait_if_paused_or_stopped():
                                return
                            # Tự động phát hiện và bấm đóng popup "Got it" / "Đã hiểu" / hướng dẫn nếu xuất hiện
                            dismiss_tiktok_popups(target_tab, self.background_log_signal)

                            # Thực thi ép mute mỗi giây và bấm phím tắt mute
                            try:
                                target_tab.evaluate("window.__mute_tiktok && window.__mute_tiktok()")
                                target_tab.keyboard.press("m")
                            except Exception:
                                pass

                            if self._is_tiktok_max_attempts(target_tab):
                                self.background_log_signal.emit("⚠️ [TikTok Rate-Limit] Phát hiện 'Maximum number of attempts' khi mở QR -> Tắt Chrome & đổi sang VPN US khác!")
                                self._close_gpm_for_vpn_retry(browser, target, api_url)
                                return "retry_vpn"

                            # Kiểm tra xem mã QR hoặc nút bấm đã xuất hiện chưa
                            try:
                                status_info = target_tab.evaluate('''() => {
                                    // 1. Kiểm tra nếu tài khoản đã đăng nhập sẵn
                                    if (document.querySelector('a[data-e2e="nav-profile"], div[data-e2e="profile-icon"], img[class*="ImgAvatar"]')) {
                                        return { status: 'already_logged_in' };
                                    }

                                    // 2. Kiểm tra xem mã QR đã render trên trang chưa (canvas, img, qrcode) và căn giữa khung gọn
                                    const qrEl = document.querySelector('canvas, [data-e2e="qr-code"], img[alt*="qr"], div[class*="qrcode"], div[class*="QRCode"]');
                                    if (qrEl) {
                                        try {
                                            if (window.innerWidth < 600) {
                                                document.documentElement.style.zoom = '0.88';
                                            }
                                            qrEl.scrollIntoView({ behavior: 'instant', block: 'center', inline: 'center' });
                                        } catch (e) {}
                                        return { status: 'qr_ready' };
                                    }

                                    // 3. Nếu đang ở trang chọn phương thức đăng nhập -> Tự click vào Use QR code
                                    const items = Array.from(document.querySelectorAll('div[data-e2e="channel-item"], div[role="link"], a, [class*="DivBoxContainer"], [class*="channel-item"]'));
                                    for (const item of items) {
                                        const txt = (item.innerText || item.textContent || '').trim().toLowerCase();
                                        if (txt.includes('use qr code') || txt.includes('qr code') || txt.includes('mã qr')) {
                                            item.click();
                                            return { status: 'clicked_qr_option' };
                                        }
                                    }

                                    // 4. Kiểm tra nút Log in nếu đang ở trang chủ (chưa vào login)
                                    const loginBtn = document.querySelector('#header-login-button, button[data-e2e="top-login-button"], button[aria-label="Log in"]');
                                    if (loginBtn) {
                                        loginBtn.click();
                                        return { status: 'clicked_login' };
                                    }

                                    return { status: 'loading' };
                                }''')

                                st = status_info.get('status') if isinstance(status_info, dict) else 'loading'
                                if st == 'already_logged_in':
                                    already_logged_in = True
                                    self.background_log_signal.emit(f"ℹ️ [TikTok] Trang đã nạp xong (sau {attempt}s)! Tài khoản đã đăng nhập sẵn.")
                                    break
                                elif st == 'qr_ready':
                                    qr_ready = True
                                    self.background_log_signal.emit(f"🎯 [TikTok] Đã hiển thị mã QR thành công (sau {attempt}s)! Sẵn sàng để bạn quét đăng nhập.")
                                    break
                                elif st == 'clicked_qr_option':
                                    self.background_log_signal.emit(f"📲 [TikTok] Đã tự động chọn mục 'Use QR code', đang chờ mã QR hiển thị...")
                                elif st == 'clicked_login':
                                    self.background_log_signal.emit(f"👆 [TikTok] Đã bấm nút 'Log in', đang chuyển vào giao diện quét mã QR...")
                            except Exception:
                                pass

                            if attempt % 10 == 0:
                                self.background_log_signal.emit(f"⏳ [TikTok] Đang đợi mã QR xuất hiện ({attempt}/90s)...")

                            target_tab.wait_for_timeout(1000)

                        if qr_ready:
                            target_tab.wait_for_timeout(1000)
                            dismiss_tiktok_popups(target_tab, self.background_log_signal)
                            self.background_log_signal.emit("✅ [TikTok] ĐÃ MỞ MÃ QR THÀNH CÔNG! Bạn có thể đưa điện thoại vào quét ngay.")
                            if account_password:
                                self.background_log_signal.emit(f"🔑 [TikTok] Đã chuẩn bị sẵn mật khẩu '{account_password}' -> Sẵn sàng tự động chọn Password và nhập nếu có xác minh.")

                            # Tự động theo dõi quá trình quét QR và xử lý bước xác minh (verify password)
                            self.background_log_signal.emit("👀 [TikTok] Đang chờ bạn quét QR... Tool sẽ tự động chọn 'Password' và nhập mật khẩu hotmail nếu hiện bước xác minh!")
                            has_filled_pass = False
                            for scan_sec in range(1, 121):
                                if self.wait_if_paused_or_stopped():
                                    return
                                dismiss_tiktok_popups(target_tab, self.background_log_signal)
                                try:
                                    if self._is_tiktok_max_attempts(target_tab):
                                        self.background_log_signal.emit("⚠️ [TikTok Rate-Limit] Bị dính 'Maximum number of attempts' khi xác minh QR -> Tắt Chrome & đổi sang VPN US khác!")
                                        self._close_gpm_for_vpn_retry(browser, target, api_url)
                                        return "retry_vpn"

                                    # 1. Kiểm tra URL hoặc avatar đã đăng nhập thành công chưa
                                    curr_url = target_tab.url.lower()
                                    if "tiktok.com" in curr_url and "/login" not in curr_url and ("/@" in curr_url or "foryou" in curr_url or curr_url.rstrip("/").endswith("tiktok.com")):
                                        avatar_found = target_tab.evaluate('''() => {
                                            return !!document.querySelector('a[data-e2e="nav-profile"], div[data-e2e="profile-icon"], img[class*="ImgAvatar"], a[href*="/@"]');
                                        }''')
                                        if avatar_found:
                                            self.background_log_signal.emit(f"🎉 [TikTok] ĐÃ ĐĂNG NHẬP THÀNH CÔNG (sau {scan_sec}s)! URL: {target_tab.url}")
                                            already_logged_in = True
                                            break

                                    # 2. Kiểm tra nếu đã xuất hiện ô nhập mật khẩu
                                    pass_input_loc = target_tab.locator(
                                        'input[type="password"], input[autocomplete*="password"], input[name*="password"], input[placeholder*="Password"], input[placeholder*="Mật khẩu"]'
                                    ).first
                                    is_pass_visible = False
                                    try:
                                        if pass_input_loc.count() > 0 and pass_input_loc.is_visible(timeout=200):
                                            is_pass_visible = True
                                    except Exception:
                                        pass

                                    if is_pass_visible and not has_filled_pass:
                                        if account_password:
                                            self.background_log_signal.emit(f"🔑 [TikTok] Đã tìm thấy ô nhập mật khẩu -> Đang tự động điền ({account_password})...")
                                            try:
                                                pass_input_loc.click(force=True, timeout=1000)
                                                target_tab.wait_for_timeout(300)
                                                pass_input_loc.fill(account_password)
                                                target_tab.wait_for_timeout(500)
                                                target_tab.keyboard.press("Enter")
                                            except Exception:
                                                target_tab.keyboard.type(account_password)
                                                target_tab.keyboard.press("Enter")

                                            target_tab.wait_for_timeout(500)
                                            # Thử click nút submit/login nếu có (hỗ trợ cả tiếng Anh & Tiếng Việt: Tiếp / Tiếp tục / Đăng nhập)
                                            for submit_sel in [
                                                'button[type="submit"]',
                                                'button[data-e2e="login-button"]',
                                                'button:text-is("Tiếp")',
                                                'button:has-text("Tiếp")',
                                                'button:has-text("Tiếp tục")',
                                                'button:has-text("Đăng nhập")',
                                                'button:has-text("Log in")',
                                                'button:has-text("Next")',
                                                'button:has-text("Continue")',
                                                'div[role="button"]:has-text("Tiếp")',
                                                '[class*="Button"]:has-text("Tiếp")',
                                                '[class*="Button"]:has-text("Log in")',
                                                '[class*="Button"]:has-text("Next")'
                                            ]:
                                                try:
                                                    s_btn = target_tab.locator(submit_sel).first
                                                    if s_btn.count() > 0 and s_btn.is_visible(timeout=200):
                                                        s_btn.click(timeout=1500, force=True)
                                                        break
                                                except Exception:
                                                    pass

                                            self.background_log_signal.emit("🚀 [TikTok] Đã gửi mật khẩu xác minh, đang chờ phê duyệt đăng nhập...")
                                            has_filled_pass = True
                                            qr_pw_stuck_sec = 0
                                            target_tab.wait_for_timeout(2500)
                                            continue
                                        else:
                                            self.background_log_signal.emit("⚠️ [TikTok] Phát hiện ô nhập mật khẩu nhưng chuỗi tài khoản chưa có mật khẩu để điền tự động.")
                                    elif is_pass_visible and has_filled_pass:
                                        qr_pw_stuck_sec = locals().get("qr_pw_stuck_sec", 0) + 1
                                        if qr_pw_stuck_sec == 6:
                                            class _QrSig:
                                                def __init__(self, fn): self.emit = fn
                                            self.background_log_signal.emit("🤖 [AI Tự động] Thấy màn hình mật khẩu vẫn đứng yên -> Đang gọi Gemini xử lý...")
                                            diagnose_and_assist_tiktok_sync(target_tab, "Xác minh mật khẩu QR bị kẹt", _QrSig(self.background_log_signal.emit), password=account_password)

                                    # 3. Kiểm tra màn hình "Verify it’s really you" và click chọn mục 'Password'
                                    clicked_pw_option = False
                                    # 3.1 Thử bằng Playwright locator đa dạng
                                    for pw_sel in [
                                        '[data-e2e="channel-item"]:has-text("Password")',
                                        '[data-e2e="channel-item"]:has-text("Mật khẩu")',
                                        'div[role="link"]:has-text("Password")',
                                        'div[role="button"]:has-text("Password")',
                                        '[class*="DivBoxContainer"]:has-text("Password")',
                                        'div:text-is("Password")',
                                        'p:text-is("Password")',
                                        'span:text-is("Password")',
                                        'button:has-text("Use password")',
                                        'button:has-text("Enter password")',
                                        'a:has-text("Use password")'
                                    ]:
                                        try:
                                            pw_cand = target_tab.locator(pw_sel).first
                                            if pw_cand.count() > 0 and pw_cand.is_visible(timeout=200):
                                                self.background_log_signal.emit("📲 [TikTok] Phát hiện mục xác minh 'Password' -> Đang tự động click chọn...")
                                                pw_cand.scroll_into_view_if_needed(timeout=500)
                                                pw_cand.click(timeout=1000, force=True)
                                                clicked_pw_option = True
                                                target_tab.wait_for_timeout(1000)
                                                break
                                        except Exception:
                                            pass

                                    # 3.2 Bổ trợ bằng evaluate JS (vượt qua các trường hợp CSS position:fixed)
                                    if not clicked_pw_option and not is_pass_visible:
                                        js_click_res = target_tab.evaluate('''() => {
                                            const items = Array.from(document.querySelectorAll('[data-e2e="channel-item"], [class*="DivBoxContainer"], div[role="link"], div[role="button"], button, a, div, span'));
                                            for (const el of items) {
                                                const txt = (el.innerText || el.textContent || '').trim();
                                                const isPass = (
                                                    txt === 'Password' ||
                                                    txt === 'Mật khẩu' ||
                                                    txt.toLowerCase() === 'use password' ||
                                                    txt.toLowerCase() === 'enter password' ||
                                                    txt.toLowerCase() === 'log in with password'
                                                );
                                                if (isPass) {
                                                    const rect = el.getBoundingClientRect();
                                                    if (rect.width > 0 && rect.height > 0) {
                                                        ['pointerdown', 'mousedown', 'pointerup', 'mouseup', 'click'].forEach(evt => {
                                                            try { el.dispatchEvent(new MouseEvent(evt, { bubbles: true, cancelable: true, view: window })); } catch(e) {}
                                                        });
                                                        try { el.click(); } catch(e) {}
                                                        return { clicked: true, text: txt };
                                                    }
                                                }
                                            }
                                            return { clicked: false };
                                        }''')
                                        if isinstance(js_click_res, dict) and js_click_res.get('clicked'):
                                            self.background_log_signal.emit(f"📲 [TikTok] Đã chọn phương thức xác minh '{js_click_res.get('text')}' qua JavaScript!")
                                            clicked_pw_option = True
                                            target_tab.wait_for_timeout(1000)

                                    # 4. Kiểm tra trạng thái đăng nhập qua evaluate
                                    status_verify = target_tab.evaluate('''() => {
                                        if (document.querySelector('a[data-e2e="nav-profile"], div[data-e2e="profile-icon"], img[class*="ImgAvatar"], a[href*="/@"]')) {
                                            return { state: 'logged_in' };
                                        }
                                        const mask = document.querySelector('[class*="DivCodeMask"], [data-e2e="qr-code"]');
                                        if (mask && (mask.innerText || mask.textContent || '').toLowerCase().includes('scanned')) {
                                            return { state: 'qr_scanned' };
                                        }
                                        return { state: 'waiting' };
                                    }''')

                                    st = status_verify.get('state') if isinstance(status_verify, dict) else 'waiting'
                                    if st == 'logged_in':
                                        self.background_log_signal.emit(f"🎉 [TikTok] ĐÃ ĐĂNG NHẬP THÀNH CÔNG (sau {scan_sec}s)!")
                                        already_logged_in = True
                                        break
                                    elif st == 'qr_scanned':
                                        if scan_sec % 5 == 0:
                                            self.background_log_signal.emit("📱 [TikTok] Đã quét QR trên điện thoại -> Đang chờ xác minh...")
                                    elif not clicked_pw_option and not is_pass_visible:
                                        if scan_sec % 10 == 0:
                                            self.background_log_signal.emit(f"⏳ [TikTok] Đang chờ quét QR / xác minh ({scan_sec}/120s)...")
                                except Exception:
                                    pass

                                target_tab.wait_for_timeout(1000)
                        elif already_logged_in:
                            self.background_log_signal.emit("ℹ️ [TikTok] Tài khoản đã đăng nhập sẵn, không cần quét mã QR.")
                        else:
                            dismiss_tiktok_popups(target_tab, self.background_log_signal)
                            self.background_log_signal.emit("⚠️ [TikTok] Hết thời gian chờ (90s) nhưng chưa thấy mã QR. Bạn có thể kiểm tra trực tiếp trên trình duyệt.")

                        # 6. Tắt tiếng video lần cuối để tuyệt đối yên tĩnh
                        try:
                            target_tab.evaluate("window.__mute_tiktok && window.__mute_tiktok()")
                            target_tab.keyboard.press("m")
                        except Exception:
                            pass
                        self.background_log_signal.emit("🔇 [TikTok] Đã tắt tiếng hoàn toàn (Mute site).")

                        # 7. TỰ ĐỘNG CHẠY TIẾN TRÌNH ĐỔI TÊN NICK / AVATAR NẾU NGƯỜI DÙNG CÓ BẬT TÙY CHỌN
                        if already_logged_in:
                            do_nick = self.cb_change_nickname.isChecked()
                            do_avatar = self.cb_change_avatar.isChecked()
                            if do_nick or do_avatar:
                                self.background_log_signal.emit("🚀 [Tự động] Đã đăng nhập TikTok thành công -> Tự động chuyển sang Đổi Tên Nick & Avatar sau 2s...")
                                if self.wait_if_paused_or_stopped(2):
                                    return
                                self.trigger_change_name_avatar_signal.emit()
                            else:
                                self.background_log_signal.emit("ℹ️ [TikTok] Đã đăng nhập TikTok thành công (Tùy chọn Đổi tên/Avatar đang tắt).")
                                self.background_log_signal.emit("🛑 [TikTok] Đang đóng trình duyệt Chrome...")
                                try:
                                    browser.close()
                                    self.background_log_signal.emit("🛑 [TikTok] Đã đóng Chrome thành công!")
                                except Exception as close_err:
                                    self.background_log_signal.emit(f"⚠️ [TikTok] Lỗi khi đóng Chrome: {close_err}")

                                if target and target.get("id"):
                                    try:
                                        base_api = api_url.rstrip('/')
                                        requests.get(f"{base_api}/profiles/close/{target['id']}", timeout=5)
                                        requests.get(f"{base_api}/api/v3/profiles/close/{target['id']}", timeout=5)
                                    except Exception:
                                        pass

                                self.background_log_signal.emit("🌐 [VPN] Đang tự động ngắt kết nối ExpressVPN...")
                                try:
                                    cmd_path = r'cd /d "C:\Program Files\ExpressVPN" && .\expressvpnctl'
                                    subprocess.run(f'{cmd_path} disconnect', shell=True, capture_output=True, timeout=15)
                                    self.background_log_signal.emit("✅ [VPN] Đã tự động ngắt kết nối ExpressVPN thành công!")
                                    self._cleanup_stale_virtual_vpn_adapters()
                                except Exception as vpn_err:
                                    self.background_log_signal.emit(f"⚠️ [VPN] Không thể ngắt kết nối ExpressVPN: {vpn_err}")

                                self.background_log_signal.emit("🎉 [Hoàn tất] Đã hoàn thành đăng nhập TikTok thành công!")
            except Exception as mute_err:
                self.background_log_signal.emit(f"⚠️ [TikTok] Ghi chú mute site: {mute_err}")

            # Kết thúc mở profile và tiktok, dừng lại tại đây, KHÔNG tự động đổi tên/avatar
            # Chỉ khi người dùng bấm nút [Đổi Tên + Avatar] thì mới chạy tiến trình đổi!
        except Exception as e:
            self.background_log_signal.emit(f"❌ [GPM] {str(e)}")

    def on_vpn_gpm_finished(self):
        self.vpn_gpm_running = False
        self.btn_play_vpn_gpm.setEnabled(True)
        self.btn_auto_az.setEnabled(True)
        self.btn_gpm_email_login.setEnabled(True)

    def _resolve_account_oauth2(self, hotmail_email, raw_acc):
        """Tìm chuỗi OAuth2 (outh2, client_id) từ ô Kết quả -> results.txt -> chuỗi tài khoản gốc."""
        candidates = []
        res_txt = self.result_output.text().strip()
        if res_txt and (not hotmail_email or hotmail_email.lower() in res_txt.lower()):
            candidates.append(res_txt)
        if hotmail_email:
            saved_res = find_result_by_email(hotmail_email)
            if saved_res:
                candidates.append(saved_res)
        if raw_acc:
            candidates.append(raw_acc)
        for cand in candidates:
            outh2, client_id = parse_oauth2_and_client_id(cand)
            if outh2 and client_id:
                return outh2, client_id, cand
        return None, None, None

    def start_gpm_email_otp_only(self, *args):
        """Chạy riêng Bước 2->4: VPN US -> Mở GPM Chrome -> Đăng nhập TikTok bằng Email + MK + OTP Hotmail + AI báo lỗi."""
        profile_name = self.gpm_profile_input.text().strip()
        api_url = self.gpm_api_input.text().strip()
        if not profile_name:
            self.log_output.append("⚠️ Vui lòng nhập tên profile GPM (ví dụ PK-117-1).")
            return
        if not api_url or not api_url.startswith(("http://", "https://")):
            self.log_output.append("⚠️ Vui lòng kiểm tra địa chỉ GPM Local API (http://127.0.0.1:.../api/v3).")
            return
        if self.vpn_gpm_running:
            self.log_output.append("⚠️ Tiến trình VPN + GPM đang chạy!")
            return

        raw_acc = self.get_current_raw_account()
        tiktok_user, tiktok_pass, hotmail_email, _ = extract_tiktok_and_hotmail_creds(raw_acc)
        if not hotmail_email or not tiktok_pass:
            self.log_output.append("⚠️ Không nhận diện được Email Hotmail hoặc Mật khẩu đăng nhập TikTok từ tài khoản đang chọn!")
            return

        outh2, client_id, matched_str = self._resolve_account_oauth2(hotmail_email, raw_acc)
        oauth_recovery_str = f"dummy|dummy|{outh2}|{client_id}" if (outh2 and client_id) else None
        if matched_str and not self.result_output.text().strip():
            self.result_output.setText(matched_str)

        if not oauth_recovery_str:
            self.log_output.append(
                f"⚠️ Chưa tìm thấy OAuth2 của '{hotmail_email}' (nếu TikTok hỏi OTP sẽ không tự lấy được). "
                "Mẹo: Bấm '⚡ AUTO A→Z' nếu muốn lấy OAuth2 trước!"
            )

        self.global_stop_event.clear()
        self.global_pause_event.set()
        self.btn_pause.setText("TẠM DỪNG")
        self.btn_pause.setStyleSheet("padding: 10px; background-color: #ff9800; color: white; font-weight: bold; border-radius: 4px;")
        self.vpn_gpm_running = True
        self.btn_play_vpn_gpm.setEnabled(False)
        self.btn_auto_az.setEnabled(False)
        self.btn_gpm_email_login.setEnabled(False)

        self.log_output.append(
            f"🔑 [Login GPM Email+OTP] Bắt đầu cho: {hotmail_email} (User: {tiktok_user or 'auto'} | MK TikTok: {tiktok_pass}) -> Profile GPM: {profile_name}"
        )
        self.connect_vpn_us_background(
            profile_name,
            api_url,
            account_password=tiktok_pass,
            login_mode="email_otp",
            tiktok_email=hotmail_email,
            oauth_recovery_str=oauth_recovery_str
        )

    def copy_link_and_vpn(self):
        """Bước 1 đổi VPN, bước 2 xác nhận, bước 3 mở GPM và TikTok."""
        profile_name = self.gpm_profile_input.text().strip()
        api_url = self.gpm_api_input.text().strip()
        if not profile_name:
            self.log_output.append("⚠️ Vui lòng nhập tên profile GPM, ví dụ SA-75-1.")
            return
        if not api_url:
            self.log_output.append("⚠️ Vui lòng nhập địa chỉ GPM Local API.")
            return
        if not api_url.startswith(("http://", "https://")):
            self.log_output.append("⚠️ GPM Local API phải bắt đầu bằng http:// hoặc https://.")
            return
        if self.vpn_gpm_running:
            self.log_output.append("⚠️ Quy trình VPN+GPM đang chạy.")
            return

        # Tự động nhận diện mật khẩu hotmail từ ô acc_input hoặc result_output
        acc_text = self.get_current_raw_account() or self.result_output.text().strip()
        _, account_password, _ = extract_email_and_password(acc_text)

        self.global_stop_event.clear()
        self.global_pause_event.set()
        self.btn_pause.setText("TẠM DỪNG")
        self.btn_pause.setStyleSheet("padding: 10px; background-color: #ff9800; color: white; font-weight: bold; border-radius: 4px;")
        self.vpn_gpm_running = True
        self.btn_play_vpn_gpm.setEnabled(False)
        self.log_output.append(
            f"🚀 [Bước 1] Bắt đầu VPN+GPM với profile: {profile_name} | API: {api_url}"
        )
        if account_password:
            self.log_output.append(f"🔑 [Nhận diện mật khẩu] Sẵn sàng tự động điền mật khẩu '{account_password}' khi xác minh TikTok.")
        self.connect_vpn_us_background(profile_name, api_url, account_password=account_password)

    def trigger_change_name_avatar(self, *args):
        """Kích hoạt đổi Tên Nick và Avatar trên Profile GPM đang mở hoặc mở mới."""
        try:
            profile_name = self.gpm_profile_input.text().strip()
            api_url = self.gpm_api_input.text().strip()
            if not profile_name:
                self.log_output.append("⚠️ Vui lòng nhập tên profile GPM, ví dụ SA-75-1.")
                return
            if not api_url:
                self.log_output.append("⚠️ Vui lòng nhập địa chỉ GPM Local API.")
                return
            if not api_url.startswith(("http://", "https://")):
                self.log_output.append("⚠️ GPM Local API phải bắt đầu bằng http:// hoặc https://.")
                return

            do_nick = self.cb_change_nickname.isChecked()
            do_avatar = self.cb_change_avatar.isChecked()

            if not do_nick and not do_avatar:
                self.log_output.append("⚠️ Cả 2 tùy chọn 'Đổi tên nick' và 'Đổi Avatar' đều đang tắt. Hãy tích chọn ít nhất 1 mục!")
                return

            chosen_nick = get_random_nickname() if do_nick else None
            chosen_username = generate_username_from_nickname(chosen_nick) if chosen_nick else None
            chosen_avatar = get_random_avatar() if do_avatar else None
            _, _, cur_account_email, _ = extract_tiktok_and_hotmail_creds(self.get_current_raw_account())

            if do_nick and not chosen_nick and do_avatar and not chosen_avatar:
                self.log_output.append("⚠️ File nicknames.txt và thư mục avatars/ đều trống!")
                return

            self.log_output.append(f"🚀 [Bấm Đổi Tên + Avatar + Username] Profile: {profile_name}...")
            if do_nick:
                if chosen_nick:
                    self.log_output.append(f"🎯 [TikTok] Tên nick ngẫu nhiên: '{chosen_nick}' | Username dự kiến: '{chosen_username}'")
                else:
                    self.log_output.append("ℹ️ [TikTok] File nicknames.txt trống, không đổi tên.")

            if do_avatar:
                if chosen_avatar:
                    self.log_output.append(f"🖼️ [TikTok] Ảnh avatar ngẫu nhiên: '{os.path.basename(chosen_avatar)}'")
                else:
                    self.log_output.append("ℹ️ [TikTok] Thư mục avatars/ trống, không đổi avatar.")

            def run_change():
                nonlocal api_url
                try:
                    if not is_gpm_running():
                        self.background_log_signal.emit("⚠️ Phát hiện GPMLogin chưa mở -> Đang tự động mở và giải License...")
                        new_api = auto_detect_or_launch_gpm(log_func=self.background_log_signal.emit)
                        if new_api:
                            api_url = new_api
                            self.gpm_api_detected_signal.emit(new_api)

                    api = api_url.rstrip('/')
                    self.background_log_signal.emit(f"🧭 [GPM] Đang kiểm tra profile: {profile_name}...")
                    
                    # Tìm profile
                    target = find_gpm_profile(api, profile_name)
                    if not target:
                        self.background_log_signal.emit(f"❌ [GPM] Không tìm thấy profile: {profile_name}")
                        return

                    # Mở profile nếu chưa mở để lấy remote_debugging_address
                    self.background_log_signal.emit(f"🚀 [GPM] Đang kết nối tới profile {profile_name}...")
                    if target and target.get("profile_path"):
                        set_gpm_profile_mute_site(target.get("profile_path"))
                    start_res = requests.get(
                        f"{api}/profiles/start/{target['id']}",
                        params={"win_pos": "10,10", "win_size": "480,760"},
                        timeout=30
                    )
                    start_res.raise_for_status()
                    start_payload = start_res.json()
                    if not start_payload.get("success"):
                        raise RuntimeError(start_payload.get("message", "GPM từ chối mở profile"))

                    remote_address = (start_payload.get("data") or {}).get("remote_debugging_address")
                    if not remote_address:
                        raise RuntimeError("GPM không trả về remote_debugging_address")

                    if not remote_address.startswith(("http://", "https://")):
                        remote_address = f"http://{remote_address}"

                    self.run_tiktok_profile_update(
                        remote_address, chosen_nick, chosen_avatar,
                        profile_id=target.get('id'), api_url=api,
                        account_email=cur_account_email, chosen_username=chosen_username
                    )
                except Exception as ex:
                    self.background_log_signal.emit(f"❌ [Đổi Tên+Avatar] Lỗi: {str(ex)}")

            threading.Thread(target=run_change, daemon=True).start()
        except Exception as err:
            self.log_output.append(f"❌ [Lỗi giao diện]: {str(err)}")

    def _compute_next_gpm_profile(self, current, max_slot=None):
        """Tính tên profile GPM kế tiếp theo số nhảy (ví dụ max_slot=3: PK-127-1 -> PK-127-2 -> PK-127-3 -> PK-128-1)."""
        match = re.fullmatch(r"(.+)-(\d+)-(\d+)", (current or "").strip())
        if not match:
            return None
        prefix, group_text, slot_text = match.groups()
        group_number = int(group_text)
        slot_number = int(slot_text)
        limit = max(1, int(max_slot if max_slot is not None else self.gpm_max_slot_spin.value()))
        if slot_number < limit:
            return f"{prefix}-{group_text}-{slot_number + 1}"
        next_group = str(group_number + 1).zfill(len(group_text))
        return f"{prefix}-{next_group}-1"

    def bind_accounts_to_gpm_profiles(self):
        """Nạp danh sách tài khoản và định danh sẵn từng user/email gắn với đúng số Profile GPM theo số nhảy."""
        start_profile = self.gpm_profile_input.text().strip()
        if not re.fullmatch(r"(.+)-(\d+)-(\d+)", start_profile):
            self.log_output.append("⚠️ Vui lòng nhập Profile GPM mở đầu đúng định dạng (ví dụ: PK-127-1) trước khi bấm Nạp!")
            return
        accounts = load_target_accounts()
        if not accounts:
            self.log_output.append("⚠️ Danh sách tài khoản (target_accounts.txt) đang trống!")
            return

        max_slot = int(self.gpm_max_slot_spin.value())
        new_map = {}
        cur_prof = start_profile
        preview_lines = []

        for idx, acc in enumerate(accounts):
            clean_acc = clean_account_string(acc)
            tk_user, _, em, _ = extract_tiktok_and_hotmail_creds(clean_acc)
            if em:
                new_map[em.lower()] = cur_prof
            if tk_user:
                new_map[tk_user.lower()] = cur_prof
            label = tk_user or em or f"TK #{idx+1}"
            if idx < 5 or idx >= len(accounts) - 2:
                preview_lines.append(f"  • {label} ({em or ''}) → {cur_prof}")
            elif idx == 5:
                preview_lines.append("  • ...")
            cur_prof = self._compute_next_gpm_profile(cur_prof, max_slot=max_slot) or cur_prof

        self.account_gpm_map = new_map
        cur_raw = self.get_current_raw_account()
        self.refresh_acc_combo(select_account=cur_raw, prefer_first_if_missing=True)
        if cur_raw:
            self._sync_gpm_for_account(cur_raw)
        self.save_settings_from_gui()

        self.log_output.append(
            f"🔗 [Nạp & Gán GPM] Đã định danh {len(accounts)} tài khoản từ '{start_profile}' (Số nhảy: {max_slot}):\n"
            + "\n".join(preview_lines)
        )

    def advance_gpm_profile(self):
        """Tăng số profile GPM theo ô Số nhảy đã lưu (mặc định lần đầu 5, chỉnh xong lưu vĩnh viễn)."""
        current = self.gpm_profile_input.text().strip()
        if not current:
            return
        max_slot = int(self.gpm_max_slot_spin.value())
        next_profile = self._compute_next_gpm_profile(current, max_slot=max_slot)
        if not next_profile:
            self.log_output.append(
                f"⚠️ Không tăng profile '{current}': cần định dạng như SA-75-1."
            )
            return
        self.gpm_profile_input.setText(next_profile)
        self.log_output.append(f"🔁 Profile kế tiếp (nhảy {max_slot}): {current} → {next_profile}")


    def start_auto_az_process(self):
        """Quy trình liền mạch A->Z: Bước 1 Lấy OAuth2 & đóng Chrome phụ -> Bước 2 VPN US + GPM -> Bước 3 Login TikTok Email+MK+OTP + AI."""
        target_acc = self.get_current_raw_account()
        if not target_acc:
            self.log_output.append("⚠️ Vui lòng chọn tài khoản trước khi chạy AUTO A→Z!")
            return
        if not self.gpm_profile_input.text().strip():
            self.log_output.append("⚠️ Vui lòng nhập tên profile GPM (ví dụ PK-117-1) trước khi chạy AUTO A→Z!")
            return

        tiktok_user, tiktok_pass, email, hotmail_pass = extract_tiktok_and_hotmail_creds(target_acc)
        if not email or not hotmail_pass:
            self.log_output.append(f"⚠️ Không tìm thấy Email Hotmail hoặc mật khẩu hợp lệ từ chuỗi tài khoản!")
            return

        # Kiểm tra nhanh xem OAuth2 của nick này đã có và còn sống không
        outh2, client_id, matched_str = self._resolve_account_oauth2(email, target_acc)
        if outh2 and client_id:
            self.log_output.append(f"🔍 [AUTO A→Z] Đang kiểm tra nhanh mã OAuth2 có sẵn của {email}...")
            QApplication.processEvents()
            live_token = get_graph_access_token_quick(f"dummy|dummy|{outh2}|{client_id}")
            if live_token:
                if matched_str:
                    self.result_output.setText(matched_str)
                self.log_output.append(f"✅ [AUTO A→Z] OAuth2 của {email} đang sống tốt! Bỏ qua Bước 1, chuyển thẳng sang Bước 2 (VPN US + GPM TikTok Email+OTP)...")
                self.start_gpm_email_otp_only()
                return
            else:
                self.log_output.append(f"ℹ️ [AUTO A→Z] Mã OAuth2 cũ của {email} đã hết hạn -> Chạy Bước 1 để lấy lại OAuth2 mới...")

        recovery_list = self.get_recovery_list()
        if not recovery_list:
            self.log_output.append("⚠️ Vui lòng thêm ít nhất một email khôi phục để lấy OAuth2 ở Bước 1!")
            return

        self.global_stop_event.clear()
        self.global_pause_event.set()
        self._pending_auto_az_gpm = True
        self.btn_pause.setText("TẠM DỪNG")
        self.btn_pause.setStyleSheet("padding: 10px; background-color: #ff9800; color: white; font-weight: bold; border-radius: 4px;")
        self.btn_start.setEnabled(False)
        self.btn_auto_az.setEnabled(False)
        self.btn_gpm_email_login.setEnabled(False)
        self.result_output.clear()

        self.worker = AutomationWorker(target_acc, recovery_list, close_after_oauth=True)
        self.worker.log_signal.connect(self.update_log)
        self.worker.result_signal.connect(self.show_result)
        self.worker.recovery_changed_signal.connect(self.on_recovery_email_changed)
        self.worker.finished_signal.connect(self._on_auto_az_oauth_finished)
        self.worker.start()

        self.log_output.append(
            f"⚡ [AUTO A→Z - Bước 1] Đang lấy OAuth2 cho {email} (xong sẽ tự đóng trình duyệt phụ & nối tiếp sang GPM Chrome)..."
        )

    def _on_auto_az_oauth_finished(self):
        self.btn_start.setEnabled(True)
        was_pending = self._pending_auto_az_gpm
        self._pending_auto_az_gpm = False
        if not was_pending or self.global_stop_event.is_set():
            self.btn_auto_az.setEnabled(True)
            self.btn_gpm_email_login.setEnabled(True)
            return

        res_txt = self.result_output.text().strip()
        outh2, client_id = parse_oauth2_and_client_id(res_txt)
        if outh2 and client_id:
            self.log_output.append("✅ [AUTO A→Z - Bước 1 Hoàn tất] Đã lấy xong OAuth2 & đóng trình duyệt phụ! Chuyển sang Bước 2 (VPN US + GPM TikTok Email+OTP)...")
            QTimer.singleShot(800, self.start_gpm_email_otp_only)
        else:
            self.btn_auto_az.setEnabled(True)
            self.btn_gpm_email_login.setEnabled(True)
            self.log_output.append("❌ [AUTO A→Z] Bước 1 chưa lấy được OAuth2 nên tạm dừng, chưa mở GPM.")

    def start_process(self):
        target_acc = self.get_current_raw_account()
        recovery_list = self.get_recovery_list()

        if not target_acc:
            self.log_output.append("⚠️ Vui lòng nhập hoặc chọn tài khoản cần lấy OAuth2!")
            return

        email, password, _ = extract_email_and_password(target_acc)
        if not email:
            self.log_output.append("⚠️ Chuỗi tài khoản cần chứa email hợp lệ (có dấu hiệu @ và .com)!")
            return
            
        if not password:
            self.log_output.append(f"⚠️ Không tìm thấy mật khẩu email ở phía sau email '{email}'!")
            return

        if not recovery_list:
            self.log_output.append("⚠️ Vui lòng nhập hoặc thêm ít nhất một email khôi phục dạng tk|mk|outh2|clientId!")
            return

        self.global_stop_event.clear()
        self.global_pause_event.set()
        self.btn_pause.setText("TẠM DỪNG")
        self.btn_pause.setStyleSheet("padding: 10px; background-color: #ff9800; color: white; font-weight: bold; border-radius: 4px;")
        self.btn_start.setEnabled(False)
        self.result_output.clear()
        
        self.worker = AutomationWorker(target_acc, recovery_list)
        self.worker.log_signal.connect(self.update_log)
        self.worker.result_signal.connect(self.show_result)
        self.worker.recovery_changed_signal.connect(self.on_recovery_email_changed)
        self.worker.finished_signal.connect(lambda: self.btn_start.setEnabled(True))
        self.worker.start()
        
        self.log_output.append(f"🚀 Đã bấm PLAY -> Nhận diện Email: {email} | Danh sách Khôi phục: {len(recovery_list)} mail | Trình duyệt đang khởi động...")

    def toggle_pause(self):
        if not self.is_any_task_running():
            self.log_output.append("⚠️ Tiến trình chưa chạy để có thể tạm dừng!")
            return
            
        if self.btn_pause.text() == "TẠM DỪNG":
            self.global_pause_event.clear()
            if self.worker and self.worker.isRunning():
                self.worker.pause()
            if self.otp_auto_timer and self.otp_auto_timer.isActive():
                self.otp_auto_timer.stop()
                self.log_output.append("⏸️ [Tự động] Đã tạm dừng bộ đếm 3s trước khi mở GPM.")
            self.btn_pause.setText("TIẾP TỤC")
            self.btn_pause.setStyleSheet("padding: 10px; background-color: #2196f3; color: white; font-weight: bold; border-radius: 4px;")
            self.log_output.append("⏸️ Đã TẠM DỪNG tiến trình hiện tại!")
        else:
            self.global_pause_event.set()
            if self.worker and self.worker.isRunning():
                self.worker.resume()
            self.btn_pause.setText("TẠM DỪNG")
            self.btn_pause.setStyleSheet("padding: 10px; background-color: #ff9800; color: white; font-weight: bold; border-radius: 4px;")
            self.log_output.append("▶️ Đã TIẾP TỤC chạy lại tiến trình!")

    def stop_process(self):
        # 1. Kích hoạt cờ dừng toàn cục và mở khóa pause để mọi luồng đang đợi thoát ngay lập tức
        self.global_stop_event.set()
        self.global_pause_event.set()

        # 2. Hủy đếm giờ tự động chạy VPN+GPM nếu đang đếm
        if self.otp_auto_timer and self.otp_auto_timer.isActive():
            self.otp_auto_timer.stop()
            self.log_output.append("⏹️ [Tự động] Đã hủy đếm giờ tự động chạy VPN+GPM do đã bấm STOP.")

        # 3. Dừng luồng AutomationWorker (PLAY) sạch sẽ để Playwright đóng Chrome
        if self.worker and self.worker.isRunning():
            self.worker.stop()
            if not self.worker.wait(1500):
                self.worker.terminate()
            self.log_output.append("🛑 Đã bấm STOP, đã tắt tiến trình PLAY và đóng trình duyệt!")

        # 4. Dừng các luồng chạy nền khác (VPN+GPM, OTP, TikTok)
        if self.vpn_gpm_running:
            self.vpn_gpm_running = False
            self.btn_play_vpn_gpm.setEnabled(True)
            self.log_output.append("🛑 Đã dừng tiến trình VPN + GPM!")

        if self.otp_running:
            self.otp_running = False
            self.log_output.append("🛑 Đã dừng tiến trình quét OTP!")

        if self.tiktok_update_running:
            self.tiktok_update_running = False
            self.log_output.append("🛑 Đã dừng tiến trình Đổi Tên + Avatar!")

        # 5. Đóng profile GPM đang mở (nếu có) ở luồng nền tránh lag UI
        if self.active_gpm_profile:
            api_url, pid = self.active_gpm_profile
            self.active_gpm_profile = None
            def _close_gpm():
                try:
                    requests.get(f"{api_url}/profiles/close/{pid}", timeout=5)
                except Exception:
                    pass
            threading.Thread(target=_close_gpm, daemon=True).start()
            self.log_output.append("🛑 [GPM] Đang đóng trình duyệt profile GPM...")

        # 5b. Đóng và lọc xóa sạch toàn bộ profile GPM tạm của Outlook (OUTLOOK_TMP_* / _tmp_hm_*) khi bấm STOP
        gpm_api_cur = (self.gpm_api_input.text().strip() or "http://127.0.0.1:13600/api/v3") if hasattr(self, "gpm_api_input") else "http://127.0.0.1:13600/api/v3"
        threading.Thread(
            target=lambda: _cleanup_all_outlook_tmp_gpm(gpm_api_cur, self.background_log_signal.emit),
            daemon=True
        ).start()

        # 6. Khôi phục trạng thái nút bấm
        self._pending_auto_az_gpm = False
        self._auto_advance_after_profile_update = False
        self.btn_start.setEnabled(True)
        self.btn_play_vpn_gpm.setEnabled(True)
        self.btn_auto_az.setEnabled(True)
        self.btn_gpm_email_login.setEnabled(True)
        self.btn_pause.setText("TẠM DỪNG")
        self.btn_pause.setStyleSheet("padding: 10px; background-color: #ff9800; color: white; font-weight: bold; border-radius: 4px;")
        
        # 7. Tự động ngắt kết nối ExpressVPN + dọn card ảo sau khi dùng xong ở luồng nền khi bấm Stop
        def _disconnect_vpn():
            try:
                cmd_path = r'cd /d "C:\Program Files\ExpressVPN" && .\expressvpnctl'
                subprocess.run(f'{cmd_path} disconnect', shell=True, capture_output=True, timeout=15)
                self.background_log_signal.emit("🌐 [VPN] Đã tự động ngắt kết nối (Disconnect ExpressVPN).")
                self._cleanup_stale_virtual_vpn_adapters()
            except Exception as e:
                self.background_log_signal.emit(f"⚠️ [VPN] Không thể ngắt VPN tự động: {str(e)}")
        threading.Thread(target=_disconnect_vpn, daemon=True).start()

        # Tự động chuyển sang tài khoản tiếp theo trong danh sách và profile GPM tương ứng khi bấm STOP
        if not self.advance_target_account():
            self.advance_gpm_profile()

    def copy_result(self):
        text_to_copy = self.result_output.text().strip()
        if text_to_copy:
            clipboard = QApplication.clipboard()
            clipboard.setText(text_to_copy)
            self.log_output.append("📋 Đã copy kết quả vào bộ nhớ tạm thành công!")
        else:
            self.log_output.append("⚠️ Chưa có kết quả để copy!")

    def copy_account_only(self):
        acc_text = self.get_current_raw_account()
        tiktok_user, _, _, _ = extract_tiktok_and_hotmail_creds(acc_text)
        if tiktok_user:
            QApplication.clipboard().setText(tiktok_user)
            self.log_output.append(f"📋 Đã copy Tài khoản (User): {tiktok_user}")
        else:
            self.log_output.append("⚠️ Không tìm thấy tên tài khoản (user...) để copy!")

    def copy_email_only(self):
        acc_text = self.get_current_raw_account()
        _, _, email, _ = extract_tiktok_and_hotmail_creds(acc_text)
        if email:
            QApplication.clipboard().setText(email)
            self.log_output.append(f"📋 Đã copy Email: {email}")
        else:
            self.log_output.append("⚠️ Không tìm thấy địa chỉ Email hợp lệ để copy!")

    def copy_password_only(self):
        acc_text = self.get_current_raw_account()
        _, tiktok_pass, _, hotmail_pass = extract_tiktok_and_hotmail_creds(acc_text)
        pw = tiktok_pass or hotmail_pass
        if pw:
            QApplication.clipboard().setText(pw)
            self.log_output.append(f"📋 Đã copy Mật khẩu: {pw}")
        else:
            self.log_output.append("⚠️ Không tìm thấy mật khẩu để copy!")

    def on_otp_received(self, otp):
        """Nhận kết quả OTP từ luồng ngầm và copy vào clipboard an toàn trên main thread"""
        self.otp_running = False
        if self.global_stop_event.is_set():
            return
        if otp:
            QApplication.clipboard().setText(otp)
            self.log_output.append(f"🎯 ĐÃ COPY MÃ OTP VÀO BỘ NHỚ TẠM: {otp}")
            if self._auto_gpm_after_otp:
                # Đếm 3s tự động chạy VPN+GPM
                self.log_output.append("⏳ [OTP + GPM] Đã lấy OTP thành công -> Đang đếm 3s để tự động khởi chạy VPN+GPM...")
                if not self.otp_auto_timer:
                    self.otp_auto_timer = QTimer(self)
                    self.otp_auto_timer.setSingleShot(True)
                    self.otp_auto_timer.timeout.connect(self.auto_start_vpn_gpm_after_otp)
                self.otp_auto_timer.stop()
                self.otp_auto_timer.start(3000)
            else:
                self.log_output.append("✅ [Chỉ lấy OTP] Đã lấy và copy OTP xong (không tự động mở GPM/VPN).")
        else:
            self.log_output.append("❌ Không tìm thấy mã OTP nào từ tài khoản này!")

    def auto_start_vpn_gpm_after_otp(self):
        """Tự động kích hoạt VPN+GPM sau 3s khi nhận OTP thành công"""
        if self.global_stop_event.is_set():
            return
        if self.vpn_gpm_running:
            self.log_output.append("ℹ️ [Tự động] Quy trình VPN+GPM hiện đang chạy sẵn.")
            return
        self.log_output.append("🚀 [Tự động] Hết 3s -> Bắt đầu tự động kích hoạt Play VPN+GPM...")
        self.copy_link_and_vpn()

    def fetch_and_copy_otp(self, auto_gpm=False):
        """Quét và lấy mã OTP qua API ngầm trong luồng riêng, không làm đơ/lag giao diện (GUI)"""
        # 1. Thử lấy từ ô kết quả trước
        result_acc = self.result_output.text().strip()
        
        # 2. Nếu ô kết quả trống, tự động tìm kiếm kết quả của tài khoản đang chọn từ results.txt
        target_acc = self.get_current_raw_account()
        em_target, _, _ = extract_email_and_password(target_acc)
        
        if not result_acc and em_target:
            saved_res = find_result_by_email(em_target)
            if saved_res:
                result_acc = saved_res
                self.result_output.setText(saved_res)
                self.log_output.append(f"🔍 [Lịch sử] Đã tự động nạp kết quả OAuth2 của {em_target} để lấy OTP!")

        # 3. Dự phòng nếu vẫn chưa có thì thử lấy chính chuỗi đang có trong ô tài khoản
        if not result_acc:
            result_acc = target_acc
        
        outh2, client_id = parse_oauth2_and_client_id(result_acc)
        if not outh2:
            self.log_output.append("⚠️ Chưa có thông tin OAuth2 hợp lệ để lấy OTP! Vui lòng chọn tài khoản đã hoàn thành hoặc có mã OAuth2.")
            return

        self.global_stop_event.clear()
        self.global_pause_event.set()
        self._auto_gpm_after_otp = bool(auto_gpm)
        self.otp_running = True
        self.btn_pause.setText("TẠM DỪNG")
        self.btn_pause.setStyleSheet("padding: 10px; background-color: #ff9800; color: white; font-weight: bold; border-radius: 4px;")

        mode_label = "OTP + GPM" if self._auto_gpm_after_otp else "Chỉ lấy OTP"
        target_recovery_str = f"dummy|dummy|{outh2}|{client_id}"
        self.log_output.append(f"🚀 [{mode_label}] Đang khởi chạy luồng quét OTP ngầm...")
        
        def run_otp_worker():
            class ThreadSignal:
                def __init__(self, emit_fn):
                    self.emit_fn = emit_fn
                def emit(self, msg):
                    self.emit_fn(msg)

            sig = ThreadSignal(self.background_log_signal.emit)
            try:
                otp = get_outlook_otp_via_api(
                    target_recovery_str, sig,
                    stop_event=self.global_stop_event,
                    pause_event=self.global_pause_event
                )
                self.otp_received_signal.emit(otp or "")
            except Exception as e:
                self.background_log_signal.emit(f"❌ Lỗi trong luồng lấy OTP: {str(e)}")
                self.otp_received_signal.emit("")
            finally:
                self.otp_running = False

        threading.Thread(target=run_otp_worker, daemon=True).start()

    def update_log(self, message):
        self.log_output.append(message)
        self.log_output.moveCursor(QTextCursor.MoveOperation.End)

    def show_result(self, result_str):
        self.result_output.setText(result_str)
        save_account_result(result_str)
        self.log_output.append("💾 Đã lưu kết quả mới vào file results.txt")
        current_acc = clean_account_string(self.acc_input.text().strip())
        if current_acc:
            accs = load_target_accounts()
            clean_accs = [clean_account_string(a) for a in accs]
            if current_acc not in clean_accs:
                accs.append(current_acc)
                save_target_accounts(accs)
        self.refresh_acc_combo(select_account=current_acc)

    def manual_check_update(self):
        self.btn_update.setEnabled(False)
        self.log_output.append("🔄 Đang kiểm tra cập nhật từ GitHub...")
        QApplication.processEvents()
        has_updated = check_auto_update(silent=False, parent_widget=self)
        if not has_updated:
            self.btn_update.setEnabled(True)

    def _update_gemini_btn_style(self):
        if getattr(self, "gemini_watch_enabled", False):
            self.btn_gemini_cli.setText("👁️ Gemini: ĐANG THEO DÕI")
            self.btn_gemini_cli.setStyleSheet("padding: 10px; background-color: #00695c; color: #ffeb3b; border-radius: 4px; font-weight: bold;")
        else:
            self.btn_gemini_cli.setText("🤖 Gemini CLI")
            self.btn_gemini_cli.setStyleSheet("padding: 10px; background-color: #4a148c; color: white; border-radius: 4px; font-weight: bold;")

    def _capture_tiktok_html_for_gemini(self, page, stage_name, reason="", run_ai=True):
        """Chụp HTML thật của form/popup TikTok đang mở, lưu vào gemini_watch_trace.json và gọi Gemini theo dõi phân tích."""
        trace_path = os.path.join(APP_DIR, "gemini_watch_trace.json")
        snap = None
        try:
            snap = page.evaluate("""() => {
                const dlg = document.querySelector('div[data-e2e="edit-profile-popup"], div[aria-label="Edit profile"], form, div[role="dialog"]');
                const rawHtml = (dlg ? dlg.outerHTML : (document.body ? document.body.innerHTML : '')).slice(0, 4500);
                const inputs = Array.from(document.querySelectorAll('input, button')).slice(0, 35).map(e => ({
                    tag: e.tagName.toLowerCase(),
                    type: e.getAttribute('type') || '',
                    id: e.id || '',
                    e2e: e.getAttribute('data-e2e') || '',
                    placeholder: e.getAttribute('placeholder') || '',
                    disabled: !!e.disabled,
                    text: (e.innerText || e.value || '').trim().slice(0, 60)
                }));
                return {
                    url: location.href.slice(0, 200),
                    title: document.title || '',
                    visible_text: (document.body ? document.body.innerText : '').trim().slice(0, 1200),
                    inputs_buttons: inputs,
                    html_snippet: rawHtml
                };
            }""")
            record = {
                "time": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                "stage": stage_name,
                "reason": reason,
                "snapshot": snap,
            }
            with open(trace_path, "w", encoding="utf-8") as f:
                json.dump(record, f, ensure_ascii=False, indent=2)
            self.background_log_signal.emit(f"👁️ [Gemini Theo Dõi] Đã chụp HTML thật tại bước '{stage_name}' -> lưu vào gemini_watch_trace.json")
        except Exception as e:
            self.background_log_signal.emit(f"⚠️ [Gemini Theo Dõi] Không chụp được HTML: {str(e)[:80]}")

        if run_ai and page:
            class _WSig:
                def __init__(self, fn): self.emit = fn
            wsig = _WSig(self.background_log_signal.emit)
            res = diagnose_and_assist_tiktok_sync(page, f"Theo dõi: {stage_name} ({reason})", wsig)
            if self.gemini_auto_patch_on_fail and res and res.get("action") in ("error", "wait"):
                self.background_log_signal.emit("🛠️ [Gemini Auto-Patch] Đang tự động gửi HTML thật vừa chụp cho Antigravity CLI vá code...")
                self.trigger_gemini_self_patch(user_note=f"Tự vá lỗi từ Watch Mode tại '{stage_name}': {reason}")

    def toggle_record_user_session(self):
        """Ghi lại toàn bộ thao tác tay của người dùng trên GPM Chrome (URL, click, paste, API response) để Gemini học đúng 100%."""
        if self.user_record_running:
            self.user_record_running = False
            self.log_output.append("🛑 [Theo Dõi Làm Tay] Đang dừng ghi phiên thao tác của bạn...")
            return

        profile_name = self.gpm_profile_input.text().strip()
        api_url = (self.gpm_api_input.text().strip() or "http://127.0.0.1:13600/api/v3").rstrip("/")
        self.user_record_running = True
        self.global_stop_event.clear()
        self.log_output.append(
            f"🎥 [Theo Dõi Làm Tay] Đang gắn bộ ghi vào GPM ({profile_name or 'đang mở'})...\n"
            "👉 Bạn hãy tự tay mở TikTok / đăng nhập / đổi thông tin như bình thường. Tool KHÔNG tự bấm gì cả! Khi xong bấm STOP (hoặc bấm lại nút này)."
        )

        def _run_rec():
            trace_path = os.path.join(APP_DIR, "gemini_user_session_trace.json")
            events = []
            try:
                t_api, t_pid = (self.active_gpm_profile[0].rstrip("/"), self.active_gpm_profile[1]) if self.active_gpm_profile else (api_url, None)
                if not t_pid and profile_name:
                    p_obj = find_gpm_profile(t_api, profile_name)
                    if p_obj:
                        t_pid = p_obj.get("id")
                if not t_pid:
                    self.background_log_signal.emit("⚠️ [Theo Dõi Làm Tay] Chưa tìm thấy profile GPM nào. Hãy nhập đúng Profile GPM!")
                    return

                sr = requests.get(f"{t_api}/profiles/start/{t_pid}", timeout=15).json()
                raddr = (sr.get("data") or {}).get("remote_debugging_address")
                if not raddr:
                    self.background_log_signal.emit("⚠️ [Theo Dõi Làm Tay] GPM không trả về cổng CDP.")
                    return
                if not raddr.startswith(("http://", "https://")):
                    raddr = f"http://{raddr}"

                patch_playwright_driver()
                from playwright.sync_api import sync_playwright
                with sync_playwright() as p:
                    br = p.chromium.connect_over_cdp(raddr, timeout=6000)
                    if not br.contexts:
                        return
                    ctx = br.contexts[0]
                    pgs = [pg for pg in ctx.pages if not pg.is_closed() and "chrome-extension://" not in pg.url.lower()]
                    tab = next((pg for pg in pgs if "tiktok.com" in pg.url.lower()), pgs[0] if pgs else ctx.new_page())

                    def _log_ev(kind, detail):
                        ev = {"t": round(time.time(), 2), "kind": kind, "detail": detail}
                        events.append(ev)
                        if kind in ("nav", "api", "action"):
                            self.background_log_signal.emit(f"🎥 [{kind.upper()}] {str(detail)[:140]}")

                    def _on_resp(resp):
                        try:
                            u = resp.url or ""
                            if "/passport/" in u or "login" in u.lower() or "update_user_info" in u.lower():
                                body_txt = ""
                                try:
                                    body_txt = resp.text()[:300]
                                except Exception:
                                    pass
                                _log_ev("api", f"{resp.status} {u.split('?')[0]} -> {body_txt}")
                        except Exception:
                            pass

                    tab.on("response", _on_resp)
                    tab.on("framenavigated", lambda fr: _log_ev("nav", fr.url) if fr == tab.main_frame else None)
                    try:
                        tab.expose_function("__gyRecordEvent", lambda kind, info: _log_ev("action", f"{kind}: {info}"))
                        tab.add_init_script("""
                            window.addEventListener('click', (e) => {
                                try { window.__gyRecordEvent('click', (e.target.tagName||'') + ' ' + (e.target.getAttribute('data-e2e')||e.target.placeholder||e.target.innerText||'').slice(0,40)); } catch(_){}
                            }, true);
                            window.addEventListener('paste', (e) => {
                                try { window.__gyRecordEvent('paste', (e.target.tagName||'') + ' ' + (e.target.placeholder||e.target.name||'')); } catch(_){}
                            }, true);
                        """)
                    except Exception:
                        pass

                    self.background_log_signal.emit("✅ [Theo Dõi Làm Tay] Đã sẵn sàng ghi! Mời bạn thao tác trên GPM Chrome...")
                    while self.user_record_running and not self.global_stop_event.is_set():
                        try:
                            tab.wait_for_timeout(500)
                        except Exception:
                            break
            except Exception as ex:
                self.background_log_signal.emit(f"⚠️ [Theo Dõi Làm Tay] Lỗi: {str(ex)[:120]}")
            finally:
                self.user_record_running = False
                try:
                    with open(trace_path, "w", encoding="utf-8") as f:
                        json.dump(events, f, ensure_ascii=False, indent=2)
                    self.background_log_signal.emit(f"💾 [Theo Dõi Làm Tay] Đã lưu {len(events)} bước thao tác vào gemini_user_session_trace.json!")
                except Exception:
                    pass

        threading.Thread(target=_run_rec, daemon=True).start()

    def trigger_emergency_gemini_assist(self):
        """Kết nối ngay vào Chrome GPM đang mở, cho Gemini/Antigravity đọc DOM và bấm qua hoặc báo lỗi trang đang kẹt."""
        profile_name = self.gpm_profile_input.text().strip()
        api_url = (self.gpm_api_input.text().strip() or "http://127.0.0.1:13600/api/v3").rstrip("/")
        raw_acc = self.get_current_raw_account()
        _, tiktok_pass, email, hotmail_pass = extract_tiktok_and_hotmail_creds(raw_acc)
        pw = tiktok_pass or hotmail_pass

        self.log_output.append(f"🚨 [Gemini Khẩn Cấp] Đang kết nối vào GPM ({profile_name or 'đang mở'}) để xử lý màn hình hiện tại...")

        def _run_emergency():
            class _Sig:
                def __init__(self, fn): self.emit = fn
            sig = _Sig(self.background_log_signal.emit)
            try:
                target_api = api_url
                target_pid = None
                if self.active_gpm_profile:
                    target_api, target_pid = self.active_gpm_profile
                    target_api = target_api.rstrip("/")
                elif profile_name:
                    prof = find_gpm_profile(target_api, profile_name)
                    if prof:
                        target_pid = prof.get("id")

                if not target_pid:
                    sig.emit("⚠️ [Gemini Khẩn Cấp] Chưa xác định được Profile GPM đang mở. Hãy kiểm tra tên Profile GPM!")
                    return

                start_res = requests.get(f"{target_api}/profiles/start/{target_pid}", timeout=15)
                payload = start_res.json()
                remote_addr = (payload.get("data") or {}).get("remote_debugging_address")
                if not remote_addr:
                    sig.emit(f"⚠️ [Gemini Khẩn Cấp] GPM không trả về cổng CDP: {payload.get('message', '')}")
                    return
                if not remote_addr.startswith(("http://", "https://")):
                    remote_addr = f"http://{remote_addr}"

                patch_playwright_driver()
                from playwright.sync_api import sync_playwright
                with sync_playwright() as p:
                    browser = p.chromium.connect_over_cdp(remote_addr, timeout=6000)
                    if not browser.contexts:
                        sig.emit("⚠️ [Gemini Khẩn Cấp] Không tìm thấy tab trình duyệt trên GPM.")
                        return
                    pages = [pg for pg in browser.contexts[0].pages if not pg.is_closed() and "chrome-extension://" not in pg.url.lower()]
                    target_tab = next((pg for pg in pages if "tiktok.com" in pg.url.lower()), pages[0] if pages else None)
                    if not target_tab:
                        sig.emit("⚠️ [Gemini Khẩn Cấp] Không tìm thấy tab TikTok/Web nào đang mở.")
                        return
                    sig.emit(f"🔍 [Gemini Khẩn Cấp] Đang đọc giao diện tại: {target_tab.url}")
                    res = diagnose_and_assist_tiktok_sync(target_tab, "Xử lý khẩn cấp theo yêu cầu người dùng", sig, email=email, password=pw)
                    if not res:
                        sig.emit("❌ [Gemini Khẩn Cấp] AI không trả về hướng dẫn xử lý.")
                    elif res.get("action") == "acted":
                        sig.emit(f"✅ [Gemini Khẩn Cấp] Đã tự động xử lý xong! ({res.get('diagnosis', '')})")
                    else:
                        sig.emit(f"ℹ️ [Gemini Khẩn Cấp] Kết luận: {res.get('diagnosis', '')}")
            except Exception as ex:
                sig.emit(f"❌ [Gemini Khẩn Cấp] Lỗi thực thi: {str(ex)[:150]}")

        threading.Thread(target=_run_emergency, daemon=True).start()

    def trigger_gemini_self_patch(self, user_note=""):
        """Gọi Antigravity CLI (agy.exe) tự đọc Log + DOM GPM đang mở, sửa code logacc.py, compile test và đẩy bản update lên GitHub."""
        agy_bin = find_agy_cli_executable()
        if not agy_bin:
            self.log_output.append("⚠️ [Gemini Tự Sửa Code] Không tìm thấy agy.exe trên máy!")
            return

        repo_dir = None
        for cand in [APP_DIR, os.path.dirname(APP_DIR), os.getcwd(), r"E:\Outh2 hotmail"]:
            if cand and os.path.isfile(os.path.join(cand, "logacc.py")) and os.path.isdir(os.path.join(cand, ".git")):
                repo_dir = os.path.abspath(cand)
                break
        if not repo_dir:
            self.log_output.append("⚠️ [Gemini Tự Sửa Code] Không tìm thấy thư mục mã nguồn Git chứa logacc.py!")
            return

        recent_logs = "\n".join(self.log_output.toPlainText().splitlines()[-30:])
        profile_name = self.gpm_profile_input.text().strip()
        api_url = (self.gpm_api_input.text().strip() or "http://127.0.0.1:13600/api/v3").rstrip("/")
        active_prof = self.active_gpm_profile

        self.log_output.append(f"🛠️ [Gemini Tự Sửa Code] Đang khởi động Antigravity CLI để phân tích lỗi & tự vá bản mới tại {repo_dir}...")

        def _run_patch():
            sig = self.background_log_signal
            dom_summary = "(Không có trình duyệt GPM đang mở)"
            try:
                target_api, target_pid = (active_prof[0].rstrip("/"), active_prof[1]) if active_prof else (api_url, None)
                if not target_pid and profile_name:
                    p_obj = find_gpm_profile(target_api, profile_name)
                    if p_obj:
                        target_pid = p_obj.get("id")
                if target_pid:
                    sr = requests.get(f"{target_api}/profiles/start/{target_pid}", timeout=8).json()
                    raddr = (sr.get("data") or {}).get("remote_debugging_address")
                    if raddr:
                        if not raddr.startswith(("http://", "https://")):
                            raddr = f"http://{raddr}"
                        patch_playwright_driver()
                        from playwright.sync_api import sync_playwright
                        with sync_playwright() as p:
                            br = p.chromium.connect_over_cdp(raddr, timeout=4000)
                            if br.contexts:
                                pgs = [pg for pg in br.contexts[0].pages if not pg.is_closed() and "chrome-extension://" not in pg.url.lower()]
                                tab = next((pg for pg in pgs if "tiktok.com" in pg.url.lower()), pgs[0] if pgs else None)
                                if tab:
                                    snap = tab.evaluate("""() => ({
                                        url: location.href.slice(0, 180),
                                        title: document.title || '',
                                        text: (document.body ? document.body.innerText : '').trim().slice(0, 900),
                                        buttons: Array.from(document.querySelectorAll('button, input, [role="button"]')).slice(0, 20).map(e => ({
                                            tag: e.tagName, type: e.type || '', text: (e.innerText || e.value || e.placeholder || '').trim().slice(0, 50)
                                        }))
                                    })""")
                                    dom_summary = json.dumps(snap, ensure_ascii=False)
            except Exception:
                pass

            prompt = (
                f"Bạn đang bảo trì file `logacc.py` trong thư mục `{repo_dir}` (phiên bản hiện tại `{APP_VERSION}`).\n"
                f"Yêu cầu sửa lỗi từ người dùng: {user_note.strip() or '(Tự phân tích từ Log và DOM bên dưới)'}\n\n"
                f"=== 30 DÒNG LOG GẦN NHẤT ===\n{recent_logs}\n\n"
                f"=== TRẠNG THÁI TAB GPM ĐANG MỞ ===\n{dom_summary}\n\n"
                "Hãy thực hiện ĐÚNG các bước sau:\n"
                "1. Tìm đúng chỗ bị lỗi hoặc thiếu selector/logic trong `logacc.py` và sửa thật gọn, chính xác.\n"
                "2. Tăng `APP_VERSION` trong `logacc.py` lên 1 bậc (ví dụ 1.4.6 -> 1.4.7).\n"
                "3. Chạy `python -m py_compile logacc.py` để kiểm tra cú pháp; nếu lỗi phải sửa hoặc `git checkout -- logacc.py`.\n"
                "4. Copy `logacc.py` đè sang `log_acc.py` và `dist\\logacc_engine.py`, rồi chạy:\n"
                "   `git add logacc.py log_acc.py && git commit -m \"AI auto-fix: <mô tả ngắn>\" && git push origin main`\n"
                "5. Trả lời ngắn gọn bằng tiếng Việt những gì đã sửa và phiên bản mới."
            )

            try:
                sig.emit("⏳ [Gemini Tự Sửa Code] AI đang đọc code, sửa lỗi và push bản mới (có thể mất 30–120s)...")
                cmd = [
                    agy_bin, "-p", prompt,
                    "--mode", "auto",
                    "--dangerously-skip-permissions",
                    "--disable-slash-commands",
                    "--print-timeout", "240s",
                ]
                res = subprocess.run(
                    cmd, cwd=repo_dir, capture_output=True, text=True,
                    encoding="utf-8", errors="replace", timeout=250
                )
                out_txt = (res.stdout or res.stderr or "").strip()
                if res.returncode == 0 and out_txt:
                    tail = "\n".join(out_txt.splitlines()[-8:])
                    sig.emit(f"✅ [Gemini Tự Sửa Code HOÀN TẤT]:\n{tail}")
                    sig.emit("🔄 Hãy bấm nút '🔄 CẬP NHẬT' trên tool để nạp ngay bản mới vừa được vá!")
                else:
                    sig.emit(f"⚠️ [Gemini Tự Sửa Code] Kết thúc (code={res.returncode}): {out_txt[-300:]}")
            except Exception as ex:
                sig.emit(f"❌ [Gemini Tự Sửa Code] Lỗi: {str(ex)[:150]}")

        threading.Thread(target=_run_patch, daemon=True).start()

    def open_gemini_cli_login(self):
        """Hiển thị cấu hình AI Fallback (Antigravity CLI agy.exe tự động hoặc nhập Gemini API Key)."""
        installed, logged_in, detail = check_gemini_cli_auth_status()
        rules_count = len(load_gemini_learned_rules())
        current_key = get_saved_gemini_api_key()
        agy_bin = find_agy_cli_executable()

        self.log_output.append(f"🤖 [AI Fallback] {detail} | Số luật HTML đã tự học: {rules_count}")

        dlg = QDialog(self)
        dlg.setWindowTitle("Cấu hình AI Bộ Não Dự Phòng (Antigravity / Gemini)")
        dlg.setMinimumWidth(520)
        dlg.setStyleSheet("""
            QDialog { background-color: #1e1e1e; color: #ffffff; }
            QLabel { color: #e0e0e0; font-size: 10pt; }
            QLineEdit { background-color: #2d2d2d; color: #fff; border: 1px solid #555; padding: 7px; border-radius: 4px; }
        """)
        lay = QVBoxLayout(dlg)

        status_color = "#81c784" if logged_in else "#ffb74d"
        lbl_status = QLabel(
            f"<b style='color:{status_color};'>Trạng thái: {detail}</b><br>"
            f"📚 Số luật HTML mới đã tự học: <b>{rules_count}</b><br><br>"
            "• <b>Chế độ 1 (Tự động - Miễn phí):</b> Dùng thẳng <b>Antigravity CLI (agy.exe)</b> đã đăng nhập sẵn trên máy bạn (không cần đăng nhập Gemini CLI cũ nữa vì Google đã chuyển cá nhân sang Antigravity).<br>"
            "• <b>Chế độ 2 (Tùy chọn - Siêu tốc ~1s / chạy VPS):</b> Dán <b>Gemini API Key</b> miễn phí từ <i>aistudio.google.com/apikey</i> vào ô dưới đây:"
        )
        lbl_status.setWordWrap(True)
        lay.addWidget(lbl_status)

        key_input = QLineEdit(current_key)
        key_input.setPlaceholderText("AIzaSy... (Để trống sẽ tự động dùng Antigravity CLI agy.exe)")
        lay.addWidget(key_input)

        cb_watch = QCheckBox("👁️ Bật Gemini Theo Dõi Lượt Chạy (Tự chụp HTML thật & chẩn đoán khi kẹt/lỗi)")
        cb_watch.setChecked(bool(self.gemini_watch_enabled))
        cb_watch.setStyleSheet("color: #80cbc4; font-weight: bold; margin-top: 4px;")
        lay.addWidget(cb_watch)

        cb_auto_patch = QCheckBox("🛠️ Tự động sửa code & đẩy bản mới lên GitHub nếu gặp lỗi HTML/Selector")
        cb_auto_patch.setChecked(bool(self.gemini_auto_patch_on_fail))
        cb_auto_patch.setStyleSheet("color: #ffcc80; font-weight: bold;")
        lay.addWidget(cb_auto_patch)

        btn_emergency = QPushButton("🚨 GỌI GEMINI KHẨN CẤP (Xử lý trang GPM đang bị kẹt ngay)")
        btn_emergency.setStyleSheet("padding: 11px 14px; background-color: #d32f2f; color: white; font-weight: bold; border-radius: 4px; font-size: 10.5pt;")
        lay.addWidget(btn_emergency)

        btn_snap_html = QPushButton("📸 Chụp HTML GPM Hiện Tại Cho Gemini Kiểm Tra")
        btn_snap_html.setStyleSheet("padding: 9px 14px; background-color: #00796b; color: white; font-weight: bold; border-radius: 4px;")
        lay.addWidget(btn_snap_html)

        btn_record_user = QPushButton("🎥 Theo Dõi Tôi Làm Tay (Ghi lại từng bước bạn đăng nhập & đổi thông tin)")
        btn_record_user.setStyleSheet("padding: 10px 14px; background-color: #1565c0; color: white; font-weight: bold; border-radius: 4px;")
        lay.addWidget(btn_record_user)

        fix_note_input = QLineEdit()
        fix_note_input.setPlaceholderText("Mô tả lỗi để AI tự sửa code & update (có thể để trống để AI tự đọc Log + GPM)")
        lay.addWidget(fix_note_input)

        btn_self_patch = QPushButton("🛠️ GEMINI TỰ SỬA CODE & ĐẨY BẢN UPDATE MỚI (Auto-Fix + Push GitHub)")
        btn_self_patch.setStyleSheet("padding: 10px 14px; background-color: #ef6c00; color: white; font-weight: bold; border-radius: 4px;")
        lay.addWidget(btn_self_patch)

        btn_row = QHBoxLayout()
        btn_save = QPushButton("💾 Lưu Cấu Hình")
        btn_save.setStyleSheet("padding: 8px 14px; background-color: #2e7d32; color: white; font-weight: bold; border-radius: 4px;")

        btn_test = QPushButton("⚡ Test AI Ngay")
        btn_test.setStyleSheet("padding: 8px 14px; background-color: #0288d1; color: white; font-weight: bold; border-radius: 4px;")

        btn_open_agy = QPushButton("🖥️ Mở AGY CLI")
        btn_open_agy.setStyleSheet("padding: 8px 14px; background-color: #4a148c; color: white; font-weight: bold; border-radius: 4px;")

        def _apply_watch_cfg():
            self.gemini_watch_enabled = cb_watch.isChecked()
            self.gemini_auto_patch_on_fail = cb_auto_patch.isChecked()
            self._update_gemini_btn_style()
            cfg = load_gui_config()
            cfg["gemini_api_key"] = key_input.text().strip()
            cfg["gemini_watch_enabled"] = self.gemini_watch_enabled
            cfg["gemini_auto_patch_on_fail"] = self.gemini_auto_patch_on_fail
            save_gui_config(cfg)

        def _emergency():
            _apply_watch_cfg()
            dlg.accept()
            self.trigger_emergency_gemini_assist()

        def _snap_html():
            _apply_watch_cfg()
            dlg.accept()
            self.log_output.append("📸 [Gemini Theo Dõi] Đang kết nối GPM Chrome để chụp HTML thật...")
            def _run_snap():
                try:
                    t_api = (self.gpm_api_input.text().strip() or "http://127.0.0.1:13600/api/v3").rstrip("/")
                    t_pid = self.active_gpm_profile[1] if self.active_gpm_profile else None
                    if not t_pid and self.gpm_profile_input.text().strip():
                        p_obj = find_gpm_profile(t_api, self.gpm_profile_input.text().strip())
                        if p_obj:
                            t_pid = p_obj.get("id")
                    if not t_pid:
                        self.background_log_signal.emit("⚠️ Chưa tìm thấy profile GPM đang mở để chụp HTML.")
                        return
                    sr = requests.get(f"{t_api}/profiles/start/{t_pid}", timeout=10).json()
                    raddr = (sr.get("data") or {}).get("remote_debugging_address")
                    if not raddr:
                        self.background_log_signal.emit("⚠️ GPM không trả về cổng CDP.")
                        return
                    if not raddr.startswith(("http://", "https://")):
                        raddr = f"http://{raddr}"
                    patch_playwright_driver()
                    from playwright.sync_api import sync_playwright
                    with sync_playwright() as p:
                        br = p.chromium.connect_over_cdp(raddr, timeout=5000)
                        pgs = [pg for pg in br.contexts[0].pages if not pg.is_closed() and "chrome-extension://" not in pg.url.lower()] if br.contexts else []
                        tab = next((pg for pg in pgs if "tiktok.com" in pg.url.lower()), pgs[0] if pgs else None)
                        if tab:
                            self._capture_tiktok_html_for_gemini(tab, "Chụp thủ công theo yêu cầu", "Kiểm tra HTML thực tế", run_ai=True)
                except Exception as ex:
                    self.background_log_signal.emit(f"⚠️ Lỗi chụp HTML: {str(ex)[:100]}")
            threading.Thread(target=_run_snap, daemon=True).start()

        def _self_patch():
            _apply_watch_cfg()
            note = fix_note_input.text().strip()
            dlg.accept()
            self.trigger_gemini_self_patch(user_note=note)

        def _record_user():
            _apply_watch_cfg()
            dlg.accept()
            self.toggle_record_user_session()

        btn_emergency.clicked.connect(_emergency)
        btn_snap_html.clicked.connect(_snap_html)
        btn_record_user.clicked.connect(_record_user)
        btn_self_patch.clicked.connect(_self_patch)

        def _save():
            _apply_watch_cfg()
            _, _, new_detail = check_gemini_cli_auth_status()
            st_watch = "ĐANG BẬT THEO DÕI" if self.gemini_watch_enabled else "Tắt"
            self.log_output.append(f"💾 [AI Fallback] Đã lưu cấu hình! ({new_detail} | Theo dõi: {st_watch})")
            dlg.accept()

        def _test():
            cfg = load_gui_config()
            cfg["gemini_api_key"] = key_input.text().strip()
            save_gui_config(cfg)
            self.log_output.append("🧪 [AI Fallback] Đang gửi thử 1 DOM giả lập để kiểm tra phản hồi AI...")
            def _run_test():
                class _Sig:
                    def __init__(self, fn): self.emit = fn
                dummy_dom = {"url": "https://account.live.com/Consent", "title": "Let this app access your info?", "visible_text": "Accept permissions", "elements": [{"tag": "button", "selector": "button[data-testid=\"appConsentPrimaryButton\"]", "text": "Accept"}]}
                res = call_gemini_cli_sync("Test kết nối AI", dummy_dom, _Sig(self.background_log_signal.emit))
                if res:
                    self.background_log_signal.emit(f"✅ [Test AI THÀNH CÔNG] Phản hồi: {json.dumps(res, ensure_ascii=False)}")
                else:
                    self.background_log_signal.emit("❌ [Test AI] Không nhận được phản hồi hợp lệ.")
            threading.Thread(target=_run_test, daemon=True).start()
            dlg.accept()

        def _open_cli():
            target_cli = agy_bin or find_gemini_cli_executable()
            if not target_cli:
                self.log_output.append("⚠️ Không tìm thấy agy.exe hoặc gemini trên máy.")
                return
            subprocess.Popen(f'start "Antigravity CLI" cmd /k "{target_cli}"', shell=True)

        btn_save.clicked.connect(_save)
        btn_test.clicked.connect(_test)
        btn_open_agy.clicked.connect(_open_cli)

        btn_row.addWidget(btn_save)
        btn_row.addWidget(btn_test)
        btn_row.addWidget(btn_open_agy)
        lay.addLayout(btn_row)
        dlg.exec()

def main():
    # Tự động kiểm tra bản cập nhật mới từ GitHub mỗi lần khởi động tool
    check_auto_update(silent=False)

    is_frozen = getattr(sys, "frozen", False)
    if is_frozen:
        exe_dir = os.path.dirname(os.path.abspath(sys.executable))
        engine_file = os.path.join(exe_dir, "logacc_engine.py")
        if os.path.isfile(engine_file):
            try:
                safe_print("⚡ Đang nạp phiên bản cập nhật mới nhất từ logacc_engine.py...")
                spec = importlib.util.spec_from_file_location("logacc_dynamic", engine_file)
                mod = importlib.util.module_from_spec(spec)
                sys.modules["logacc_dynamic"] = mod
                spec.loader.exec_module(mod)
                if hasattr(mod, "MainWindow"):
                    app = QApplication(sys.argv)
                    window = mod.MainWindow()
                    window.show()
                    sys.exit(app.exec())
            except Exception as e:
                safe_print(f"⚠️ Lỗi nạp engine cập nhật ({e}), chạy phiên bản mặc định...")

    app = QApplication(sys.argv)
    window = MainWindow()
    window.show()
    sys.exit(app.exec())

if __name__ == '__main__':
    main()
