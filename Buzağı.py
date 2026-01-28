import customtkinter as ctk
from tkinter import filedialog, messagebox, ttk
import tkinter
import sqlite3
import pandas as pd
from datetime import datetime, timedelta
import os
import webbrowser
import json
import threading
import urllib.request
import urllib.error
import tempfile
import subprocess
import re
import sys
from PIL import Image, ImageTk

from reportlab.lib.pagesizes import A4
from reportlab.pdfgen import canvas
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import Paragraph
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.enums import TA_JUSTIFY, TA_RIGHT

APP_NAME = "Buzağı Destekleme Kayıt Programı"
APP_VERSION = "v2.0"
SETTINGS_FILE = "app_settings.json"
main_app = None
update_in_progress = False
update_state = None
update_window = None
update_progress_bar = None
update_progress_label = None
update_status_label = None
update_version_label = None

def center_on_screen(win, width=520, height=320):
    try:
        win.update_idletasks()
        target_x = 0
        target_y = 0
        if main_app and main_app.winfo_exists() and main_app.winfo_viewable():
            try:
                parent_x = main_app.winfo_x()
                parent_y = main_app.winfo_y()
                parent_w = main_app.winfo_width()
                parent_h = main_app.winfo_height()
                target_x = parent_x + (parent_w - width) // 2
                target_y = parent_y + (parent_h - height) // 2
            except Exception:
                target_x = 0
                target_y = 0
        if target_x == 0 and target_y == 0:
            screen_w = win.winfo_screenwidth()
            screen_h = win.winfo_screenheight()
            target_x = (screen_w - width) // 2
            target_y = (screen_h - height) // 2
        win.geometry(f"{width}x{height}+{target_x}+{target_y}")
    except Exception:
        pass

def _version_tuple(ver):
    parts = re.findall(r"\d+", str(ver or ""))
    if not parts:
        return (0,)
    return tuple(int(p) for p in parts)

def _is_newer_version(current_ver, new_ver):
    return _version_tuple(new_ver) > _version_tuple(current_ver)

def _format_size(num_bytes):
    try:
        size = float(num_bytes or 0)
    except Exception:
        size = 0.0
    units = ["B", "KB", "MB", "GB"]
    idx = 0
    while size >= 1024 and idx < len(units) - 1:
        size /= 1024
        idx += 1
    return f"{size:.1f} {units[idx]}"

def get_last_auto_update_period():
    try:
        if os.path.exists(SETTINGS_FILE):
            with open(SETTINGS_FILE, "r", encoding="utf-8") as f:
                settings = json.load(f)
                return settings.get("last_auto_update_period")
    except Exception:
        pass
    return None

def set_last_auto_update_period(period):
    try:
        settings = {}
        if os.path.exists(SETTINGS_FILE):
            with open(SETTINGS_FILE, "r", encoding="utf-8") as f:
                settings = json.load(f)
        settings["last_auto_update_period"] = period
        with open(SETTINGS_FILE, "w", encoding="utf-8") as f:
            json.dump(settings, f, indent=2, ensure_ascii=False)
    except Exception:
        pass

def check_auto_update_periodic():
    today = datetime.now()
    month = today.month
    if month not in [1, 7]:
        return
    current_period = f"{today.year}-{month}"
    last_period = get_last_auto_update_period()
    if current_period != last_period:
        guncellemeleri_denetle(silent=True)
        set_last_auto_update_period(current_period)

def _reset_update_state():
    global update_in_progress, update_state, update_window, update_progress_bar, update_progress_label, update_status_label, update_version_label
    update_in_progress = False
    update_state = None
    update_window = None
    update_progress_bar = None
    update_progress_label = None
    update_status_label = None
    update_version_label = None

def _create_update_bat(download_path, target_path, pid):
    bat_path = os.path.join(tempfile.gettempdir(), "buzagi_update.bat")
    bat_content = "\r\n".join([
        "@echo off",
        "chcp 65001 >nul",
        "setlocal",
        f"set \"SRC={download_path}\"",
        f"set \"DST={target_path}\"",
        f"set \"PID={pid}\"",
        ":wait",
        "tasklist /FI \"PID eq %PID%\" | find \"%PID%\" >nul",
        "if not errorlevel 1 (",
        "  timeout /t 1 /nobreak >nul",
        "  goto wait",
        ")",
        "copy /y \"%SRC%\" \"%DST%\" >nul",
        "start \"\" \"%DST%\"",
        "del \"%SRC%\"",
        "del \"%~f0\""
    ])
    with open(bat_path, "w", encoding="utf-8") as f:
        f.write(bat_content)
    return bat_path

def _finalize_update():
    global update_state
    if not update_state or update_state.get("finalizing"):
        return
    update_state["finalizing"] = True
    download_path = update_state.get("path")
    if not download_path or not os.path.exists(download_path):
        messagebox.showerror("Hata", "İndirilen dosya bulunamadı.")
        _reset_update_state()
        return
    target_path = sys.executable
    if target_path.lower().endswith(("python.exe", "pythonw.exe")):
        target_path = os.path.abspath(sys.argv[0])
        if target_path.lower().endswith(".py"):
            messagebox.showwarning("Uyarı", "Kaynak koddan çalıştırırken otomatik güncelleme yapılamaz.\nLütfen manuel olarak güncelleyin.")
            _reset_update_state()
            if update_window:
                update_window.destroy()
            return
    bat_path = _create_update_bat(download_path, target_path, os.getpid())
    try:
        subprocess.Popen(["cmd", "/c", bat_path], creationflags=subprocess.CREATE_NO_WINDOW)
    except Exception:
        subprocess.Popen(["cmd", "/c", bat_path])
    if update_window:
        update_window.destroy()
    if main_app:
        main_app.after(200, main_app.destroy)

def _update_ui_tick():
    global update_state
    if not update_state or not update_window:
        return
    if update_state.get("error"):
        messagebox.showerror("Hata", update_state["error"])
        if update_window:
            update_window.destroy()
        _reset_update_state()
        return
    downloaded = update_state.get("downloaded", 0)
    total = update_state.get("total", 0)
    if total > 0:
        progress = min(downloaded / total, 1.0)
        percent = int(progress * 100)
    else:
        progress = 0.0
        percent = 0
    if update_progress_bar:
        update_progress_bar.set(progress)
    if update_progress_label:
        update_progress_label.configure(text=f"{_format_size(downloaded)} / {_format_size(total)} (%{percent})")
    if update_state.get("done"):
        if update_progress_bar:
            update_progress_bar.set(1)
            update_progress_bar.configure(progress_color="#28a745")
        if update_status_label:
            update_status_label.configure(text="Dosyalar doğrulanıyor, program yeniden başlatılıyor...")
        if main_app:
            main_app.after(2000, _finalize_update)
        return
    if main_app:
        main_app.after(200, _update_ui_tick)

def _download_worker(download_url, new_version):
    global update_state
    try:
        file_name = f"buzagi_update_{new_version}.exe"
        dest_path = os.path.join(tempfile.gettempdir(), file_name)
        req = urllib.request.Request(download_url, headers={"User-Agent": "Buzagi-Updater"})
        with urllib.request.urlopen(req, timeout=30) as response:
            total = response.headers.get("Content-Length")
            update_state["total"] = int(total) if total and str(total).isdigit() else 0
            with open(dest_path, "wb") as f:
                while True:
                    chunk = response.read(1024 * 1024)
                    if not chunk:
                        break
                    f.write(chunk)
                    update_state["downloaded"] += len(chunk)
        update_state["path"] = dest_path
        update_state["done"] = True
    except Exception as e:
        update_state["error"] = f"Güncelleme indirilemedi: {e}"

def _start_download(current_version, new_version, download_url):
    global update_in_progress, update_state, update_window, update_progress_bar, update_progress_label, update_status_label, update_version_label
    update_in_progress = True
    update_state = {"downloaded": 0, "total": 0, "done": False, "error": None, "path": None, "finalizing": False}
    width = 520
    height = 320
    update_window = ctk.CTkToplevel(main_app)
    update_window.title("Güncelleme")
    center_on_screen(update_window, width, height)
    update_window.overrideredirect(True)
    transparent_color = "#FFFFFE"
    update_window.configure(fg_color=transparent_color)
    try:
        update_window.config(background=transparent_color)
        update_window.wm_attributes("-transparentcolor", transparent_color)
    except Exception:
        pass
    update_window.transient(main_app)
    update_window.grab_set()
    update_window.protocol("WM_DELETE_WINDOW", lambda: None)
    try:
        update_window.attributes("-topmost", True)
        update_window.attributes("-topmost", False)
    except Exception:
        pass
    ana_frame = ctk.CTkFrame(update_window, fg_color="#F4F6F8", corner_radius=20, border_width=0)
    ana_frame.pack(fill="both", expand=True)
    title_bar = ctk.CTkFrame(ana_frame, height=40, fg_color="transparent")
    title_bar.pack(fill="x", padx=5, pady=5)
    def start_move(event):
        update_window.x = event.x
        update_window.y = event.y
    def stop_move(event):
        update_window.x = None
        update_window.y = None
    def do_move(event):
        deltax = event.x - update_window.x
        deltay = event.y - update_window.y
        x = update_window.winfo_x() + deltax
        y = update_window.winfo_y() + deltay
        update_window.geometry(f"+{x}+{y}")
    title_bar.bind("<ButtonPress-1>", start_move)
    title_bar.bind("<ButtonRelease-1>", stop_move)
    title_bar.bind("<B1-Motion>", do_move)
    content_frame = ctk.CTkFrame(ana_frame, fg_color="transparent")
    content_frame.pack(fill="both", expand=True, padx=30, pady=(0, 20))
    ctk.CTkLabel(content_frame, text="Güncelleme İndiriliyor", font=ctk.CTkFont(size=18, weight="bold"), text_color="#37474F").pack(pady=(5, 10))
    update_version_label = ctk.CTkLabel(content_frame, text=f"{current_version} → {new_version}", font=ctk.CTkFont(size=14), text_color="#607D8B")
    update_version_label.pack(pady=(0, 15))
    update_progress_bar = ctk.CTkProgressBar(content_frame, width=420, height=20, corner_radius=10, progress_color="#2E7D32")
    update_progress_bar.set(0)
    update_progress_bar.pack(pady=(0, 15))
    update_progress_label = ctk.CTkLabel(content_frame, text="0.0 MB / 0.0 MB (%0)", font=ctk.CTkFont(size=14), text_color="#546E7A")
    update_progress_label.pack(pady=(0, 10))
    update_status_label = ctk.CTkLabel(content_frame, text="İndiriliyor...", font=ctk.CTkFont(size=12), text_color="#90A4AE")
    update_status_label.pack()
    threading.Thread(target=_download_worker, args=(download_url, new_version), daemon=True).start()
    main_app.after(200, _update_ui_tick)

def guncellemeleri_denetle(silent=False):
    global update_in_progress
    if update_in_progress:
        if not silent:
            messagebox.showinfo("Bilgi", "Güncelleme işlemi devam ediyor.")
        return
    def _check_worker():
        try:
            req = urllib.request.Request("https://api.github.com/repos/Vethecim/Stok/releases/latest", headers={"User-Agent": "Buzagi-Updater"})
            with urllib.request.urlopen(req, timeout=20) as response:
                data = json.loads(response.read().decode("utf-8"))
            tag_name = data.get("tag_name") or data.get("name") or ""
            assets = data.get("assets") or []
            download_url = None
            for asset in assets:
                name = str(asset.get("name", "")).lower()
                if name == "buzagi.exe" or name == "buzağı.exe":
                    download_url = asset.get("browser_download_url")
                    break
            if not download_url and assets:
                download_url = assets[0].get("browser_download_url")
            if not download_url:
                if not silent and main_app:
                    main_app.after(0, lambda: messagebox.showerror("Hata", "Güncelleme dosyası bulunamadı."))
                return
            current_version = str(APP_VERSION)
            new_version = str(tag_name).lstrip("vV").strip()
            if _is_newer_version(current_version, new_version):
                if main_app:
                    main_app.after(0, lambda: _start_download(current_version, new_version, download_url))
            else:
                if not silent and main_app:
                    main_app.after(0, lambda: messagebox.showinfo("Bilgi", "Zaten güncel sürümdesiniz."))
        except urllib.error.URLError as e:
            if not silent and main_app:
                main_app.after(0, lambda: messagebox.showerror("Hata", f"Güncelleme denetimi başarısız: {e}"))
        except Exception as e:
            if not silent and main_app:
                main_app.after(0, lambda: messagebox.showerror("Hata", f"Güncelleme denetimi başarısız: {e}"))
    threading.Thread(target=_check_worker, daemon=True).start()

class ToastNotification(ctk.CTkToplevel):
    def __init__(self, master, message, msg_type="success"):
        super().__init__(master)

        self.fade_out_after_id = None
        self.fade_step_after_id = None

        self.overrideredirect(True)
        self.attributes("-topmost", True)
        self.attributes("-alpha", 1.0)

        if msg_type == "success":
            bg_color = "#4CAF50"
        elif msg_type == "error":
            bg_color = "#F44336"
        elif msg_type == "warning":
            bg_color = "#FF9800"
        else:
            bg_color = "#2196F3"

        main_frame = ctk.CTkFrame(self, corner_radius=12, fg_color=bg_color)
        main_frame.pack(padx=1, pady=1)

        label = ctk.CTkLabel(main_frame, text=message, font=ctk.CTkFont(size=14, weight="bold"),
                             text_color="white", wraplength=450)
        label.pack(padx=25, pady=12)

        self.update_idletasks()

        master_x = master.winfo_x()
        master_y = master.winfo_y()
        master_width = master.winfo_width()

        toast_width = self.winfo_width()
        
        x = master_x + (master_width // 2) - (toast_width // 2)
        y = master_y + 30

        self.geometry(f"+{x}+{y}")
        self.lift()

        self.fade_out_after_id = self.after(2500, self.fade_out)
        
        self.protocol("WM_DELETE_WINDOW", self.destroy_toast)


    def fade_out(self, alpha=1.0):
        if alpha > 0:
            alpha -= 0.1
            self.attributes("-alpha", alpha)
            self.fade_step_after_id = self.after(30, lambda: self.fade_out(alpha))
        else:
            self.destroy_toast()

    def destroy_toast(self):
        if self.fade_out_after_id:
            self.after_cancel(self.fade_out_after_id)
            self.fade_out_after_id = None
        if self.fade_step_after_id:
            self.after_cancel(self.fade_step_after_id)
            self.fade_step_after_id = None
        
        self.destroy()


def setup_database():
    conn = sqlite3.connect("destekleme_veritabani.db")
    cursor = conn.cursor()

    cursor.execute("""
        CREATE TABLE IF NOT EXISTS isletme_bilgileri (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            tc_kimlik TEXT NOT NULL,
            isletme_no TEXT NOT NULL,
            ad TEXT,
            soyad TEXT,
            baba_adi TEXT,
            dogum_tarihi TEXT,
            ilce TEXT,
            koy TEXT,
            telefon TEXT,
            UNIQUE(tc_kimlik, isletme_no)
        )
    """)

    cursor.execute("""
        CREATE TABLE IF NOT EXISTS basvuru_kayitlari (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            tc_kimlik_no TEXT,
            ad_soyad TEXT,
            isletme_no TEXT,
            destekleme_yili INTEGER,
            kayit_tarihi TEXT,
            baba_adi TEXT,
            dogum_tarihi TEXT,
            telefon TEXT,
            ilce TEXT,
            koy TEXT,
            egitim_durumu TEXT,
            is_manual INTEGER DEFAULT 0
        )
    """)

    cursor.execute("""
        CREATE TABLE IF NOT EXISTS app_settings (
            setting_key TEXT PRIMARY KEY,
            setting_value TEXT
        )
    """)

    cursor.execute("PRAGMA table_info(basvuru_kayitlari)")
    columns = [info[1] for info in cursor.fetchall()] 
    
    # Check for missing columns and add them if necessary
    if 'baba_adi' not in columns:
        cursor.execute("ALTER TABLE basvuru_kayitlari ADD COLUMN baba_adi TEXT")
    if 'dogum_tarihi' not in columns:
        cursor.execute("ALTER TABLE basvuru_kayitlari ADD COLUMN dogum_tarihi TEXT")
    if 'telefon' not in columns:
        cursor.execute("ALTER TABLE basvuru_kayitlari ADD COLUMN telefon TEXT")
    if 'ilce' not in columns:
        cursor.execute("ALTER TABLE basvuru_kayitlari ADD COLUMN ilce TEXT")
    if 'koy' not in columns:
        cursor.execute("ALTER TABLE basvuru_kayitlari ADD COLUMN koy TEXT")
    if 'egitim_durumu' not in columns:
        cursor.execute("ALTER TABLE basvuru_kayitlari ADD COLUMN egitim_durumu TEXT")
    if 'is_manual' not in columns:
        cursor.execute("ALTER TABLE basvuru_kayitlari ADD COLUMN is_manual INTEGER DEFAULT 0")

    cursor.execute("SELECT setting_value FROM app_settings WHERE setting_key = 'admin_password'")
    if not cursor.fetchone():
        cursor.execute("INSERT INTO app_settings (setting_key, setting_value) VALUES (?, ?)", ("admin_password", "admin"))

    conn.commit()
    conn.close()

class App(ctk.CTk):
    def __init__(self, user_info):
        super().__init__()
        global main_app
        main_app = self
        
        self.protocol("WM_DELETE_WINDOW", self.on_closing)
        
        try:
            self.iconbitmap(r"C:\Users\Vethecim\Desktop\Programlar\Buzağı\LogoB.ico")
        except Exception as e:
            print(f"İkon yüklenirken bir hata oluştu: {e}")
        
        self.perform_logout = False
        self.current_user = user_info
        self.is_admin = False
        self.title(f"{APP_NAME} {APP_VERSION}")
        
        self._after_id = None

        self.last_selected_year = str(datetime.now().year)
        try:
            with open("last_year.txt", "r") as f:
                year = f.read().strip()
                if year:
                    self.last_selected_year = year
        except FileNotFoundError:
            pass

        try:
            with open("config.txt", "r") as f:
                geometry = f.read()
                self.geometry(geometry)
        except (FileNotFoundError, tkinter.TclError):
            self.geometry("1200x750")
            
        self.minsize(1100, 700)

        self.current_isletme_no = None

        self.grid_columnconfigure(1, weight=1)
        self.grid_rowconfigure(0, weight=1)

        self.navigation_frame = ctk.CTkFrame(self, corner_radius=15, fg_color="#2B2D42", border_width=2, border_color="#8D99AE")
        self.navigation_frame.grid(row=0, column=0, sticky="nsew", padx=20, pady=20)
        self.navigation_frame.grid_rowconfigure(7, weight=1) 

        self.navigation_frame_label = ctk.CTkLabel(self.navigation_frame, text=APP_NAME,
                                                   font=ctk.CTkFont(size=15, weight="bold"),
                                                   text_color="#FFFFFF")
        self.navigation_frame_label.grid(row=0, column=0, padx=20, pady=20)

        menu_icons = {
            "Gösterge Paneli": "🏠",
            "Başvuru Kaydı": "📝",
            "Raporlar": "📊",
            "Yıllık Grafikler": "📈",
            "Hakkında": "⚙️"
        }
        
        self.buttons = {}
        menu_items = ["Gösterge Paneli", "Başvuru Kaydı", "Raporlar", "Yıllık Grafikler"]
        menu_items.append("Hakkında")
        
        for i, item in enumerate(menu_items):
            icon = menu_icons.get(item, "")
            button_text = f"{icon}  {item}"
            button = ctk.CTkButton(self.navigation_frame, 
                                   text=button_text,
                                   anchor="w",
                                   font=ctk.CTkFont(size=16),
                                   fg_color="transparent",
                                   text_color="#FFFFFF",
                                   hover_color=("#3a7ebf", "#1f538d"),
                                   command=lambda name=item: self.show_frame(name))
            button.grid(row=i + 1, column=0, padx=20, pady=10, sticky="ew")
            self.buttons[item] = button
        
        self.frames = {}
        for frame_name in menu_items:
            frame = ctk.CTkFrame(self, corner_radius=0, fg_color="transparent")
            self.frames[frame_name] = frame

        self.create_dashboard_page()
        self.create_basvuru_kaydi_page()
        self.create_raporlar_page()
        self.create_yearly_graphics_page()
        self.create_hakkinda_page()

        self.show_frame("Gösterge Paneli")
        self.after(1000, check_auto_update_periodic)

    def on_closing(self):
        if hasattr(self, "_after_id") and self._after_id:
            self.after_cancel(self._after_id)
            
        try:
            with open("config.txt", "w") as f:
                f.write(self.geometry())
        except Exception as e:
            print(f"Pencere boyutu kaydedilirken hata oluştu: {e}")
        self.destroy()

    def show_toast(self, message, msg_type="success"):
        ToastNotification(master=self, message=message, msg_type=msg_type)

    def logout(self):
        self.perform_logout = True
        self.on_closing()

    def show_frame(self, frame_name):
        for name, frame in self.frames.items():
            if name == frame_name:
                frame.grid(row=0, column=1, sticky="nsew", padx=20, pady=20)
                if name in self.buttons:
                    self.buttons[name].configure(fg_color=("#3a7ebf", "#1f538d"), hover_color=("#2a6eaf", "#15487d"))
            else:
                frame.grid_forget()
                if name in self.buttons:
                    self.buttons[name].configure(fg_color="transparent", hover_color=("#3a7ebf", "#1f538d"))

        if frame_name == "Gösterge Paneli": self.load_dashboard_data()
        elif frame_name == "Raporlar": self.load_reports_data()
        elif frame_name == "Yıllık Grafikler": self.load_yearly_data()

    def create_dashboard_page(self):
        frame = self.frames["Gösterge Paneli"]
        frame.grid_rowconfigure(1, weight=1)
        frame.grid_columnconfigure(0, weight=1)
        
        # Ana çerçeve
        main_frame = ctk.CTkFrame(frame, fg_color="transparent")
        main_frame.grid(row=0, column=0, sticky="nsew", padx=20, pady=20)
        main_frame.grid_columnconfigure(0, weight=1)
        main_frame.grid_rowconfigure(0, weight=0)
        main_frame.grid_rowconfigure(1, weight=0)
        main_frame.grid_rowconfigure(2, weight=1)
        
        # Üst kısım - İstatistikler
        stats_frame = ctk.CTkFrame(main_frame, fg_color="transparent")
        stats_frame.grid(row=0, column=0, sticky="ew", padx=0, pady=(0, 20))
        stats_frame.grid_columnconfigure((0, 1, 2, 3), weight=1)
        
        # Yıllar başlık kartı - daraltılmış genişlik
        years_title_frame = ctk.CTkFrame(stats_frame, corner_radius=15, fg_color="#3949AB", border_width=0, width=80)
        years_title_frame.grid(row=0, column=0, rowspan=2, sticky="nsew", padx=(0, 10), pady=0)
        years_title_frame.grid_propagate(False)  # Sabit genişlik için
        
        years_title_label = ctk.CTkLabel(years_title_frame, text="BAŞVURU\nSAYILARI", 
                                      font=ctk.CTkFont(size=20, weight="bold"),
                                      text_color="#FFFFFF")
        years_title_label.pack(expand=True)
        
        # Güncel yıl kartı
        current_year_card = ctk.CTkFrame(stats_frame, corner_radius=15, fg_color="#FF5252", border_width=0)
        current_year_card.grid(row=0, column=1, sticky="nsew", padx=10, pady=(0, 10))
        
        self.current_year_label = ctk.CTkLabel(current_year_card, text="", 
                                             font=ctk.CTkFont(size=20, weight="bold"),
                                             text_color="#FFFFFF")
        self.current_year_label.pack(pady=(15, 0))
        
        self.current_year_count = ctk.CTkLabel(current_year_card, text="", 
                                             font=ctk.CTkFont(size=48, weight="bold"),
                                             text_color="#FFFFFF")
        self.current_year_count.pack(expand=True, pady=(0, 15))
        
        prev_year_card = ctk.CTkFrame(stats_frame, corner_radius=15, fg_color="#424242", border_width=0)
        prev_year_card.grid(row=1, column=1, sticky="nsew", padx=10, pady=(10, 0))
        
        self.prev_year_label = ctk.CTkLabel(prev_year_card, text="", 
                                          font=ctk.CTkFont(size=20, weight="bold"),
                                          text_color="#FFFFFF")
        self.prev_year_label.pack(pady=(15, 0))
        
        self.prev_year_count = ctk.CTkLabel(prev_year_card, text="", 
                                          font=ctk.CTkFont(size=48, weight="bold"),
                                          text_color="#FFFFFF")
        self.prev_year_count.pack(expand=True, pady=(0, 15))
        
        diff_frame = ctk.CTkFrame(stats_frame, corner_radius=15, fg_color="#FFFFFF", border_width=1, border_color="#E0E0E0")
        diff_frame.grid(row=0, column=2, sticky="nsew", padx=10, pady=(0, 10))
        
        diff_title = ctk.CTkLabel(diff_frame, text="GEÇEN SENEYE\nGÖRE FARK", 
                                font=ctk.CTkFont(size=16, weight="bold"),
                                text_color="#202124")
        diff_title.pack(side="left", expand=True, padx=20)
        
        self.diff_value = ctk.CTkLabel(diff_frame, text="", 
                                     font=ctk.CTkFont(size=36, weight="bold"),
                                     text_color="#F44336")
        self.diff_value.pack(side="right", expand=True, padx=20)
        
        completion_frame = ctk.CTkFrame(stats_frame, corner_radius=15, fg_color="#FFFFFF", border_width=1, border_color="#E0E0E0")
        completion_frame.grid(row=1, column=2, sticky="nsew", padx=10, pady=(10, 0))
        
        completion_title = ctk.CTkLabel(completion_frame, text="GEÇEN SENEYE ORANLA\nBAŞVURULARIN\nTAMAMLANMA YÜZDESİ", 
                                     font=ctk.CTkFont(size=16, weight="bold"),
                                     text_color="#202124")
        completion_title.pack(side="left", expand=True, padx=20)
        
        self.completion_percent = ctk.CTkLabel(completion_frame, text="", 
                                             font=ctk.CTkFont(size=36, weight="bold"),
                                             text_color="#4CAF50")
        self.completion_percent.pack(side="right", expand=True, padx=20)
        
        village_title_frame = ctk.CTkFrame(stats_frame, corner_radius=15, fg_color="#1E88E5", border_width=0)  # Mavi ton
        village_title_frame.grid(row=0, column=3, rowspan=2, sticky="nsew", padx=(10, 0), pady=0)
        village_title_frame.grid_columnconfigure(0, weight=1)
        
        # Başlık
        village_title_label = ctk.CTkLabel(village_title_frame, text="GÜNÜN EN ÇOK\nKAYIT YAPILAN KÖYLERİ", 
                                      font=ctk.CTkFont(size=16, weight="bold"),
                                      text_color="#FFFFFF")
        village_title_label.grid(row=0, column=0, sticky="ew", padx=10, pady=(10, 5))
        
        # Köy listesi için scrollable frame
        self.top_villages_frame = ctk.CTkScrollableFrame(village_title_frame, fg_color="transparent", height=100, width=180)
        self.top_villages_frame.grid(row=1, column=0, sticky="nsew", padx=5, pady=(0, 10))
        
        self.top_villages_labels = []
        
        village_header_frame = ctk.CTkFrame(main_frame, corner_radius=15, fg_color="#1E88E5", border_width=0)  # Mavi ton
        village_header_frame.grid(row=1, column=0, sticky="ew", padx=10, pady=(0, 10))
        
        village_header_label = ctk.CTkLabel(village_header_frame, text="KÖY BAŞVURU SAYILARI ve İSTATİSLİĞİ", 
                                      font=ctk.CTkFont(size=20, weight="bold"),
                                      text_color="#FFFFFF")
        village_header_label.pack(expand=True, pady=10)
        
        self.villages_container = ctk.CTkScrollableFrame(main_frame, fg_color="transparent", height=550)
        self.villages_container.grid(row=2, column=0, sticky="nsew", padx=0, pady=0)
        self.villages_container.grid_columnconfigure(0, weight=3)
        self.villages_container.grid_columnconfigure(1, weight=1)
        self.villages_container.grid_columnconfigure(2, weight=1)
        self.villages_container.grid_columnconfigure(3, weight=0)
        
        self.village_cards = []
        self.village_data = []
        
        header_frame = ctk.CTkFrame(self.villages_container, fg_color="transparent")
        header_frame.grid(row=0, column=0, columnspan=4, sticky="ew", padx=5, pady=(0, 5))
        header_frame.grid_columnconfigure(0, weight=3)
        header_frame.grid_columnconfigure(1, weight=1)
        header_frame.grid_columnconfigure(2, weight=1)
        header_frame.grid_columnconfigure(3, weight=0)
        
        # Köy adı başlığı
        ctk.CTkLabel(header_frame, text="KÖY ADI", font=ctk.CTkFont(size=14, weight="bold")).grid(row=0, column=0, sticky="w", padx=20, pady=(5, 5))
        
        # Mevcut yıl başlığı
        self.current_year_header = ctk.CTkLabel(header_frame, text="", font=ctk.CTkFont(size=14, weight="bold"))
        self.current_year_header.grid(row=0, column=1, padx=(1, 30), sticky="")
        
        # Önceki yıl başlığı
        self.prev_year_header = ctk.CTkLabel(header_frame, text="", font=ctk.CTkFont(size=14, weight="bold"))
        self.prev_year_header.grid(row=0, column=2, padx=1, sticky="")
        
        # Trend başlığı
        ctk.CTkLabel(header_frame, text="TREND", font=ctk.CTkFont(size=14, weight="bold")).grid(row=0, column=3, padx=(0, 10), sticky="")
    
    def load_dashboard_data(self):
        try:
            with open("last_year.txt", "r") as f:
                current_year = f.read().strip()
        except FileNotFoundError:
            current_year = str(datetime.now().year)
        
        prev_year = str(int(current_year) - 1)
        
        self.current_year_label.configure(text=f"{current_year} Yılı")
        self.prev_year_label.configure(text=f"{prev_year} Yılı")
        self.current_year_header.configure(text=f"{current_year} Yılı")
        self.prev_year_header.configure(text=f"{prev_year} Yılı")
        
        # Temizle önceki köy etiketlerini
        for label in self.top_villages_labels:
            label.destroy()
        self.top_villages_labels = []
        
        conn = sqlite3.connect("destekleme_veritabani.db")
        cursor = conn.cursor()
        
        cursor.execute("SELECT COUNT(*) FROM basvuru_kayitlari WHERE destekleme_yili = ?", (current_year,))
        current_year_count = cursor.fetchone()[0]
        
        cursor.execute("SELECT COUNT(*) FROM basvuru_kayitlari WHERE destekleme_yili = ?", (prev_year,))
        prev_year_count = cursor.fetchone()[0]
        
        # Bugün en çok kayıt yapılan 5 köyü bul
        today = datetime.now().strftime("%Y-%m-%d")
        top_villages_query = """
            SELECT
                CASE
                    WHEN b.is_manual = 1 THEN COALESCE(b.koy, 'Manuel Kayıt')
                    ELSE COALESCE(b.koy, i.koy, 'Manuel Kayıt')
                END as koy_adi,
                COUNT(*) as 'Bugün Yapılan Başvuru Sayısı'
            FROM basvuru_kayitlari b
            LEFT JOIN isletme_bilgileri i ON b.isletme_no = i.isletme_no
            WHERE DATE(b.kayit_tarihi) = ?
            GROUP BY koy_adi
            ORDER BY COUNT(*) DESC
            LIMIT 5
        """
        
        cursor.execute(top_villages_query, (today,))
        top_villages = cursor.fetchall()
        
        self.current_year_count.configure(text=str(current_year_count))
        self.prev_year_count.configure(text=str(prev_year_count))
        
        # Günün en çok kayıt yapılan köylerini göster
        for i, (koy, sayi) in enumerate(top_villages):
            bg_color = "#1565C0" if i % 2 == 0 else "#1976D2"  # Mavi tonları
            village_item = ctk.CTkFrame(self.top_villages_frame, fg_color=bg_color, corner_radius=5)
            village_item.grid(row=i, column=0, sticky="ew", padx=5, pady=2)
            
            # Frame içinde grid layout kullanarak köy adı sola, kayıt sayısı sağa yaslı olacak
            village_item.grid_columnconfigure(0, weight=1)  # Köy adı için genişleyebilir sütun
            village_item.grid_columnconfigure(1, weight=0)  # Kayıt sayısı için sabit sütun
            
            # Köy adı - sola yaslı
            koy_label = ctk.CTkLabel(village_item, 
                                   text=f"{koy}", 
                                   font=ctk.CTkFont(size=14, weight="bold"),
                                   text_color="#FFFFFF")
            koy_label.grid(row=0, column=0, sticky="w", padx=(10, 5), pady=5)
            
            # Kayıt sayısı - sağa yaslı
            sayi_label = ctk.CTkLabel(village_item, 
                                    text=f"{sayi} KİŞİ", 
                                    font=ctk.CTkFont(size=14, weight="bold"),
                                    text_color="#FFFFFF")
            sayi_label.grid(row=0, column=1, sticky="e", padx=(5, 10), pady=5)
            
            self.top_villages_labels.append(village_item)
        
        if prev_year_count > 0:
            completion_percentage = (current_year_count / prev_year_count) * 100
            completion_text = f"% {int(completion_percentage)}"
            
            if completion_percentage >= 100:
                text_color = "#4CAF50"  # Yeşil
            elif completion_percentage >= 75:
                text_color = "#FF9800"  # Turuncu
            else:
                text_color = "#F44336"  # Kırmızı
                
            self.completion_percent.configure(text=completion_text, text_color=text_color)
        else:
            self.completion_percent.configure(text="% 0", text_color="#F44336")
        
        difference = current_year_count - prev_year_count
        difference_text = f"{difference:+d}"  # + veya - işareti ile göster
        
        if difference > 0:
            self.diff_value.configure(text=difference_text, text_color="#4CAF50")
        elif difference < 0:
            self.diff_value.configure(text=difference_text, text_color="#F44336")
        else:
            self.diff_value.configure(text=difference_text, text_color="#757575")
        
        query = """
            SELECT 
                CASE
                    WHEN b.is_manual = 1 THEN COALESCE(b.koy, 'Manuel Kayıt') || ' / ' || COALESCE(b.ilce, 'MERKEZ')
                    ELSE COALESCE(b.koy, i.koy, 'Manuel Kayıt') || ' / ' || COALESCE(b.ilce, i.ilce, 'MERKEZ')
                END as koy_ilce,
                SUM(CASE WHEN b.destekleme_yili = ? THEN 1 ELSE 0 END) as current_year_count,
                SUM(CASE WHEN b.destekleme_yili = ? THEN 1 ELSE 0 END) as prev_year_count
            FROM basvuru_kayitlari AS b 
            LEFT JOIN isletme_bilgileri AS i ON i.tc_kimlik = b.tc_kimlik_no AND i.isletme_no = b.isletme_no
            GROUP BY koy_ilce
            ORDER BY current_year_count DESC, prev_year_count DESC, koy_ilce ASC
        """
        
        cursor.execute(query, (current_year, prev_year))
        records = cursor.fetchall()
        
        # Önceki kartları temizle
        for card in self.village_cards:
            card.destroy()
        self.village_cards = []
        self.village_data = records
        
        for i, record in enumerate(records):
            koy_adi, current_count, prev_count = record
            
            if current_count > prev_count:
                card_color = "#4CAF50"  # Yeşil
                trend_icon = "↑"
            elif current_count < prev_count:
                card_color = "#F44336"  # Kırmızı
                trend_icon = "↓"
            else:
                card_color = "#757575"  # Gri
                trend_icon = "="
            
            card = ctk.CTkFrame(self.villages_container, corner_radius=10, fg_color="#FFFFFF", border_width=1, border_color="#E0E0E0")
            card.grid(row=i+1, column=0, columnspan=4, sticky="ew", padx=5, pady=2)
            card.grid_columnconfigure(0, weight=3)
            card.grid_columnconfigure(1, weight=1)
            card.grid_columnconfigure(2, weight=1)
            card.grid_columnconfigure(3, weight=0)
            
            # Köy adı tam genişlikte
            koy_label = ctk.CTkLabel(card, text=koy_adi, 
                                   font=ctk.CTkFont(size=14, weight="bold"),
                                   text_color="#202124",
                                   anchor="w")
            koy_label.grid(row=0, column=0, columnspan=4, sticky="ew", padx=15, pady=(5, 3))
            
            # Mevcut yıl sayısı (sol sütun)
            current_count_frame = ctk.CTkFrame(card, fg_color=card_color, corner_radius=5, width=60, height=25)
            current_count_frame.grid(row=1, column=1, padx=(20, 0), pady=(0, 5), sticky="")
            current_count_frame.grid_propagate(False)  # Sabit boyut için
            
            current_count_label = ctk.CTkLabel(current_count_frame, text=str(current_count), 
                                             font=ctk.CTkFont(size=16, weight="bold"),
                                             text_color="#FFFFFF")
            current_count_label.place(relx=0.5, rely=0.5, anchor="center")
            
            # Önceki yıl sayısı (orta sütun)
            prev_count_frame = ctk.CTkFrame(card, fg_color="transparent", width=60, height=25)
            prev_count_frame.grid(row=1, column=2, padx=10, pady=(0, 5), sticky="")
            prev_count_frame.grid_propagate(False)  # Sabit boyut için
            
            prev_count_label = ctk.CTkLabel(prev_count_frame, text=str(prev_count), 
                                          font=ctk.CTkFont(size=16),
                                          text_color="#757575")
            prev_count_label.place(relx=0.5, rely=0.5, anchor="center")
            
            # Trend göstergesi (sağ sütun)
            trend_frame = ctk.CTkFrame(card, fg_color="transparent", width=30, height=25)
            trend_frame.grid(row=1, column=3, padx=(0, 10), pady=(0, 5), sticky="")
            trend_frame.grid_propagate(False)  # Sabit boyut için
            
            trend_label = ctk.CTkLabel(trend_frame, text=trend_icon, 
                                     font=ctk.CTkFont(size=16, weight="bold"),
                                     text_color=card_color)
            trend_label.place(relx=0.5, rely=0.5, anchor="center")
            
            self.village_cards.append(card)
        
        conn.close()
        
    def create_user_management_page(self):
        frame = self.frames["Kullanıcı Yönetimi"]
        
        for widget in frame.winfo_children():
            widget.destroy()


        if self.current_user['role'] in ["Admin", "Yönetici"]:
            frame.grid_columnconfigure(0, weight=1)
            frame.grid_columnconfigure(1, weight=1)
            frame.grid_rowconfigure(0, weight=1)

            left_frame = ctk.CTkFrame(frame)
            left_frame.grid(row=0, column=0, padx=(0, 10), pady=0, sticky="nsew")
            left_frame.grid_columnconfigure(0, weight=1)
            left_frame.grid_rowconfigure(0, weight=0)
            left_frame.grid_rowconfigure(1, weight=1)
            left_frame.grid_rowconfigure(2, weight=0)
            
            add_user_frame = ctk.CTkFrame(left_frame)
            add_user_frame.grid(row=0, column=0, padx=10, pady=10, sticky="new")
            add_user_frame.grid_columnconfigure(1, weight=1)
            
            ctk.CTkLabel(add_user_frame, text="Yeni Kullanıcı Ekle", font=ctk.CTkFont(size=14, weight="bold")).grid(row=0, column=0, columnspan=2, pady=10)
            ctk.CTkLabel(add_user_frame, text="Kullanıcı Adı:").grid(row=1, column=0, padx=10, pady=5, sticky="w")
            self.new_username_entry = ctk.CTkEntry(add_user_frame)
            self.new_username_entry.grid(row=1, column=1, padx=10, pady=5, sticky="ew")

            ctk.CTkLabel(add_user_frame, text="Şifre:").grid(row=2, column=0, padx=10, pady=5, sticky="w")
            self.new_password_entry = ctk.CTkEntry(add_user_frame, show="*")
            self.new_password_entry.grid(row=2, column=1, padx=10, pady=5, sticky="ew")

            ctk.CTkLabel(add_user_frame, text="Rol:").grid(row=3, column=0, padx=10, pady=5, sticky="w")
            role_options = ["Veri Giriş Görevlisi"]
            if self.current_user['role'] == "Admin": role_options.insert(0, "Yönetici")
            
            self.new_role_combo = ctk.CTkComboBox(add_user_frame, values=role_options, state="readonly")
            if role_options: self.new_role_combo.set(role_options[0])
            self.new_role_combo.grid(row=3, column=1, padx=10, pady=5, sticky="ew")

            add_button = ctk.CTkButton(add_user_frame, text="Kullanıcıyı Ekle", command=self.add_user)
            add_button.grid(row=4, column=0, columnspan=2, padx=10, pady=10)
            

            user_list_frame = ctk.CTkFrame(left_frame)
            user_list_frame.grid(row=1, column=0, padx=10, pady=10, sticky="nsew")
            user_list_frame.grid_rowconfigure(1, weight=1)
            user_list_frame.grid_columnconfigure(0, weight=1)

            ctk.CTkLabel(user_list_frame, text="Mevcut Kullanıcılar", font=ctk.CTkFont(size=14, weight="bold")).grid(row=0, column=0, columnspan=2, pady=10)
            self.user_tree = ttk.Treeview(user_list_frame, columns=("username", "role"), show="headings")
            self.user_tree.heading("username", text="Kullanıcı Adı")
            self.user_tree.heading("role", text="Rol")
            self.user_tree.column("username", anchor="center")
            self.user_tree.column("role", anchor="center", width=120)
            self.user_tree.grid(row=1, column=0, sticky="nsew", padx=5, pady=5)
            
            user_scrollbar = ctk.CTkScrollbar(user_list_frame, command=self.user_tree.yview)
            user_scrollbar.grid(row=1, column=1, sticky="ns")
            self.user_tree.configure(yscrollcommand=user_scrollbar.set)
            
            user_buttons_frame = ctk.CTkFrame(user_list_frame, fg_color="transparent")
            user_buttons_frame.grid(row=2, column=0, columnspan=2, pady=10, padx=5, sticky="ew")
            user_buttons_frame.grid_columnconfigure((0, 1, 2), weight=1)

            ctk.CTkButton(user_buttons_frame, text="Seçili Rolü Değiştir", command=self.change_user_role).grid(row=0, column=0, padx=(0,5), sticky="ew")
            ctk.CTkButton(user_buttons_frame, text="Şifreyi Sıfırla", command=self.reset_user_password).grid(row=0, column=1, padx=5, sticky="ew")
            ctk.CTkButton(user_buttons_frame, text="Kullanıcıyı Sil", fg_color="red", hover_color="#C00000", command=self.delete_user).grid(row=0, column=2, padx=(5,0), sticky="ew")
            
            self_pass_frame = ctk.CTkFrame(left_frame)
            self_pass_frame.grid(row=2, column=0, padx=10, pady=10, sticky="new")
            self_pass_frame.grid_columnconfigure(1, weight=1)
            
            ctk.CTkLabel(self_pass_frame, text="Kişisel Şifre Değiştir", font=ctk.CTkFont(size=14, weight="bold")).grid(row=0, column=0, columnspan=2, pady=10, padx=10)
            ctk.CTkLabel(self_pass_frame, text="Mevcut Şifre:").grid(row=1, column=0, padx=10, pady=10, sticky="w")
            self.old_pass_entry = ctk.CTkEntry(self_pass_frame, show="*")
            self.old_pass_entry.grid(row=1, column=1, padx=10, pady=10, sticky="ew")

            ctk.CTkLabel(self_pass_frame, text="Yeni Şifre:").grid(row=2, column=0, padx=10, pady=10, sticky="w")
            self.new_pass_entry = ctk.CTkEntry(self_pass_frame, show="*")
            self.new_pass_entry.grid(row=2, column=1, padx=10, pady=10, sticky="ew")

            ctk.CTkLabel(self_pass_frame, text="Yeni Şifre (Tekrar):").grid(row=3, column=0, padx=10, pady=10, sticky="w")
            self.confirm_pass_entry = ctk.CTkEntry(self_pass_frame, show="*")
            self.confirm_pass_entry.grid(row=3, column=1, padx=10, pady=10, sticky="ew")

            ctk.CTkButton(self_pass_frame, text="Şifremi Değiştir", command=self.change_own_password).grid(row=4, column=0, columnspan=2, padx=10, pady=15)

            stats_frame = ctk.CTkFrame(frame)
            stats_frame.grid(row=0, column=1, padx=(10, 0), pady=0, sticky="nsew")
            stats_frame.grid_rowconfigure(1, weight=1)
            stats_frame.grid_columnconfigure(0, weight=1)
            
            filter_frame = ctk.CTkFrame(stats_frame)
            filter_frame.grid(row=0, column=0, sticky="ew", padx=5, pady=(5, 10))
            
            ctk.CTkLabel(filter_frame, text="Kullanıcı İstatistikleri", font=ctk.CTkFont(size=14, weight="bold")).pack(side="left", padx=(10, 20), pady=10)
            ctk.CTkLabel(filter_frame, text="Yıl Seçin:", font=ctk.CTkFont(size=14)).pack(side="left", padx=(0, 5), pady=10)
            
            self.stats_year_combo = ctk.CTkComboBox(filter_frame, width=150, state="readonly", command=self.load_user_statistics_data)
            self.stats_year_combo.pack(side="left", padx=(0, 10), pady=10)
            
            tree_frame = ctk.CTkFrame(stats_frame)
            tree_frame.grid(row=1, column=0, sticky="nsew", padx=5, pady=5)
            tree_frame.grid_rowconfigure(0, weight=1)
            tree_frame.grid_columnconfigure(0, weight=1)

            self.stats_tree = ttk.Treeview(tree_frame, columns=("kullanici", "yil", "kayit_sayisi"), show="headings")
            self.stats_tree.heading("kullanici", text="Kullanıcı Adı")
            self.stats_tree.heading("yil", text="Destekleme Yılı")
            self.stats_tree.heading("kayit_sayisi", text="Toplam Kayıt Sayısı")

            self.stats_tree.column("kullanici", anchor="center", width=250)
            self.stats_tree.column("yil", anchor="center", width=150)
            self.stats_tree.column("kayit_sayisi", anchor="center", width=150)
            
            style = ttk.Style()
            style.configure("Treeview", rowheight=25)
            style.map('Treeview', 
                      background=[('selected', '#3a7ebf')],
                      foreground=[('selected', 'white'), ('active', 'white')],
                      fieldbackground=[('active', '#1f538d')])
            
            self.stats_tree.grid(row=0, column=0, sticky="nsew", padx=10, pady=10)
            
            scrollbar = ctk.CTkScrollbar(tree_frame, command=self.stats_tree.yview)
            scrollbar.grid(row=0, column=1, sticky="ns", pady=10)
            self.stats_tree.configure(yscrollcommand=scrollbar.set)
            
            self.load_user_statistics_data()
        
        else:
            frame.grid_columnconfigure(0, weight=1)
            frame.grid_rowconfigure(0, weight=1)

            center_frame = ctk.CTkFrame(frame, fg_color="transparent")
            center_frame.place(relx=0.5, rely=0.4, anchor="center")

            change_pass_frame = ctk.CTkFrame(center_frame)
            change_pass_frame.pack(fill="x", expand=True, padx=20, pady=20)
            change_pass_frame.grid_columnconfigure(1, weight=1)

            ctk.CTkLabel(change_pass_frame, text="Kişisel Şifre Değiştir", font=ctk.CTkFont(size=16, weight="bold")).grid(row=0, column=0, columnspan=2, pady=10, padx=10)
            ctk.CTkLabel(change_pass_frame, text="Mevcut Şifre:").grid(row=1, column=0, padx=10, pady=10, sticky="w")
            self.old_pass_entry = ctk.CTkEntry(change_pass_frame, show="*")
            self.old_pass_entry.grid(row=1, column=1, padx=10, pady=10, sticky="ew")

            ctk.CTkLabel(change_pass_frame, text="Yeni Şifre:").grid(row=2, column=0, padx=10, pady=10, sticky="w")
            self.new_pass_entry = ctk.CTkEntry(change_pass_frame, show="*")
            self.new_pass_entry.grid(row=2, column=1, padx=10, pady=10, sticky="ew")

            ctk.CTkLabel(change_pass_frame, text="Yeni Şifre (Tekrar):").grid(row=3, column=0, padx=10, pady=10, sticky="w")
            self.confirm_pass_entry = ctk.CTkEntry(change_pass_frame, show="*")
            self.confirm_pass_entry.grid(row=3, column=1, padx=10, pady=10, sticky="ew")

            ctk.CTkButton(change_pass_frame, text="Şifremi Değiştir", command=self.change_own_password).grid(row=4, column=0, columnspan=2, padx=10, pady=15)

    def load_users_data(self):
        for item in self.user_tree.get_children(): self.user_tree.delete(item)
        conn = sqlite3.connect("destekleme_veritabani.db")
        cursor = conn.cursor()
        cursor.execute("SELECT kullanici_adi, rol FROM kullanicilar ORDER BY rol, kullanici_adi")
        users = cursor.fetchall()
        conn.close()
        for user in users: self.user_tree.insert("", "end", values=user)

    def add_user(self):
        username = self.new_username_entry.get().strip()
        password = self.new_password_entry.get().strip()
        role = self.new_role_combo.get()
        if not username or not password:
            self.show_toast("Kullanıcı adı ve şifre boş bırakılamaz.", "error")
            return
        try:
            conn = sqlite3.connect("destekleme_veritabani.db")
            cursor = conn.cursor()
            cursor.execute("INSERT INTO kullanicilar (kullanici_adi, sifre, rol) VALUES (?, ?, ?)",
                           (username, hash_password(password), role))
            conn.commit()
            conn.close()
            self.show_toast(f"'{username}' kullanıcısı başarıyla eklendi.", "success")
            self.load_users_data()
            self.new_username_entry.delete(0, 'end')
            self.new_password_entry.delete(0, 'end')
        except sqlite3.IntegrityError:
            self.show_toast(f"'{username}' adında bir kullanıcı zaten mevcut.", "error")
        except Exception as e:
            self.show_toast(f"Bir veritabanı hatası oluştu: {e}", "error")

    def delete_user(self):
        selected_item = self.user_tree.focus()
        if not selected_item:
            self.show_toast("Lütfen silmek için bir kullanıcı seçin.", "warning")
            return
        item_values = self.user_tree.item(selected_item, "values")
        username_to_delete, role_to_delete = item_values[0], item_values[1]
        if username_to_delete == self.current_user['username']:
            self.show_toast("Kendi hesabınızı silemezsiniz.", "error")
            return
        if self.current_user['role'] == "Yönetici" and role_to_delete in ["Admin", "Yönetici"]:
            self.show_toast("Yöneticiler, başka bir Yönetici veya Admin silemez.", "error")
            return
        if messagebox.askyesno("Silme Onayı", f"'{username_to_delete}' adlı kullanıcıyı silmek istediğinizden emin misiniz?", parent=self):
            try:
                conn = sqlite3.connect("destekleme_veritabani.db")
                cursor = conn.cursor()
                cursor.execute("DELETE FROM kullanicilar WHERE kullanici_adi = ?", (username_to_delete,))
                conn.commit()
                conn.close()
                self.show_toast("Kullanıcı başarıyla silindi.", "success")
                self.load_users_data()
            except Exception as e:
                self.show_toast(f"Silme işlemi sırasında bir hata oluştu: {e}", "error")
    
    def change_user_role(self):
        selected_item = self.user_tree.focus()
        if not selected_item:
            self.show_toast("Lütfen rolünü değiştirmek için bir kullanıcı seçin.", "warning")
            return

        item_values = self.user_tree.item(selected_item, "values")
        username_to_change, current_role = item_values[0], item_values[1]

        if username_to_change == self.current_user['username']:
            self.show_toast("Kendi rolünüzü değiştiremezsiniz.", "error")
            return

        if self.current_user['role'] == "Yönetici" and current_role in ["Admin", "Yönetici"]:
            self.show_toast("Yöneticiler, başka bir Yönetici veya Admin'in rolünü değiştiremez.", "error")
            return
        
        if current_role == "Admin":
            self.show_toast("Admin kullanıcısının rolü değiştirilemez.", "error")
            return

        dialog = ctk.CTkToplevel(self)
        dialog.title("Kullanıcı Rolünü Değiştir")
        dialog.transient(self)
        dialog.grab_set()
        dialog.resizable(False, False)

        dialog.update_idletasks()
        main_app_x = self.winfo_x()
        main_app_y = self.winfo_y()
        main_app_width = self.winfo_width()
        main_app_height = self.winfo_height()
        dialog_width = 380
        dialog_height = 200
        dialog.geometry(f"{dialog_width}x{dialog_height}")
        new_x = main_app_x + (main_app_width - dialog_width) // 2
        new_y = main_app_y + (main_app_height - dialog_height) // 2
        dialog.geometry(f"+{new_x}+{new_y}")

        ctk.CTkLabel(dialog, text=f"'{username_to_change}' kullanıcısının yeni rolünü seçin:", font=ctk.CTkFont(size=14)).pack(pady=20, padx=10)

        role_options = ["Veri Giriş Görevlisi"]
        if self.current_user['role'] == "Admin":
            role_options.insert(0, "Yönetici")
        
        new_role_combo = ctk.CTkComboBox(dialog, values=role_options, state="readonly", width=250)
        
        if current_role in role_options:
            new_role_combo.set(current_role)
        else:
            new_role_combo.set(role_options[0])
        new_role_combo.pack(pady=5, padx=10)

        def save_change():
            new_role = new_role_combo.get()
            if new_role == current_role:
                dialog.destroy()
                return 

            if messagebox.askyesno("Değişiklik Onayı", f"'{username_to_change}' kullanıcısının rolünü '{new_role}' olarak güncellemek istediğinizden emin misiniz?", parent=dialog):
                try:
                    conn = sqlite3.connect("destekleme_veritabani.db")
                    cursor = conn.cursor()
                    cursor.execute("UPDATE kullanicilar SET rol = ? WHERE kullanici_adi = ?", (new_role, username_to_change))
                    conn.commit()
                    conn.close()
                    self.show_toast("Kullanıcı rolü başarıyla güncellendi.", "success")
                    self.load_users_data()
                    dialog.destroy()
                except Exception as e:
                    ToastNotification(dialog, f"Bir veritabanı hatası oluştu: {e}", "error")

        button_frame = ctk.CTkFrame(dialog, fg_color="transparent")
        button_frame.pack(pady=25, padx=10, fill="x")
        button_frame.grid_columnconfigure((0, 1), weight=1)

        ctk.CTkButton(button_frame, text="Değişikliği Kaydet", command=save_change).grid(row=0, column=0, padx=10, sticky="ew")
        ctk.CTkButton(button_frame, text="İptal", command=dialog.destroy, fg_color="gray50", hover_color="gray40").grid(row=0, column=1, padx=10, sticky="ew")

    def change_own_password(self):
        old_pass = self.old_pass_entry.get()
        new_pass = self.new_pass_entry.get()
        confirm_pass = self.confirm_pass_entry.get()
        if not all([old_pass, new_pass, confirm_pass]):
            self.show_toast("Tüm şifre alanları doldurulmalıdır.", "error")
            return
        if new_pass != confirm_pass:
            self.show_toast("Yeni şifreler uyuşmuyor.", "error")
            return
        try:
            conn = sqlite3.connect("destekleme_veritabani.db")
            cursor = conn.cursor()
            cursor.execute("SELECT sifre FROM kullanicilar WHERE kullanici_adi = ?", (self.current_user['username'],))
            result = cursor.fetchone()
            if not result or not check_password(result[0], old_pass):
                self.show_toast("Mevcut şifreniz yanlış.", "error")
                conn.close()
                return
            new_hashed_password = hash_password(new_pass)
            cursor.execute("UPDATE kullanicilar SET sifre = ? WHERE kullanici_adi = ?", (new_hashed_password, self.current_user['username']))
            conn.commit()
            conn.close()
            self.show_toast("Şifreniz başarıyla güncellendi.", "success")
            self.old_pass_entry.delete(0, 'end')
            self.new_pass_entry.delete(0, 'end')
            self.confirm_pass_entry.delete(0, 'end')
        except Exception as e:
            self.show_toast(f"Bir veritabanı hatası oluştu: {e}", "error")

    def reset_user_password(self):
        selected_item = self.user_tree.focus()
        if not selected_item:
            self.show_toast("Lütfen şifresini sıfırlamak için bir kullanıcı seçin.", "warning")
            return
        item_values = self.user_tree.item(selected_item, "values")
        username_to_reset, role_to_reset = item_values[0], item_values[1]
        
        if username_to_reset == self.current_user['username']:
            self.show_toast("Kendi şifrenizi bu ekrandan sıfırlayamazsınız.", "error")
            return
            
        if self.current_user['role'] == "Yönetici" and role_to_reset in ["Admin", "Yönetici"]:
            self.show_toast("Yöneticiler, başka bir Yönetici veya Admin'in şifresini sıfırlayamaz.", "error")
            return
            
        dialog = ctk.CTkInputDialog(text=f"'{username_to_reset}' için yeni şifreyi girin:", title="Şifre Sıfırlama")
        dialog.update_idletasks()
        main_app_x = self.winfo_x()
        main_app_y = self.winfo_y()
        main_app_width = self.winfo_width()
        main_app_height = self.winfo_height()
        dialog_width = dialog.winfo_width()
        dialog_height = dialog.winfo_height()
        new_x = main_app_x + (main_app_width - dialog_width) // 2
        new_y = main_app_y + (main_app_height - dialog_height) // 2
        dialog.geometry(f"+{new_x}+{new_y}")

        new_password = dialog.get_input()

        if new_password and new_password.strip():
            try:
                new_hashed_password = hash_password(new_password)
                conn = sqlite3.connect("destekleme_veritabani.db")
                cursor = conn.cursor()
                cursor.execute("UPDATE kullanicilar SET sifre = ? WHERE kullanici_adi = ?", (new_hashed_password, username_to_reset))
                conn.commit()
                conn.close()
                self.show_toast(f"'{username_to_reset}' kullanıcısının şifresi başarıyla sıfırlandı.", "success")
            except Exception as e:
                self.show_toast(f"Bir veritabanı hatası oluştu: {e}", "error")

    def admin_login(self):
        pwd = self.ent_admin_pass.get().strip()
        if pwd == self.get_admin_password():
            self.is_admin = True
            self.lbl_admin_status.configure(text="YÖNETİCİ GİRİŞİ BAŞARILI", text_color="green")
            self.btn_change_admin_password.pack(pady=5)
            self.show_toast("Yönetici girişi yapıldı.", "success")
        else:
            self.is_admin = False
            self.lbl_admin_status.configure(text="Hatalı Şifre", text_color="red")
            self.btn_change_admin_password.pack_forget()
            self.show_toast("Hatalı şifre.", "error")

    def get_admin_password(self):
        try:
            conn = sqlite3.connect("destekleme_veritabani.db")
            cursor = conn.cursor()
            cursor.execute("CREATE TABLE IF NOT EXISTS app_settings (setting_key TEXT PRIMARY KEY, setting_value TEXT)")
            cursor.execute("SELECT setting_value FROM app_settings WHERE setting_key = ?", ("admin_password",))
            row = cursor.fetchone()
            if not row or row[0] is None:
                cursor.execute("INSERT OR REPLACE INTO app_settings (setting_key, setting_value) VALUES (?, ?)", ("admin_password", "admin"))
                conn.commit()
                conn.close()
                return "admin"
            conn.close()
            return str(row[0])
        except Exception:
            return "admin"

    def set_admin_password(self, new_password):
        conn = sqlite3.connect("destekleme_veritabani.db")
        cursor = conn.cursor()
        cursor.execute("CREATE TABLE IF NOT EXISTS app_settings (setting_key TEXT PRIMARY KEY, setting_value TEXT)")
        cursor.execute("INSERT OR REPLACE INTO app_settings (setting_key, setting_value) VALUES (?, ?)", ("admin_password", new_password))
        conn.commit()
        conn.close()

    def open_change_admin_password(self):
        if not getattr(self, "is_admin", False):
            self.show_toast("Bu işlem için yönetici girişi yapınız.", "warning")
            return

        modal = ctk.CTkToplevel(self)
        modal.title("Şifre Değiştir")
        modal.resizable(False, False)
        modal.transient(self)

        content = ctk.CTkFrame(modal, corner_radius=12)
        content.pack(padx=18, pady=18, fill="both", expand=True)
        content.pack_propagate(False)

        ctk.CTkLabel(content, text="Yeni yönetici şifresi", font=ctk.CTkFont(size=14, weight="bold")).pack(pady=(10, 8))
        ent_new = ctk.CTkEntry(content, show="*", justify="center")
        ent_new.pack(fill="x", padx=20, pady=(0, 10))

        btn_row = ctk.CTkFrame(content, fg_color="transparent")
        btn_row.pack(fill="x", padx=10, pady=(0, 10))
        btn_row.grid_columnconfigure(0, weight=1)
        btn_row.grid_columnconfigure(1, weight=1)

        def close_modal():
            try:
                modal.grab_release()
            except Exception:
                pass
            try:
                modal.destroy()
            except Exception:
                pass

        def save_new():
            new_pwd = (ent_new.get() or "").strip()
            if not new_pwd:
                self.show_toast("Yeni şifre boş olamaz.", "warning")
                return
            try:
                self.set_admin_password(new_pwd)
                self.show_toast("Yönetici şifresi güncellendi.", "success")
                close_modal()
            except Exception as e:
                self.show_toast(f"Şifre değiştirilemedi: {e}", "error")

        ctk.CTkButton(btn_row, text="Kaydet", fg_color="#2E7D32", hover_color="#1B5E20", command=save_new, width=180).grid(row=0, column=0, padx=10, sticky="e")
        ctk.CTkButton(btn_row, text="İptal", fg_color="#C62828", hover_color="#8E0000", command=close_modal, width=180).grid(row=0, column=1, padx=10, sticky="w")

        self.update_idletasks()
        modal.update_idletasks()
        modal_w, modal_h = 520, 220
        x = self.winfo_rootx() + max(0, (self.winfo_width() - modal_w) // 2)
        y = self.winfo_rooty() + max(0, (self.winfo_height() - modal_h) // 2)
        modal.geometry(f"{modal_w}x{modal_h}+{x}+{y}")
        try:
            modal.grab_set()
        except Exception:
            pass

    def create_hakkinda_page(self):
        frame = self.frames["Hakkında"]
        frame.grid_rowconfigure(3, weight=1)
        frame.grid_columnconfigure(0, weight=1)

        ctk.CTkLabel(frame, text=f"{APP_NAME} {APP_VERSION}", font=ctk.CTkFont(size=20, weight="bold")).grid(row=0, column=0, pady=(10, 5))
        ctk.CTkLabel(frame, text="Bu program, Buzağı destekleme süreçlerini, başvuru kabulünden arşivlemeye kadar uçtan uca yönetmenizi sağlamak için tasarlanmıştır.").grid(row=1, column=0, pady=5)

        data_frame = ctk.CTkFrame(frame, fg_color="gray20")
        data_frame.grid(row=2, column=0, pady=30, padx=20, sticky="ew")

        ctk.CTkLabel(data_frame, text="Veri Yükleme Noktası", font=ctk.CTkFont(size=14, weight="bold")).pack(pady=10)
        ctk.CTkLabel(data_frame, text="Başvuru Kaydı bölümünü otomatik doldurmak için güncel\n(İŞLETME DETAY BİLGİLERİ RAPORU)\nExcel dosyasını yükleyiniz.",
                     wraplength=500).pack(pady=(0, 10))

        self.excel_status_label = ctk.CTkLabel(data_frame, text="Henüz dosya yüklemediniz.")
        self.excel_status_label.pack(pady=5)

        load_excel_button = ctk.CTkButton(data_frame, text="Excel Dosyasını Yükle veya Veritabanını Güncelle", command=self.load_excel_to_db)
        load_excel_button.pack(pady=10)
        
        update_frame = ctk.CTkFrame(frame, fg_color="gray20")
        update_frame.grid(row=3, column=0, pady=(0, 10), padx=20, sticky="ew")
        ctk.CTkLabel(update_frame, text="Güncelleme Kontrolü", font=ctk.CTkFont(size=14, weight="bold")).pack(pady=10)
        ctk.CTkButton(update_frame, text="Güncellemeleri Denetle", command=lambda: guncellemeleri_denetle(False), width=220).pack(pady=(0, 10))

        admin_frame = ctk.CTkFrame(frame, fg_color="gray20", border_width=2, border_color="#FBC02D")
        admin_frame.grid(row=4, column=0, pady=10, padx=20, sticky="ew")

        ctk.CTkLabel(admin_frame, text="YÖNETİCİ GİRİŞİ", font=ctk.CTkFont(size=14, weight="bold")).pack(pady=10)
        self.ent_admin_pass = ctk.CTkEntry(admin_frame, placeholder_text="Yönetici Şifresi", show="*", justify="center")
        self.ent_admin_pass.pack(pady=5)

        self.btn_change_admin_password = ctk.CTkButton(admin_frame, text="Şifre Değiştir", fg_color="#455A64", hover_color="#37474F", command=self.open_change_admin_password)
        self.btn_change_admin_password.pack(pady=5)
        self.btn_change_admin_password.pack_forget()

        ctk.CTkButton(admin_frame, text="Giriş Yap", command=self.admin_login).pack(pady=5)

        self.lbl_admin_status = ctk.CTkLabel(admin_frame, text="Giriş Yapılmadı", text_color="red")
        self.lbl_admin_status.pack(pady=2)

        footer_frame = ctk.CTkFrame(frame, fg_color="transparent")
        footer_frame.grid(row=5, column=0, pady=(10,10), sticky="s")

        developer_label = ctk.CTkLabel(footer_frame, text="Bu program Bertan Yazılım tarafından geliştirilmiştir.")
        developer_label.pack(pady=(0,5))

        current_year = datetime.now().year
        copyright_text = f"Tüm Hakları Saklıdır © 2023-{current_year}"
        copyright_label = ctk.CTkLabel(footer_frame, text=copyright_text, font=ctk.CTkFont(size=10))
        copyright_label.pack(pady=0)


    def create_basvuru_kaydi_page(self):
        page_frame = self.frames["Başvuru Kaydı"]
        page_frame.grid_columnconfigure(0, weight=1)
        page_frame.grid_rowconfigure(2, weight=1) 

        form_frame = ctk.CTkFrame(page_frame)
        form_frame.grid(row=0, column=0, sticky="ew", padx=10, pady=10)
        form_frame.grid_columnconfigure(3, weight=1)
        
        form_fields = ["T.C. Kimlik No", "İlçe", "Köy", "Adı Soyadı", "Baba Adı", "Doğum Tarihi", "Telefon"]
        self.form_entries = {}
        
        for i, field in enumerate(form_fields):
            ctk.CTkLabel(form_frame, text=field).grid(row=i, column=0, padx=(10, 5), pady=10, sticky="w")
            ctk.CTkLabel(form_frame, text=":").grid(row=i, column=1, padx=(0, 5), pady=10, sticky="w")
            if field == "T.C. Kimlik No":
                entry_frame = ctk.CTkFrame(form_frame, fg_color="transparent")
                entry_frame.grid(row=i, column=3, padx=(0,10), pady=10, sticky="ew")
                entry_frame.grid_columnconfigure(0, weight=1)
                self.tc_entry = ctk.CTkEntry(entry_frame, placeholder_text="Bilgileri getirmek için T.C. No girip Enter'a basın...")
                self.tc_entry.grid(row=0, column=0, sticky="ew")
                self.tc_entry.bind("<Return>", self.get_person_info_from_db)
                self.form_entries[field] = self.tc_entry
                get_info_button = ctk.CTkButton(entry_frame, text="Bilgileri Getir", width=120, command=self.get_person_info_from_db)
                get_info_button.grid(row=0, column=1, padx=(10,0))
            else:
                entry = ctk.CTkEntry(form_frame, state="readonly")
                entry.grid(row=i, column=3, padx=(0,10), pady=10, sticky="ew")
                self.form_entries[field] = entry
                if field == "Telefon":
                    entry.bind("<KeyRelease>", self.format_phone_entry)
        
        # Eğitim Durumu alanı
        egitim_row = len(form_fields)
        ctk.CTkLabel(form_frame, text="Eğitim Durumu").grid(row=egitim_row, column=0, padx=(10, 5), pady=10, sticky="w")
        ctk.CTkLabel(form_frame, text=":").grid(row=egitim_row, column=1, padx=(0, 5), pady=10, sticky="w")
        egitim_options = ["Seçiniz...", "OKURYAZAR", "İLKOKUL", "ORTAOKUL", "LİSE", "YÜKSEKÖĞRETİM"]
        self.egitim_combo = ctk.CTkComboBox(form_frame, values=egitim_options, state="readonly")
        self.egitim_combo.set("Seçiniz...")
        self.egitim_combo.grid(row=egitim_row, column=3, padx=(0,10), pady=10, sticky="w")
        
        # Destekleme Yılı alanı
        destekleme_row = egitim_row + 1
        ctk.CTkLabel(form_frame, text="Destekleme Yılı").grid(row=destekleme_row, column=0, padx=(10, 5), pady=10, sticky="w")
        ctk.CTkLabel(form_frame, text=":").grid(row=destekleme_row, column=1, padx=(0, 5), pady=10, sticky="w")
        current_year = datetime.now().year
        year_options = [str(current_year), str(current_year - 1)]
        self.year_combo = ctk.CTkComboBox(form_frame, values=year_options, state="readonly")
        self.year_combo.set(self.last_selected_year)
        self.year_combo.grid(row=destekleme_row, column=3, padx=(0,10), pady=10, sticky="w")
        
        button_frame = ctk.CTkFrame(page_frame, fg_color="transparent")
        button_frame.grid(row=1, column=0, sticky="e", padx=10, pady=20)
        ctk.CTkButton(button_frame, text="Formu Temizle", command=self.clear_basvuru_form).pack(side="left", padx=5)
        ctk.CTkButton(button_frame, text="Kaydet", command=self.save_application).pack(side="left", padx=5)
        ctk.CTkButton(button_frame, text="Kaydet ve Yazdır", command=self.save_and_print_application).pack(side="left", padx=5)

        signature_frame = ctk.CTkFrame(page_frame, fg_color="transparent")
        signature_frame.place(relx=0.99, rely=0.98, anchor="se")

        countdown_frame = ctk.CTkFrame(signature_frame, fg_color="#E3F2FD", corner_radius=10)
        countdown_frame.pack(side="top", pady=(0, 5), padx=5, ipadx=10, ipady=5)
        
        countdown_title = ctk.CTkLabel(countdown_frame,
                                     text="Kalan Süre",
                                     text_color="#1976D2",
                                     font=ctk.CTkFont(size=12))
        countdown_title.pack(pady=(2, 0))
        
        self.countdown_label = ctk.CTkLabel(countdown_frame, 
                                          text="60:00.00", 
                                          text_color="#2196F3",
                                          font=ctk.CTkFont(size=16, weight="bold"))
        self.countdown_label.pack(pady=(0, 2))
        
        bertan_frame = ctk.CTkFrame(signature_frame, fg_color="transparent")
        bertan_frame.pack(side="bottom")
        
        renkli_yazi = "Bertan Yazılım"
        label_renkleri = ["#1ABC9C", "#3498DB", "#9B59B6", "#E74C3C", "#F1C40F", "#2ECC71", "#E67E22"]

        for i, harf in enumerate(renkli_yazi):
            renk = label_renkleri[i % len(label_renkleri)]
            harf_label = ctk.CTkLabel(bertan_frame, 
                                      text=harf, 
                                      text_color=renk, 
                                      font=ctk.CTkFont(size=12, weight="bold"))
            harf_label.pack(side="left")
            
        sadaka_frame = ctk.CTkFrame(page_frame, fg_color="transparent")
        sadaka_frame.place(relx=0.5, rely=0.99, anchor="center")
        
        sadaka_label = ctk.CTkLabel(sadaka_frame, 
                                  text="Sadaka vermekle mal eksilmez...", 
                                  text_color="#757575",
                                  font=ctk.CTkFont(size=12, slant="italic"))
        sadaka_label.pack()
            
        self.remaining_seconds = 60 * 60.0
        self.update_countdown()

    def create_raporlar_page(self):
        frame = self.frames["Raporlar"]
        frame.grid_rowconfigure(1, weight=1)
        frame.grid_columnconfigure(0, weight=1)
        filter_frame = ctk.CTkFrame(frame)
        filter_frame.grid(row=0, column=0, sticky="ew", pady=(0, 10))
        self.filter_entry = ctk.CTkEntry(filter_frame, placeholder_text="Köy, T.C. No veya Ad'a Göre Filtrele...")
        self.filter_entry.pack(side="left", fill="x", expand=True, padx=5, pady=5)
        self.filter_entry.bind("<KeyRelease>", self.handle_reports_filter_keyrelease)
        style = ttk.Style()
        style.theme_use("default")
        style.configure("Treeview", background="#2b2b2b", foreground="white", fieldbackground="#2b2b2b", borderwidth=0)
        style.configure("Treeview.Heading", background="#242424", foreground="white", font=("Arial", 10, "bold"))
        style.map('Treeview', 
                 background=[('selected', '#1f6aa5')],
                 foreground=[('selected', 'white'), ('active', 'white')],
                 fieldbackground=[('active', '#1f538d')])
        style.map('Treeview.Heading',
                 background=[('active', '#1f538d')],
                 foreground=[('active', 'white')])
        tree_frame = ctk.CTkFrame(frame)
        tree_frame.grid(row=1, column=0, sticky="nsew")
        tree_frame.grid_rowconfigure(0, weight=1)
        tree_frame.grid_columnconfigure(0, weight=1)
        
        columns = ("id", "koy", "tc_kimlik", "dogum_tarihi", "egitim_durumu", "ad_soyad", "isletme_no", "destekleme_yili", "kayit_tarihi")
        self.report_tree = ttk.Treeview(tree_frame, columns=columns, show="headings")

        headings = {"id": "ID", "koy": "Köy", "tc_kimlik": "T.C. Kimlik No", "dogum_tarihi": "Doğum Tarihi", "egitim_durumu": "EĞİTİM DURUMU", "ad_soyad": "Adı Soyadı", "isletme_no": "İşletme No", "destekleme_yili": "Dest. Yılı", "kayit_tarihi": "Kayıt Tarihi"}
        for col, text in headings.items(): self.report_tree.heading(col, text=text)

        col_widths = {"id": 50, "koy": 160, "tc_kimlik": 110, "dogum_tarihi": 100, "egitim_durumu": 100, "destekleme_yili": 80}
        for col, width in col_widths.items(): self.report_tree.column(col, width=width, anchor="center")
        self.report_tree.column("koy", anchor="w")

        self.report_tree.column("koy", anchor="w")
        self.report_tree.column("ad_soyad", anchor="w")
        self.report_tree.column("isletme_no", anchor="center")
        self.report_tree.column("kayit_tarihi", anchor="center")
        
        self.report_tree.grid(row=0, column=0, sticky="nsew")
        scrollbar = ctk.CTkScrollbar(tree_frame, command=self.report_tree.yview)
        scrollbar.grid(row=0, column=1, sticky="ns")
        self.report_tree.configure(yscrollcommand=scrollbar.set)
        report_button_frame = ctk.CTkFrame(frame)
        report_button_frame.grid(row=2, column=0, sticky="ew", pady=(10, 0))
        ctk.CTkButton(report_button_frame, text="Excel'e Aktar", command=self.export_to_excel).pack(side="left", padx=5)
        ctk.CTkButton(report_button_frame, text="Seçili Kaydı Sil", fg_color="red", command=self.delete_selected_application).pack(side="left", padx=5)
        ctk.CTkButton(report_button_frame, text="Yeniden Yazdır", command=self.reprint_selected_application).pack(side="right", padx=5)

    def create_yearly_graphics_page(self):
        frame = self.frames["Yıllık Grafikler"]
        frame.grid_rowconfigure(1, weight=1)
        frame.grid_columnconfigure(0, weight=1)
        filter_frame = ctk.CTkFrame(frame)
        filter_frame.grid(row=0, column=0, sticky="ew", pady=(0, 10))
        self.yearly_filter_entry = ctk.CTkEntry(filter_frame, placeholder_text="Köy, T.C. No veya Ad'a Göre Filtrele...")
        self.yearly_filter_entry.pack(side="left", fill="x", expand=True, padx=5, pady=5)
        self.yearly_filter_entry.bind("<KeyRelease>", self.handle_yearly_filter_keyrelease)
        tree_frame = ctk.CTkFrame(frame)
        tree_frame.grid(row=1, column=0, sticky="nsew")
        tree_frame.grid_rowconfigure(0, weight=1)
        tree_frame.grid_columnconfigure(0, weight=1)
        current_year = datetime.now().year
        self.years_columns = [str(current_year - i) for i in range(5)]
        base_columns = ("koy", "tc_kimlik", "ad_soyad")
        all_columns = base_columns + tuple(self.years_columns)
        self.yearly_tree = ttk.Treeview(tree_frame, columns=all_columns, show="headings")
        headings = {"koy": "Köy", "tc_kimlik": "T.C. Kimlik No", "ad_soyad": "Adı Soyadı"}
        for year in self.years_columns: headings[year] = f"{year} Yılı"
        for col, text in headings.items(): self.yearly_tree.heading(col, text=text)
        self.yearly_tree.column("koy", anchor="w", width=120)
        self.yearly_tree.column("tc_kimlik", anchor="center", width=110)
        self.yearly_tree.column("ad_soyad", anchor="w", width=200)
        for year in self.years_columns: self.yearly_tree.column(year, anchor="center", width=100)
        style = ttk.Style()
        style.map('Treeview', 
                 background=[('selected', '#3a7ebf')],
                 foreground=[('selected', 'white'), ('active', 'white')],
                 fieldbackground=[('active', '#1f538d')])
        style.map('Treeview.Heading',
                 background=[('active', '#1f538d')],
                 foreground=[('active', 'white')])
                 
        self.yearly_tree.grid(row=0, column=0, sticky="nsew")
        scrollbar = ctk.CTkScrollbar(tree_frame, command=self.yearly_tree.yview)
        scrollbar.grid(row=0, column=1, sticky="ns")
        self.yearly_tree.configure(yscrollcommand=scrollbar.set)

    def clean_nan(self, value): return "" if pd.isna(value) else str(value).strip()

    def update_countdown(self):
        """Geri sayım sayacını günceller ve süre dolduğunda uygulamayı kapatır."""
        if self.remaining_seconds <= 0:
            self.show_toast("Oturum süresi doldu. Program kapatılıyor.", "warning")
            self._after_id = self.after(2000, self.destroy)
            return
            
        minutes = int(self.remaining_seconds // 60)
        seconds = int(self.remaining_seconds % 60)
        milliseconds = int((self.remaining_seconds % 1) * 100)
        time_str = f"{minutes:02d}:{seconds:02d}.{milliseconds:02d}"
        
        if self.remaining_seconds <= 300:
            self.countdown_label.configure(text_color="#1E88E5")
        elif self.remaining_seconds <= 600:
            self.countdown_label.configure(text_color="#2196F3")
        else:
            self.countdown_label.configure(text_color="#64B5F6")
        
        self.countdown_label.configure(text=time_str)
        
        self.remaining_seconds -= 0.1
        
        self._after_id = self.after(100, self.update_countdown)
    
    def clear_basvuru_form(self):
        self.current_isletme_no = None
        for field, entry in self.form_entries.items():
            if field == "T.C. Kimlik No": entry.delete(0, 'end')
            else:
                entry.configure(state="normal")
                entry.delete(0, 'end')
                entry.configure(state="readonly")
                entry.unbind("<KeyRelease>")
                entry.unbind("<FocusOut>")
        
        if hasattr(self, "manual_entry_frame"):
            self.manual_entry_frame.grid_forget()
            if hasattr(self, "manual_tc_entry"):
                self.manual_tc_entry.delete(0, 'end')
                self.manual_tc_entry.unbind("<KeyRelease>")
                self.manual_tc_entry.unbind("<FocusOut>")
            if hasattr(self, "manual_isletme_entry"):
                self.manual_isletme_entry.delete(0, 'end')
                self.manual_isletme_entry.unbind("<KeyRelease>")
                self.manual_isletme_entry.unbind("<FocusOut>")
        
        self.year_combo.set(self.last_selected_year)
        if hasattr(self, "egitim_combo"):
            try:
                self.egitim_combo.set("Seçiniz...")
            except Exception:
                pass
        self.tc_entry.focus()

    def get_person_info_from_db(self, event=None):
        tc_no = self.tc_entry.get().strip()
        if not tc_no:
            self.show_toast("Lütfen bir T.C. Kimlik Numarası girin.", "warning")
            return
            
        if tc_no == "0":
            self.enable_manual_entry()
            return
            
        conn = sqlite3.connect("destekleme_veritabani.db")
        cursor = conn.cursor()
        cursor.execute("SELECT ad, soyad, isletme_no, ilce, koy, telefon, baba_adi, dogum_tarihi FROM isletme_bilgileri WHERE tc_kimlik = ?", (tc_no,))
        results = cursor.fetchall()
        conn.close()
        if not results:
            self.show_toast(f"'{tc_no}' T.C. No ile kayıtlı bir işletme bulunamadı.\nLütfen 'Hakkında' menüsünden güncel Excel dosyasını yükleyin.", "error")
            self.clear_basvuru_form()
            self.tc_entry.insert(0, tc_no)
            return
        if len(results) == 1: self.fill_form_with_data(results[0])
        else: self.open_business_selection_popup(results)

    def enable_manual_entry(self):
        for field, entry in self.form_entries.items():
            if field != "T.C. Kimlik No":
                entry.configure(state="normal")
                entry.delete(0, 'end')
                
                if field == "Telefon":
                    entry.bind("<KeyRelease>", self.format_phone_entry)
                else:
                    entry.bind("<KeyRelease>", self.convert_to_uppercase)
                
                if field == "Doğum Tarihi":
                    entry.bind("<FocusOut>", self.validate_birth_date)
                
        if not hasattr(self, "manual_entry_frame"):
            self.manual_entry_frame = ctk.CTkFrame(self.frames["Başvuru Kaydı"])
            self.manual_entry_frame.grid(row=3, column=0, sticky="ew", padx=10, pady=10)
            self.manual_entry_frame.grid_columnconfigure(3, weight=1)
            
            ctk.CTkLabel(self.manual_entry_frame, text="Manuel T.C. Kimlik No").grid(row=0, column=0, padx=(10, 5), pady=10, sticky="w")
            ctk.CTkLabel(self.manual_entry_frame, text=":").grid(row=0, column=1, padx=(0, 5), pady=10, sticky="w")
            self.manual_tc_entry = ctk.CTkEntry(self.manual_entry_frame)
            self.manual_tc_entry.grid(row=0, column=3, padx=(0,10), pady=10, sticky="ew")
            self.manual_tc_entry.bind("<FocusOut>", self.validate_tc_kimlik_no)
            
            ctk.CTkLabel(self.manual_entry_frame, text="İşletme No").grid(row=1, column=0, padx=(10, 5), pady=10, sticky="w")
            ctk.CTkLabel(self.manual_entry_frame, text=":").grid(row=1, column=1, padx=(0, 5), pady=10, sticky="w")
            self.manual_isletme_entry = ctk.CTkEntry(self.manual_entry_frame)
            self.manual_isletme_entry.grid(row=1, column=3, padx=(0,10), pady=10, sticky="ew")
            self.manual_isletme_entry.bind("<KeyRelease>", self.convert_to_uppercase)
            self.manual_isletme_entry.bind("<FocusOut>", self.check_isletme_no_length)
            
        else:
            self.manual_entry_frame.grid(row=3, column=0, sticky="ew", padx=10, pady=10)
            
        self.current_isletme_no = "MANUAL"
        self.show_toast("Manuel veri girişi modu etkinleştirildi.", "info")
        
    def to_upper_tr(self, text):
        return text.translate(str.maketrans({"i": "İ", "ı": "I"})).upper()
    
    def convert_to_uppercase(self, event):
        widget = event.widget
        text = widget.get()
        widget.delete(0, 'end')
        widget.insert(0, self.to_upper_tr(text))
    
    def handle_reports_filter_keyrelease(self, event):
        self.convert_to_uppercase(event)
        self.load_reports_data()
    
    def handle_yearly_filter_keyrelease(self, event):
        self.convert_to_uppercase(event)
        self.load_yearly_data()
    
    def check_isletme_no_length(self, event):
        isletme_no = self.manual_isletme_entry.get().strip()
        if len(isletme_no) != 14 and isletme_no:
            self.show_toast("İşletme No 14 haneli olmalıdır.", "warning")
            
    def validate_birth_date(self, event):
        date_field = event.widget
        date_text = date_field.get().strip()
        
        if not date_text:
            return
            
        import re
        if not re.match(r'^[0-9.]+$', date_text):
            self.show_toast("Doğum tarihi sadece sayı ve nokta içermelidir (gg.aa.yyyy).", "warning")
            date_field.delete(0, 'end')
            return
            
        parts = date_text.split('.')
        if len(parts) != 3 or len(parts[0]) != 2 or len(parts[1]) != 2 or len(parts[2]) != 4:
            self.show_toast("Doğum tarihi gg.aa.yyyy formatında olmalıdır.", "warning")
            date_field.delete(0, 'end')
            return
            
        try:
            day = int(parts[0])
            month = int(parts[1])
            year = int(parts[2])
            
            if not (1 <= day <= 31 and 1 <= month <= 12 and 1900 <= year <= datetime.now().year):
                raise ValueError("Geçersiz tarih değerleri")
                
            if month in [4, 6, 9, 11] and day > 30:
                raise ValueError("Bu ay 30 gün çeker")
            elif month == 2:
                is_leap = (year % 4 == 0 and year % 100 != 0) or (year % 400 == 0)
                if (is_leap and day > 29) or (not is_leap and day > 28):
                    raise ValueError("Şubat ayı için geçersiz gün")
                    
        except ValueError as e:
            self.show_toast(f"Geçersiz doğum tarihi: {e}", "warning")
            date_field.delete(0, 'end')
            
    def format_phone_entry(self, event):
        entry = event.widget
        # Readonly kontrolü: Normalde readonly ise değişiklik yapamayız,
        # ancak entry.get() ile değeri alıp manuel müdahale edebiliriz.
        # Fakat kullanıcı readonly alana zaten yazamaz.
        # Bu fonksiyon KeyRelease eventine bağlı olduğu için, kullanıcı bir şey yazdığında çalışır.
        # Kullanıcı readonly alana yazamaz, bu yüzden bu kontrol gereksiz olabilir ama
        # kod güvenliği için kalsın.
        if entry.cget("state") == "readonly": return

        value = entry.get()
        if not value: return
        
        # Sadece rakamları tut
        new_value = ''.join(filter(str.isdigit, value))
        
        # Baştaki 0'ı sil
        if new_value.startswith('0'):
            new_value = new_value[1:]
            
        # Max 10 hane
        if len(new_value) > 10:
            new_value = new_value[:10]
            
        # Eğer değer değiştiyse güncelle
        if value != new_value:
            entry.delete(0, 'end')
            entry.insert(0, new_value)

    def validate_phone_number(self, event=None):
        # Bu fonksiyon hem event handler hem de manuel validasyon için kullanılır
        phone_entry = self.form_entries["Telefon"]
        phone_text = phone_entry.get().strip()
        
        if not phone_text:
            return False, "Telefon numarası eksiktir."
            
        if not phone_text.isdigit():
             return False, "Telefon numarası sadece sayı içermelidir."

        if len(phone_text) != 10:
             return False, "Telefon numarası 10 haneli olmalıdır (başında 0 olmadan)."
             
        return True, ""
            
    def validate_tc_kimlik_no(self, event):
        tc_field = event.widget
        tc_text = tc_field.get().strip()
        
        if not tc_text:
            return
            
        if not tc_text.isdigit():
            self.show_toast("T.C. Kimlik No sadece sayı içermelidir.", "warning")
            tc_field.delete(0, 'end')
            return
            
        if len(tc_text) != 11:
            self.show_toast("T.C. Kimlik No 11 haneli olmalıdır.", "warning")
            tc_field.delete(0, 'end')
            return
    
    def fill_form_with_data(self, data):
        self.current_isletme_no = data[2]
        formatted_date = pd.to_datetime(data[7]).strftime('%d.%m.%Y') if data[7] and pd.notna(data[7]) else ''
        
        # Telefon verisini formatla (sadece rakam, baştaki 0'ı sil)
        phone_val = data[5] or ""
        phone_val = ''.join(filter(str.isdigit, str(phone_val)))
        if phone_val.startswith('0'): phone_val = phone_val[1:]
        
        field_data_map = {"İlçe": data[3], "Köy": data[4], "Adı Soyadı": f"{data[0] or ''} {data[1] or ''}".strip(), "Baba Adı": data[6], "Telefon": phone_val, "Doğum Tarihi": formatted_date}
        for field, entry in self.form_entries.items():
            if field != "T.C. Kimlik No":
                entry.configure(state="normal")
                entry.delete(0, 'end')
                entry.insert(0, field_data_map.get(field, ""))
                
                if field == "Telefon":
                    entry.configure(state="normal")
                else:
                    entry.configure(state="readonly")
                
        if hasattr(self, "manual_entry_frame"):
            self.manual_entry_frame.grid_forget()

    def open_business_selection_popup(self, results):
        popup = ctk.CTkToplevel(self)
        popup.title("İşletme Seç")
        popup.geometry("400x150")
        popup.transient(self)
        popup.grab_set()
        ctk.CTkLabel(popup, text="Bu kişiye ait birden fazla işletme bulundu.\nLütfen birini seçin:").pack(pady=10)
        display_values = [f"{res[2]} - {res[4]}" for res in results]
        combo = ctk.CTkComboBox(popup, values=display_values, state="readonly", width=300)
        combo.pack(pady=5)
        combo.set(display_values[0])
        def on_select():
            self.fill_form_with_data(results[display_values.index(combo.get())])
            popup.destroy()
        ctk.CTkButton(popup, text="Seç ve Doldur", command=on_select).pack(pady=10)

   

    def save_application(self):
        # Telefon validasyonu
        is_valid_phone, phone_msg = self.validate_phone_number()
        if not is_valid_phone:
             self.show_toast(phone_msg, "error")
             return

        ad_soyad = self.form_entries["Adı Soyadı"].get()
        selected_egitim = self.egitim_combo.get().strip() if hasattr(self, "egitim_combo") else ""
        if not selected_egitim or selected_egitim == "Seçiniz...":
            self.show_toast("Lütfen 'Eğitim Durumu' alanını seçiniz.", "warning")
            return
        
        if self.current_isletme_no == "MANUAL":
            manual_tc = self.manual_tc_entry.get().strip() if hasattr(self, "manual_tc_entry") else ""
            manual_isletme = self.manual_isletme_entry.get().strip() if hasattr(self, "manual_isletme_entry") else ""
            
            if not manual_tc:
                self.show_toast("Manuel T.C. Kimlik No alanını doldurunuz.", "warning")
                return
                
            if not manual_isletme:
                self.show_toast("İşletme No alanını doldurunuz.", "warning")
                return
                
            if len(manual_isletme) != 14:
                self.show_toast("İşletme No 14 haneli olmalıdır.", "warning")
                return
                
            self.current_isletme_no = manual_isletme
            tc_kimlik_no = manual_tc
        else:
            if not ad_soyad or not self.current_isletme_no:
                self.show_toast("Kaydetmeden önce bir kişi bilgisi getirmelisiniz.", "warning")
                return
            tc_kimlik_no = self.tc_entry.get().strip()

        try:
            self.clipboard_clear()
            self.clipboard_append(ad_soyad)
            self.update()
            self.show_toast(f"'{ad_soyad}' panoya kopyalandı.", "info")
        except Exception as e:
            self.show_toast(f"Pano hatası: {e}", "warning")

        destekleme_yili = int(self.year_combo.get())
        
        self.last_selected_year = str(destekleme_yili)
        try:
            with open("last_year.txt", "w") as f:
                f.write(self.last_selected_year)
        except Exception as e:
            print(f"Son seçilen yıl kaydedilirken hata oluştu: {e}")
            
        isletme_no_to_save = self.current_isletme_no

        conn = sqlite3.connect("destekleme_veritabani.db")
        cursor = conn.cursor()
        cursor.execute("SELECT id FROM basvuru_kayitlari WHERE tc_kimlik_no = ? AND destekleme_yili = ? AND isletme_no = ?", 
                       (tc_kimlik_no, destekleme_yili, isletme_no_to_save))
        mevcut_kayit = cursor.fetchone()
        conn.close()

        if mevcut_kayit:
            self.show_toast(f"Bu işletme ({isletme_no_to_save}) için {destekleme_yili} yılında zaten bir başvuru kaydı bulunmaktadır.", "warning")
            return

        try:
            data_to_save = {
                "tc_kimlik_no": tc_kimlik_no,
                "ad_soyad": ad_soyad,
                "isletme_no": isletme_no_to_save,
                "destekleme_yili": destekleme_yili,
                "kayit_tarihi": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                "ilce": self.form_entries["İlçe"].get(),
                "koy": self.form_entries["Köy"].get(),
                "baba_adi": self.form_entries["Baba Adı"].get(),
                "dogum_tarihi": self.form_entries["Doğum Tarihi"].get(),
                "telefon": self.form_entries["Telefon"].get(),
                "egitim_durumu": selected_egitim,
                "is_manual": self.current_isletme_no == "MANUAL"
            }
            conn = sqlite3.connect("destekleme_veritabani.db")
            cursor = conn.cursor()
            cursor.execute("PRAGMA table_info(basvuru_kayitlari)")
            columns = [info[1] for info in cursor.fetchall()]
            
            if 'baba_adi' not in columns:
                cursor.execute("ALTER TABLE basvuru_kayitlari ADD COLUMN baba_adi TEXT")
            if 'dogum_tarihi' not in columns:
                cursor.execute("ALTER TABLE basvuru_kayitlari ADD COLUMN dogum_tarihi TEXT")
            if 'telefon' not in columns:
                cursor.execute("ALTER TABLE basvuru_kayitlari ADD COLUMN telefon TEXT")
            if 'ilce' not in columns:
                cursor.execute("ALTER TABLE basvuru_kayitlari ADD COLUMN ilce TEXT")
            if 'koy' not in columns:
                cursor.execute("ALTER TABLE basvuru_kayitlari ADD COLUMN koy TEXT")
            if 'egitim_durumu' not in columns:
                cursor.execute("ALTER TABLE basvuru_kayitlari ADD COLUMN egitim_durumu TEXT")
            if 'is_manual' not in columns:
                cursor.execute("ALTER TABLE basvuru_kayitlari ADD COLUMN is_manual INTEGER")
                
            sql = """
                INSERT INTO basvuru_kayitlari 
                (tc_kimlik_no, ad_soyad, isletme_no, destekleme_yili, kayit_tarihi,
                baba_adi, dogum_tarihi, telefon, ilce, koy, egitim_durumu, is_manual) 
                VALUES (:tc_kimlik_no, :ad_soyad, :isletme_no, :destekleme_yili, :kayit_tarihi,
                :baba_adi, :dogum_tarihi, :telefon, :ilce, :koy, :egitim_durumu, :is_manual)
            """
            cursor.execute(sql, data_to_save)
            conn.commit()
            conn.close()
            self.show_toast("Başvuru başarıyla kaydedildi.", "success")
            self.clear_basvuru_form()
            self.load_reports_data()
        except Exception as e: self.show_toast(f"Kayıt sırasında bir hata oluştu: {e}", "error")

    def save_and_print_application(self):
        # Telefon validasyonu
        is_valid_phone, phone_msg = self.validate_phone_number()
        if not is_valid_phone:
             self.show_toast(phone_msg, "error")
             return

        ad_soyad = self.form_entries["Adı Soyadı"].get()
        selected_egitim = self.egitim_combo.get().strip() if hasattr(self, "egitim_combo") else ""
        if not selected_egitim or selected_egitim == "Seçiniz...":
            self.show_toast("Lütfen 'Eğitim Durumu' alanını seçiniz.", "warning")
            return
        
        if self.current_isletme_no == "MANUAL":
            manual_tc = self.manual_tc_entry.get().strip() if hasattr(self, "manual_tc_entry") else ""
            manual_isletme = self.manual_isletme_entry.get().strip() if hasattr(self, "manual_isletme_entry") else ""
            
            if not manual_tc:
                self.show_toast("Manuel T.C. Kimlik No alanını doldurunuz.", "warning")
                return
                
            if not manual_isletme:
                self.show_toast("İşletme No alanını doldurunuz.", "warning")
                return
                
            if len(manual_isletme) != 14:
                self.show_toast("İşletme No 14 haneli olmalıdır.", "warning")
                return
                
            self.current_isletme_no = manual_isletme
            tc_kimlik_no = manual_tc
        else:
            if not ad_soyad or not self.current_isletme_no:
                self.show_toast("Kaydetmeden ve yazdırmadan önce bir kişi bilgisi getirmelisiniz.", "warning")
                return
            tc_kimlik_no = self.tc_entry.get().strip()

        try:
            self.clipboard_clear()
            self.clipboard_append(ad_soyad)
            self.update()
            self.show_toast(f"'{ad_soyad}' panoya kopyalandı.", "info")
        except Exception as e:
            self.show_toast(f"Pano hatası: {e}", "warning")

        destekleme_yili = int(self.year_combo.get())
        
        self.last_selected_year = str(destekleme_yili)
        try:
            with open("last_year.txt", "w") as f:
                f.write(self.last_selected_year)
        except Exception as e:
            print(f"Son seçilen yıl kaydedilirken hata oluştu: {e}")

        isletme_no_to_save = self.current_isletme_no

        conn = sqlite3.connect("destekleme_veritabani.db")
        cursor = conn.cursor()
        cursor.execute("SELECT id FROM basvuru_kayitlari WHERE tc_kimlik_no = ? AND destekleme_yili = ? AND isletme_no = ?", 
                       (tc_kimlik_no, destekleme_yili, isletme_no_to_save))
        mevcut_kayit = cursor.fetchone()
        conn.close()

        if mevcut_kayit:
            self.show_toast(f"Bu işletme ({isletme_no_to_save}) için {destekleme_yili} yılında zaten bir başvuru kaydı bulunmaktadır.", "warning")
            return

        try:
            data_to_process = {
                "tc_kimlik_no": tc_kimlik_no,
                "ad_soyad": ad_soyad,
                "isletme_no": isletme_no_to_save,
                "destekleme_yili": destekleme_yili,
                "kayit_tarihi": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                "kaydeden_kullanici": self.current_user['username'],
                "ilce": self.form_entries["İlçe"].get(),
                "koy": self.form_entries["Köy"].get(),
                "baba_adi": self.form_entries["Baba Adı"].get(),
                "dogum_tarihi": self.form_entries["Doğum Tarihi"].get(),
                "telefon": self.form_entries["Telefon"].get(),
                "egitim_durumu": self.egitim_combo.get(),
                "is_manual": self.current_isletme_no == "MANUAL"
            }
            conn = sqlite3.connect("destekleme_veritabani.db")
            cursor = conn.cursor()
            
            cursor.execute("PRAGMA table_info(basvuru_kayitlari)")
            columns = [info[1] for info in cursor.fetchall()]
            
            if 'baba_adi' not in columns:
                cursor.execute("ALTER TABLE basvuru_kayitlari ADD COLUMN baba_adi TEXT")
            if 'dogum_tarihi' not in columns:
                cursor.execute("ALTER TABLE basvuru_kayitlari ADD COLUMN dogum_tarihi TEXT")
            if 'telefon' not in columns:
                cursor.execute("ALTER TABLE basvuru_kayitlari ADD COLUMN telefon TEXT")
            if 'ilce' not in columns:
                cursor.execute("ALTER TABLE basvuru_kayitlari ADD COLUMN ilce TEXT")
            if 'koy' not in columns:
                cursor.execute("ALTER TABLE basvuru_kayitlari ADD COLUMN koy TEXT")
                
            sql = """
                INSERT INTO basvuru_kayitlari 
                (tc_kimlik_no, ad_soyad, isletme_no, destekleme_yili, kayit_tarihi, kaydeden_kullanici,
                baba_adi, dogum_tarihi, telefon, ilce, koy, egitim_durumu, is_manual) 
                VALUES (:tc_kimlik_no, :ad_soyad, :isletme_no, :destekleme_yili, :kayit_tarihi, :kaydeden_kullanici,
                :baba_adi, :dogum_tarihi, :telefon, :ilce, :koy, :egitim_durumu, :is_manual)
            """
            cursor.execute(sql, data_to_process)
            conn.commit()
            conn.close()
            if self.generate_dilekce_pdf(data_to_process):
                self.show_toast("Başvuru kaydedildi ve dilekçe oluşturuldu.", "success")
                self.clear_basvuru_form()
                self.load_reports_data()
        except Exception as e: self.show_toast(f"Kayıt ve yazdırma sırasında bir hata oluştu: {e}", "error")

    def generate_dilekce_pdf(self, data):
        def sanitize_filename(name): return "".join(c for c in name if c not in '<>:"/\\|?*')
        initial_filename = f"{sanitize_filename(data.get('ad_soyad', 'isimsiz'))}_{sanitize_filename(data.get('koy', 'koy_yok'))}.pdf"
        file_path = filedialog.asksaveasfilename(defaultextension=".pdf", filetypes=[("PDF Dosyası", "*.pdf")], initialfile=initial_filename, title="Dilekçeyi Kaydet")
        if not file_path: return False
        try:
            try: pdfmetrics.registerFont(TTFont('Arial', 'C:/Windows/Fonts/Arial.ttf')); font_name = 'Arial'
            except: self.show_toast("Arial fontu bulunamadı. PDF'teki Türkçe karakterler düzgün görüntülenmeyebilir.", "warning"); font_name = 'Helvetica'
            c = canvas.Canvas(file_path, pagesize=A4); width, height = A4
            ilce_str = self.to_upper_tr(data.get('ilce', '').strip())
            is_manual = bool(data.get('is_manual', False))
            
            # Başlık oluştur
            if is_manual:
                pdf_title = "HAYVAN SAĞLIĞI YETİŞTİRİCİLİĞİ VE SU ÜRÜNLERİ ŞUBE MÜDÜRLÜĞÜNE"
            else:
                if not ilce_str:
                    pdf_title = "İLÇE TARIM VE ORMAN MÜDÜRLÜĞÜNE"
                elif ilce_str == "MERKEZ":
                    pdf_title = "HAYVAN SAĞLIĞI YETİŞTİRİCİLİĞİ VE SU ÜRÜNLERİ ŞUBE MÜDÜRLÜĞÜNE"
                else:
                    pdf_title = f"{ilce_str} İLÇE TARIM VE ORMAN MÜDÜRLÜĞÜNE"
            c.setFont(font_name, 12); c.drawCentredString(width / 2.0, height - 100, pdf_title)
            style = ParagraphStyle(name='Justified', fontName=font_name, fontSize=12, leading=18, alignment=TA_JUSTIFY, firstLineIndent=30)
            
            # --- DEĞİŞTİRİLEN BÖLÜM ---
            destekleme_yili = data.get('destekleme_yili', '...')
            isletme_no = data.get('isletme_no', '...')
            p_text = f"Sahibi olduğum {isletme_no} numaralı hayvancılık işletmemde {destekleme_yili} yılında doğan buzağılarım için, 2024-2026 Yıllarında Yapılacak Hayvancılık Desteklemelerine İlişkin Cumhurbaşkanı Kararı (Karar Sayısı: 8760) kapsamında {destekleme_yili} yılı büyükbaş hayvancılık desteklemelerinden yararlanmak istiyorum."
            
            p = Paragraph(p_text, style); p.wrapOn(c, width - 140, height); p.drawOn(c, 70, height - 220)
            
            # Gereğini arz ederim kısmı ayrı paragraf ve daha fazla girinti
            arz_text = "Gereğini arz ederim."
            arz_style = ParagraphStyle(name='Arz', fontName=font_name, fontSize=12, leading=18, alignment=TA_JUSTIFY, firstLineIndent=30)
            p_arz = Paragraph(arz_text, arz_style); p_arz.wrapOn(c, width - 140, height); p_arz.drawOn(c, 70, height - 260) # Y koordinatını ayarladık
            
            sig_text = f"{data.get('ad_soyad', 'Ad Soyad')}<br/>{datetime.now().strftime('%d.%m.%Y')}"
            sig_style = ParagraphStyle(name='Signature', fontName=font_name, fontSize=12, alignment=TA_RIGHT, leading=16)
            p_sig = Paragraph(sig_text, sig_style); p_sig.wrapOn(c, 300, 100); p_sig.drawOn(c, width - 70 - 300, height - 350)
            # İmza ekleme - italik ve silik
            c.saveState()
            try:
                # İtalik font kayıtlı değilse kaydet
                try:
                    pdfmetrics.registerFont(TTFont('Arial-Italic', 'C:/Windows/Fonts/Ariali.ttf'))
                    italic_font = 'Arial-Italic'
                except:
                    italic_font = font_name  # İtalik font bulunamazsa normal font kullan
                
                c.setFont(italic_font, 12)
                c.setFillColorRGB(0, 0, 0, 0.1)  # Silik siyah renk (0.3 opaklık)
                # Ad soyadın üstüne ve sağa yaslı imza koy
                c.translate(width - 110, height - 310)  # İmza pozisyonu - ad soyadın üstünde ve sağa yaslı
                c.rotate(15)  # İmzayı hafif eğik yapmak için
                c.drawString(0, 0, "İmza")
            except Exception as e:
                print(f"İmza eklenirken hata: {e}")
            finally:
                c.restoreState()
            y = height - 420
            details = {"Adresi": f": {data.get('koy', '')} / {data.get('ilce', '')}", "T.C. Kimlik No / Vergi No": f": {data.get('tc_kimlik_no', '')}", "Doğum Tarihi (Şahıslarda)": f": {data.get('dogum_tarihi', '')}", "Baba Adı (Şahıslarda)": f": {data.get('baba_adi', '')}", "Telefon Numarası": f": {data.get('telefon', '')}", "Eğitim Durumu": f": {data.get('egitim_durumu', 'Okuryazar')}"}
            for label, value in details.items(): c.drawString(70, y, label); c.drawString(240, y, value); y -= 25
            c.save()
            try: os.startfile(file_path)
            except AttributeError: webbrowser.open_new(r'file://' + os.path.abspath(file_path))
            return True
        except Exception as e: self.show_toast(f"PDF dosyası oluşturulurken bir hata oluştu: {e}", "error"); return False
            
    def reprint_selected_application(self):
        selected_item = self.report_tree.focus()
        if not selected_item:
            self.show_toast("Lütfen yeniden yazdırmak için bir kayıt seçin.", "warning")
            return
        item_values = self.report_tree.item(selected_item, "values")
        # Doğru sütun indeksleri: id(0), koy(1), tc_kimlik(2), dogum_tarihi(3), egitim_durumu(4), ad_soyad(5), isletme_no(6), destekleme_yili(7)
        tc_kimlik_no, ad_soyad, isletme_no = item_values[2], item_values[5], item_values[6]
        destekleme_yili = item_values[7]
        koy = item_values[1]
        
        conn = sqlite3.connect("destekleme_veritabani.db")
        cursor = conn.cursor()
        cursor.execute("SELECT ad, soyad, ilce, koy, telefon, baba_adi, dogum_tarihi FROM isletme_bilgileri WHERE tc_kimlik = ? AND isletme_no = ?", (tc_kimlik_no, isletme_no))
        person_data = cursor.fetchone()
        
        if person_data:
            ad, soyad, ilce, koy_db, telefon, baba_adi, dogum_tarihi = person_data
            formatted_date = pd.to_datetime(dogum_tarihi).strftime('%d.%m.%Y') if dogum_tarihi and pd.notna(dogum_tarihi) else ''
            
            # Eğitim durumu bilgisini veritabanından al
            cursor.execute("SELECT egitim_durumu FROM basvuru_kayitlari WHERE tc_kimlik_no = ? AND isletme_no = ? AND destekleme_yili = ?", 
                          (tc_kimlik_no, isletme_no, destekleme_yili))
            egitim_result = cursor.fetchone()
            egitim_durumu = egitim_result[0] if egitim_result and egitim_result[0] else "Okuryazar"
            
            data_to_print = {
                "tc_kimlik_no": tc_kimlik_no, 
                "ad_soyad": f"{ad or ''} {soyad or ''}".strip(), 
                "isletme_no": isletme_no, 
                "destekleme_yili": destekleme_yili, 
                "ilce": ilce, 
                "koy": koy_db if not koy else koy, 
                "telefon": telefon, 
                "baba_adi": baba_adi, 
                "dogum_tarihi": formatted_date,
                "egitim_durumu": egitim_durumu,
                "is_manual": False
            }
        else:
            cursor.execute("SELECT baba_adi, dogum_tarihi, telefon, is_manual, ilce, egitim_durumu FROM basvuru_kayitlari WHERE tc_kimlik_no = ? AND isletme_no = ? AND destekleme_yili = ?", 
                          (tc_kimlik_no, isletme_no, destekleme_yili))
            form_data = cursor.fetchone()
            
            is_manual = bool(form_data[3]) if form_data and len(form_data) > 3 else False
            ilce = form_data[4] if form_data and len(form_data) > 4 else ""
            egitim_durumu = form_data[5] if form_data and len(form_data) > 5 else "Okuryazar"
            
            data_to_print = {
                "tc_kimlik_no": tc_kimlik_no, 
                "ad_soyad": ad_soyad, 
                "isletme_no": isletme_no, 
                "destekleme_yili": destekleme_yili, 
                "ilce": ilce,
                "koy": koy,
                "telefon": form_data[2] if form_data and form_data[2] else "", 
                "baba_adi": form_data[0] if form_data and form_data[0] else "", 
                "dogum_tarihi": form_data[1] if form_data and form_data[1] else "",
                "egitim_durumu": egitim_durumu,
                "is_manual": is_manual 
            }
        
        conn.close()
        self.generate_dilekce_pdf(data_to_print)

    def load_reports_data(self):
        for item in self.report_tree.get_children(): self.report_tree.delete(item)
        filter_term = self.filter_entry.get().strip()
        conn = sqlite3.connect("destekleme_veritabani.db")
        
        query = """
            SELECT b.id, 
                CASE 
                    WHEN b.is_manual = 1 THEN COALESCE(b.koy, 'Manuel Kayıt') || ' / ' || COALESCE(b.ilce, 'MERKEZ')
                    ELSE COALESCE(b.koy, i.koy, 'Manuel Kayıt')
                END as koy_ilce, 
                b.tc_kimlik_no,
                CASE 
                    WHEN b.is_manual = 1 THEN COALESCE(b.dogum_tarihi, '')
                    ELSE COALESCE(i.dogum_tarihi, b.dogum_tarihi, '')
                END as dogum_tarihi,
                b.egitim_durumu,
                b.ad_soyad, 
                b.isletme_no, 
                b.destekleme_yili, 
                b.kayit_tarihi
            FROM basvuru_kayitlari AS b 
            LEFT JOIN isletme_bilgileri AS i ON b.tc_kimlik_no = i.tc_kimlik AND b.isletme_no = i.isletme_no
        """
        params = ()
        if filter_term:
            query += " WHERE (CASE WHEN b.is_manual = 1 THEN COALESCE(b.koy, 'Manuel Kayıt') || ' / ' || COALESCE(b.ilce, 'MERKEZ') ELSE COALESCE(b.koy, i.koy, 'Manuel Kayıt') END) LIKE ? OR b.tc_kimlik_no LIKE ? OR b.ad_soyad LIKE ? OR b.ilce LIKE ?"
            params = (f"%{filter_term}%", f"%{filter_term}%", f"%{filter_term}%", f"%{filter_term}%")
            
        query += " ORDER BY b.id DESC"
        
        records = conn.execute(query, params).fetchall()
        conn.close()
        for record in records:
            record_list = list(record)
            # Doğum tarihi formatını düzenle (3. index)
            if record_list[3]:
                try: 
                    # Eğer tarih formatı YYYY-MM-DD ise DD.MM.YYYY'ye çevir
                    if len(record_list[3]) == 10 and '-' in record_list[3]:
                        record_list[3] = datetime.strptime(record_list[3], "%Y-%m-%d").strftime("%d.%m.%Y")
                    elif len(record_list[3]) > 10:
                        record_list[3] = datetime.strptime(record_list[3], "%Y-%m-%d %H:%M:%S").strftime("%d.%m.%Y")
                except (ValueError, TypeError): 
                    pass
            # Kayıt tarihi formatını düzenle (8. index)
            if record_list[8]:
                try: record_list[8] = datetime.strptime(record_list[8], "%Y-%m-%d %H:%M:%S").strftime("%d.%m.%Y %H:%M")
                except (ValueError, TypeError): pass 
            if record_list[4]:
                record_list[4] = self.to_upper_tr(str(record_list[4]))
            self.report_tree.insert("", "end", values=tuple(record_list))

    def load_yearly_data(self):
        for item in self.yearly_tree.get_children(): self.yearly_tree.delete(item)
        filter_term = self.yearly_filter_entry.get().strip()
        case_statements = ", ".join([f"MAX(CASE WHEN b.destekleme_yili = '{year}' THEN b.kayit_tarihi ELSE NULL END)" for year in self.years_columns])
        conn = sqlite3.connect("destekleme_veritabani.db")
        
        query = f"""
            SELECT 
                CASE 
                    WHEN b.is_manual = 1 THEN COALESCE(b.koy, 'Manuel Kayıt') || ' / ' || COALESCE(b.ilce, 'MERKEZ')
                    ELSE COALESCE(b.koy, i.koy, 'Manuel Kayıt') || ' / ' || COALESCE(b.ilce, i.ilce, 'MERKEZ')
                END as koy_ilce, 
                b.tc_kimlik_no, 
                COALESCE(i.ad || ' ' || i.soyad, b.ad_soyad) AS ad_soyad, 
                {case_statements} 
            FROM basvuru_kayitlari AS b 
            LEFT JOIN isletme_bilgileri AS i ON i.tc_kimlik = b.tc_kimlik_no AND i.isletme_no = b.isletme_no
        """
        
        params = ()
        if filter_term:
            query += " WHERE ((CASE WHEN b.is_manual = 1 THEN COALESCE(b.koy, 'Manuel Kayıt') || ' / ' || COALESCE(b.ilce, 'MERKEZ') ELSE COALESCE(b.koy, i.koy, 'Manuel Kayıt') END) LIKE ? OR b.tc_kimlik_no LIKE ? OR b.ad_soyad LIKE ? OR b.ilce LIKE ?)"
            params = (f"%{filter_term}%", f"%{filter_term}%", f"%{filter_term}%", f"%{filter_term}%")
        
        query += " GROUP BY (CASE WHEN b.is_manual = 1 THEN COALESCE(b.koy, 'Manuel Kayıt') || ' / ' || COALESCE(b.ilce, 'MERKEZ') ELSE COALESCE(b.koy, i.koy, 'Manuel Kayıt') END), b.tc_kimlik_no, COALESCE(i.ad || ' ' || i.soyad, b.ad_soyad), b.isletme_no ORDER BY koy_ilce, ad_soyad"
        
        records = conn.execute(query, params).fetchall()
        conn.close()
    
        for record in records:
            row_values = list(record[:3])
            for date_val in record[3:]: 
                row_values.append(datetime.strptime(date_val, "%Y-%m-%d %H:%M:%S").strftime("%d.%m.%Y") if date_val else "Yok")
            self.yearly_tree.insert("", "end", values=tuple(row_values))

    def delete_selected_application(self):
        selected_item = self.report_tree.focus()
        if not selected_item:
            self.show_toast("Lütfen silmek için bir kayıt seçin.", "warning")
            return

        item_values = self.report_tree.item(selected_item, "values")
        record_id = item_values[0]
        record_owner_name = item_values[5]

        conn = sqlite3.connect("destekleme_veritabani.db")
        cursor = conn.cursor()
        cursor.execute("SELECT kayit_tarihi FROM basvuru_kayitlari WHERE id = ?", (record_id,))
        record_details = cursor.fetchone()
        conn.close()

        if not record_details:
            self.show_toast("Veritabanında silinecek kayıt bulunamadı.", "error")
            return

        kayit_tarihi_str = record_details[0]
        try:
            kayit_tarihi_dt = datetime.strptime(kayit_tarihi_str, "%Y-%m-%d %H:%M:%S")
        except (ValueError, TypeError):
             self.show_toast("Kaydın tarih formatı geçersiz, silinemiyor.", "error")
             return

        current_time = datetime.now()
        time_difference = current_time - kayit_tarihi_dt

        user_role = self.current_user['role']
        can_delete = False
        reason = ""

        if getattr(self, "is_admin", False):
            can_delete = True
        elif user_role == 'Admin':
            can_delete = True
        elif user_role == 'Yönetici':
            if time_difference <= timedelta(days=5):
                can_delete = True
            else:
                reason = "Yöneticiler sadece son 5 gün içinde eklenen kayıtları silebilir."
        elif user_role == 'Veri Giriş Görevlisi':
            if time_difference <= timedelta(hours=1):
                can_delete = True
            else:
                reason = "Kayıtları sadece eklendikten sonraki 1 saat içinde silebilirsiniz."
        else:
            reason = "Bu işlemi yapmak için yetkiniz bulunmamaktadır."

        if not can_delete:
            self.show_toast(reason, "error")
            return

        
        if messagebox.askyesno("Silme Onayı", f"'{record_owner_name}' adlı kişinin ID:{record_id} olan başvurusunu silmek istediğinizden emin misiniz?"):
            try:
                conn = sqlite3.connect("destekleme_veritabani.db")
                conn.execute("DELETE FROM basvuru_kayitlari WHERE id = ?", (record_id,))
                conn.commit()
                conn.close()
                self.load_reports_data()
                self.show_toast("Kayıt başarıyla silindi.", "success")
            except Exception as e:
                self.show_toast(f"Silme işlemi sırasında bir hata oluştu: {e}", "error")


    def export_to_excel(self):
        records = [self.report_tree.item(item)["values"] for item in self.report_tree.get_children()]
        if not records:
            self.show_toast("Dışa aktarılacak veri bulunmamaktadır.", "warning")
            return
        file_path = filedialog.asksaveasfilename(defaultextension=".xlsx", filetypes=[("Excel Dosyası", "*.xlsx")], initialfile="basvuru_raporu.xlsx")
        if not file_path: return
        try:
            
            df_columns = [self.report_tree.heading(c)['text'] for c in self.report_tree['columns']]
            pd.DataFrame(records, columns=df_columns).to_excel(file_path, index=False)
            self.show_toast(f"Rapor başarıyla kaydedildi ve açılıyor.", "success")
            
            # Excel dosyasını otomatik olarak aç
            try:
                os.startfile(file_path)
            except Exception as open_error:
                print(f"Excel dosyası açılırken hata oluştu: {open_error}")
                # Alternatif yöntem
                try:
                    webbrowser.open(file_path)
                except Exception as browser_error:
                    print(f"Dosya açma alternatif yöntemi de başarısız: {browser_error}")
                    
        except Exception as e: self.show_toast(f"Excel'e aktarım sırasında bir hata oluştu: {e}", "error")


    def load_excel_to_db(self):
        file_path = filedialog.askopenfilename(title="İşletme Veri Dosyasını Seçin", filetypes=(("Excel Dosyaları", "*.xlsx *.xls"),))
        if not file_path: return
        self.excel_status_label.configure(text="Yükleniyor, lütfen bekleyin...")
        self.update_idletasks()
        try:
            if file_path.lower().endswith('.xls'):
                df = pd.read_excel(file_path, header=None, dtype=str, engine='xlrd')
            else:
                df = pd.read_excel(file_path, header=None, dtype=str, engine='openpyxl')
                
            kayitlar = []
            for i, row in df.iterrows():
                # İşletme durumunu kontrol et (11. sütun)
                isletme_durumu = self.clean_nan(row.get(11)).lower()
                if "kapalı" in isletme_durumu:
                    continue
                if isletme_durumu not in ["aktif", "pasif"]:
                    continue

                kayitlar.append({
                    "tc_kimlik": self.clean_nan(row.get(17)), 
                    "isletme_no": f"{self.clean_nan(row.get(8))} {self.clean_nan(row.get(9))} {self.clean_nan(row.get(10))}".strip(), 
                    "ad": self.clean_nan(row.get(13)), 
                    "soyad": self.clean_nan(row.get(12)), 
                    "baba_adi": f"{self.clean_nan(row.get(15))} {self.clean_nan(row.get(16))}".strip(), 
                    "dogum_tarihi": self.clean_nan(row.get(14)), 
                    "ilce": f"{self.clean_nan(row.get(2))} {self.clean_nan(row.get(3))}".strip(), 
                    "koy": f"{self.clean_nan(row.get(4))} {self.clean_nan(row.get(5))} {self.clean_nan(row.get(6))}".strip(), 
                    "telefon": self.clean_nan(row.get(21))
                })

            kayitlar_to_insert = [k for k in kayitlar if k["tc_kimlik"] and k["isletme_no"]]
            if not kayitlar_to_insert: raise ValueError("Excel dosyasında işlenecek geçerli veri bulunamadı.")
            conn = sqlite3.connect("destekleme_veritabani.db")
            cursor = conn.cursor()
            cursor.execute("DELETE FROM isletme_bilgileri")
            cursor.executemany("INSERT INTO isletme_bilgileri (tc_kimlik, isletme_no, ad, soyad, baba_adi, dogum_tarihi, ilce, koy, telefon) VALUES (:tc_kimlik, :isletme_no, :ad, :soyad, :baba_adi, :dogum_tarihi, :ilce, :koy, :telefon)", kayitlar_to_insert)
            conn.commit()
            kayit_sayisi = cursor.rowcount
            conn.close()
            self.excel_status_label.configure(text=f"Başarılı! {kayit_sayisi} kayıt veritabanına eklendi.", text_color="green")
            self.show_toast(f"{kayit_sayisi} kayıt veritabanına başarıyla yüklendi.", "success")
        except Exception as e:
            self.excel_status_label.configure(text=f"Hata! Dosya işlenemedi.", text_color="red")
            self.show_toast(f"Excel dosyası işlenirken bir hata oluştu: {e}", "error")

if __name__ == "__main__":
    ctk.set_appearance_mode("Dark")
    ctk.set_default_color_theme("blue")
    setup_database()
    user_data = {"username": "KULLANICI", "role": "Veri Giriş Görevlisi"}
    app = App(user_info=user_data)
    app.mainloop()
