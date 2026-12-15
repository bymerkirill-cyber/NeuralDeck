import os
import sys
import json
import time
import math
import random
import re
import html
import shlex
import logging
import threading
import shutil
import hashlib
import difflib
import tempfile
import subprocess
import urllib.request
import urllib.error
import urllib.parse

try:
    import psutil
    HAS_PSUTIL = True
except Exception:
    HAS_PSUTIL = False

try:
    import markdown as _markdown_lib
    HAS_MARKDOWN = True
except Exception:
    HAS_MARKDOWN = False

from PyQt6.QtCore import (
    Qt, QTimer, QThread, pyqtSignal, QRectF, QSize, QPointF, QEvent,
    QPropertyAnimation
)
from PyQt6.QtGui import (
    QColor, QPainter, QLinearGradient, QRadialGradient, QPen,
    QIcon, QPixmap, QPainterPath, QFont, QPalette
)
from PyQt6.QtWidgets import (
    QApplication, QMainWindow, QWidget, QVBoxLayout, QHBoxLayout,
    QPushButton, QComboBox, QTextEdit, QTextBrowser, QLabel, QFrame,
    QSizePolicy, QFileDialog, QGridLayout, QProgressBar, QStackedWidget,
    QDialog, QLineEdit, QCheckBox, QSpinBox, QMessageBox,
    QTabWidget, QFormLayout, QScrollArea
)

APP_VERSION = "1.3.0"


def _app_dir():
    if getattr(sys, "frozen", False):
        return os.path.dirname(sys.executable)
    return os.path.dirname(os.path.abspath(__file__))


APP_DIR = _app_dir()


def _find_opencode_exe():
    """Найти opencode.exe рядом с приложением / в PATH (не зашивать чужой путь)."""
    candidates = [
        os.path.join(APP_DIR, "opencode.exe"),
        os.path.join(os.path.dirname(APP_DIR), "opencode.exe"),
        os.path.join(APP_DIR, "opencode"),
    ]
    for c in candidates:
        if os.path.isfile(c):
            return c
    found = shutil.which("opencode") or shutil.which("opencode.exe")
    return found or ""


OPENCODE_EXE = _find_opencode_exe() or os.path.join(APP_DIR, "opencode.exe")
DEFAULT_DIRECTORY = APP_DIR
CONFIG_PATH = os.path.join(APP_DIR, "config.json")
SESSIONS_PATH = os.path.join(APP_DIR, "chats.json")
DEFAULT_MODEL = "unlimited-ai/qwen3-coder:30b"

DEFAULT_CONFIG = {
    "model": DEFAULT_MODEL,
    "workdir": DEFAULT_DIRECTORY,
    "hub_url": "",
    "update_url": "https://api.github.com/repos/bymerkirill-cyber/NeuralDeck/releases/latest",
    "opencode_exe": OPENCODE_EXE,
    "api_key": "",
    "system_prompt": "",
    "animations": True,
    "fast_mode": False,
    "history_messages": 6,
    "font_size": 12,
    "accent_color": "blue",
    "show_time": True,
    "show_model_badge": True,
    "autoscroll": True,
    "filter_local_models": True,
    "auto_pick_best_model": True,
    "opencode_timeout": 300,
    "opencode_extra_args": "",
    "hide_console": True,
    "encoding": "utf-8",
    "max_attach_chars": 20000,
    "autosave_sessions": True,
    "max_sessions": 20,
    "auto_check_updates": True,
    "update_delay_sec": 2,
    "enable_hub": True,
    "proxy_url": "",
    "device_name": "MyPC",
    "access_code": "",
    "access_password": "",
    "groq_api_key": "",
    "log_level": "INFO",
    "allow_file_edits": True,
    "prefer_local_model": True,
    "confirm_remote_edits": True,
    "hub_skipped": False,
}

ACCENTS = {
    "blue": ("#0EA5E9", "#6366F1", "#38BDF8", "#818CF8"),
    "purple": ("#9333EA", "#DB2777", "#C084FC", "#F472B6"),
    "green": ("#059669", "#0EA5E9", "#34D399", "#38BDF8"),
    "amber": ("#D97706", "#DC2626", "#FBBF24", "#F87171"),
}

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")


def load_config():
    cfg = {}
    if os.path.exists(CONFIG_PATH):
        try:
            with open(CONFIG_PATH, "r", encoding="utf-8") as f:
                cfg = json.load(f)
        except Exception:
            cfg = {}
    if not re.fullmatch(r"ND-[A-F0-9]{8}", str(cfg.get("device_id", ""))):
        cfg["device_id"] = f"ND-{random.getrandbits(32):08X}"
    for k, v in DEFAULT_CONFIG.items():
        cfg.setdefault(k, v)
    # Пустой update_url в старом конфиге = «не задан»: подставляем встроенный GitHub URL,
    # иначе setdefault выше его не заполнит (ключ уже есть) и обновления не заработают.
    # Отключить проверки можно чекбоксом auto_check_updates в настройках.
    if not str(cfg.get("update_url", "")).strip():
        cfg["update_url"] = DEFAULT_CONFIG["update_url"]
    # Самолечение конфигов от чужих машин: битые абсолютные пути заменяем на найденные рядом.
    if not os.path.isfile(str(cfg.get("opencode_exe", ""))) and os.path.isfile(OPENCODE_EXE):
        cfg["opencode_exe"] = OPENCODE_EXE
    if not os.path.isdir(str(cfg.get("workdir", ""))):
        cfg["workdir"] = DEFAULT_DIRECTORY
    if not str(cfg.get("model", "")).strip():
        cfg["model"] = DEFAULT_MODEL
    try:
        with open(CONFIG_PATH, "w", encoding="utf-8") as f:
            json.dump(cfg, f, ensure_ascii=False, indent=2)
    except Exception:
        pass
    return cfg


CFG = load_config()
DEVICE_ID = str(CFG.get("device_id", "000000"))


def get_current_exe():
    if getattr(sys, "frozen", False):
        return sys.executable
    return None


def get_opener(proxy_url=""):
    if proxy_url:
        return urllib.request.build_opener(
            urllib.request.ProxyHandler({"http": proxy_url, "https": proxy_url})
        )
    return urllib.request.build_opener(urllib.request.ProxyHandler({}))


def short_model_name(full):
    if not full:
        return ""
    return full.split("/", 1)[1] if "/" in full else full


def pick_best_model(models):
    if not models:
        return DEFAULT_MODEL
    for token in ("30b", "32b", "32k", "70b"):
        for m in models:
            if token in m.lower():
                return m

    def score(name):
        nums = [int(x) for x in re.findall(r"(\d+)[bk]", name.lower())]
        return max(nums) if nums else 0

    return max(models, key=score)


def make_icon(name, color="#9AA7BD", size=20):
    pm = QPixmap(64, 64)
    pm.fill(Qt.GlobalColor.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    pen = QPen(QColor(color), 4.0, Qt.PenStyle.SolidLine,
               Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin)
    p.setPen(pen)
    p.setBrush(Qt.BrushStyle.NoBrush)

    if name == "copy":
        p.drawRoundedRect(QRectF(22, 22, 26, 26), 4, 4)
        path = QPainterPath()
        path.moveTo(16, 38)
        path.lineTo(16, 16)
        path.lineTo(38, 16)
        p.drawPath(path)
    elif name == "check":
        path = QPainterPath()
        path.moveTo(14, 34)
        path.lineTo(26, 46)
        path.lineTo(50, 18)
        p.drawPath(path)
    elif name == "refresh":
        p.drawArc(QRectF(14, 14, 36, 36), 120 * 16, 280 * 16)
        p.setBrush(QColor(color))
        p.setPen(Qt.PenStyle.NoPen)
        arrow = QPainterPath()
        arrow.moveTo(43, 9)
        arrow.lineTo(56, 21)
        arrow.lineTo(40, 25)
        arrow.closeSubpath()
        p.drawPath(arrow)
    elif name == "trash":
        p.drawLine(16, 20, 48, 20)
        p.drawLine(24, 20, 24, 14)
        p.drawLine(40, 20, 40, 14)
        p.drawLine(24, 14, 40, 14)
        p.drawRoundedRect(QRectF(20, 24, 24, 26), 3, 3)
        p.drawLine(28, 32, 28, 42)
        p.drawLine(36, 32, 36, 42)
    elif name == "attach":
        path = QPainterPath()
        path.moveTo(38, 22)
        path.lineTo(38, 42)
        path.quadTo(38, 50, 32, 50)
        path.quadTo(26, 50, 26, 42)
        path.lineTo(26, 20)
        path.quadTo(26, 14, 32, 14)
        path.quadTo(38, 14, 38, 20)
        path.lineTo(38, 34)
        p.drawPath(path)
    elif name == "send":
        path = QPainterPath()
        path.moveTo(32, 50)
        path.lineTo(32, 16)
        p.drawPath(path)
        p.drawLine(32, 16, 20, 28)
        p.drawLine(32, 16, 44, 28)
    elif name == "stop":
        p.setBrush(QColor(color))
        p.setPen(Qt.PenStyle.NoPen)
        p.drawRoundedRect(QRectF(18, 18, 28, 28), 5, 5)
    elif name == "folder":
        p.drawRoundedRect(QRectF(10, 20, 44, 28), 3, 3)
        path = QPainterPath()
        path.moveTo(10, 20)
        path.lineTo(10, 15)
        path.quadTo(10, 13, 12, 13)
        path.lineTo(24, 13)
        path.lineTo(28, 20)
        p.drawPath(path)
    elif name == "code":
        path = QPainterPath()
        path.moveTo(24, 20)
        path.lineTo(12, 32)
        path.lineTo(24, 44)
        path.moveTo(40, 20)
        path.lineTo(52, 32)
        path.lineTo(40, 44)
        path.moveTo(36, 16)
        path.lineTo(28, 48)
        p.drawPath(path)
    elif name == "bug":
        p.drawEllipse(QRectF(20, 22, 24, 24))
        p.drawLine(32, 16, 32, 22)
        p.drawLine(20, 28, 12, 22)
        p.drawLine(44, 28, 52, 22)
        p.drawLine(18, 36, 10, 36)
        p.drawLine(46, 36, 54, 36)
        p.drawLine(20, 44, 12, 50)
        p.drawLine(44, 44, 52, 50)
    elif name == "brain":
        p.drawEllipse(QRectF(14, 16, 36, 32))
        p.drawLine(32, 16, 32, 48)
        p.drawArc(QRectF(20, 24, 12, 12), 0, 180 * 16)
        p.drawArc(QRectF(32, 32, 12, 12), 180 * 16, 180 * 16)
    elif name == "settings":
        p.drawEllipse(QRectF(22, 22, 20, 20))
        for ang in range(0, 360, 45):
            rad = math.radians(ang)
            x1 = 32 + 15 * math.cos(rad)
            y1 = 32 + 15 * math.sin(rad)
            x2 = 32 + 21 * math.cos(rad)
            y2 = 32 + 21 * math.sin(rad)
            p.drawLine(int(x1), int(y1), int(x2), int(y2))

    p.end()
    return QIcon(pm)


ANSI_RE = re.compile(r"\x1B(?:[@-Z\\-_]|\[[0-?]*[ -/]*[@-~])")
RESIDUAL_RE = re.compile(r"\[[0-9;]{1,4}m")
HEADER_RE = re.compile(r"^\s*(?:>\s*)?(?:build|run|session)\s*[·•]\s*\S+.*$", re.IGNORECASE)


def strip_ansi(s):
    s = ANSI_RE.sub("", s)
    s = RESIDUAL_RE.sub("", s)
    return s


def is_noise_line(s):
    t = s.strip()
    if not t:
        return True
    if HEADER_RE.match(t):
        return True
    if t.startswith("<skill_content>") or t.startswith("</skill_content>"):
        return True
    if t.startswith("<skill>") or t.startswith("</skill>"):
        return True
    return False


STATUS_RULES = [
    (re.compile(r"\b(read|opening|cat\s|file_read)\b", re.IGNORECASE), "Читает файлы проекта…"),
    (re.compile(r"\b(write|creating|save file)\b", re.IGNORECASE), "Записывает файлы…"),
    (re.compile(r"\b(edit|patch|replace|update file)\b", re.IGNORECASE), "Редактирует файлы на диске…"),
    (re.compile(r"\b(bash|shell|cmd|powershell|execute)\b", re.IGNORECASE), "Выполняет команду…"),
    (re.compile(r"\b(grep|search|find)\b", re.IGNORECASE), "Ищет по проекту…"),
]
DEFAULT_STATUSES = ["Думает над задачей…", "Анализирует контекст…", "Формирует ответ…"]


def detect_status(line):
    for rx, label in STATUS_RULES:
        if rx.search(line):
            return label
    return None


def md_text_to_html(text, font_size=12):
    if HAS_MARKDOWN:
        try:
            out = _markdown_lib.markdown(
                text,
                extensions=["extra", "nl2br", "sane_lists"],
            )
            out = re.sub(
                r"<code>(.*?)</code>",
                lambda m: (
                    f'<span style="font-family:Consolas; font-size:{max(9, font_size-1)}pt; '
                    'color:#79C0FF;">' + m.group(1) + "</span>"
                ),
                out,
                flags=re.DOTALL,
            )
            return out
        except Exception:
            pass
    esc = html.escape(text).replace("\n", "<br>")
    esc = re.sub(r"\*\*(.+?)\*\*", r"<b>\1</b>", esc)
    esc = re.sub(
        r"`([^`]+)`",
        lambda m: (
            f'<span style="font-family:Consolas; font-size:{max(9, font_size-1)}pt; color:#79C0FF;">'
            + m.group(1) + "</span>"
        ),
        esc,
    )
    return f'<div style="color:#F0F4F8; font-family:Segoe UI; font-size:{font_size}pt;">' + esc + "</div>"


def code_card_html(code, lang, font_size=12):
    esc = html.escape(code)
    esc = esc.replace(" ", "&nbsp;").replace("\n", "<br>")
    lang_badge = (
        '<div style="color:#7DD3FC; font-family:Segoe UI; font-size:9pt; '
        'font-weight:700;">' + html.escape((lang or "CODE").upper()) + "</div>"
    )
    return (
        '<table width="100%" cellspacing="0" cellpadding="12" border="0" '
        'bgcolor="#0E1622" style="background-color:#0E1622; border-radius:12px;">'
        "<tr><td>" + lang_badge +
        f'<div style="font-family:Consolas; font-size:{max(9, font_size-1)}pt; color:#79C0FF;">'
        + esc + "</div>"
        "</td></tr></table>"
    )


def md_to_html(text, font_size=12):
    pattern = re.compile(r"```(\w+)?\s*\n?(.*?)```", re.DOTALL)
    parts = []
    pos = 0
    for m in pattern.finditer(text):
        pre = text[pos:m.start()].strip()
        if pre:
            parts.append(md_text_to_html(pre, font_size))
        lang = m.group(1) or ""
        code = m.group(2).rstrip("\n")
        parts.append(code_card_html(code, lang, font_size))
        pos = m.end()
    remainder = text[pos:].strip()
    if remainder:
        if remainder.startswith("```"):
            first_nl = remainder.find("\n")
            if first_nl != -1:
                lang = remainder[3:first_nl].strip()
                code = remainder[first_nl + 1:]
            else:
                lang = remainder[3:].strip()
                code = ""
            parts.append(code_card_html(code, lang, font_size))
        else:
            parts.append(md_text_to_html(remainder, font_size))
    return "".join(parts)


def build_user_html(text, ts=None, show_time=False, font_size=12):
    esc = html.escape(text).replace("\n", "<br>")
    time_html = ""
    if show_time and ts:
        time_html = (
            '<span style="color:#7C8AA5; font-family:Segoe UI; font-size:8pt;"> '
            + time.strftime("%H:%M", time.localtime(ts)) + "</span>"
        )
    return (
        '<table width="100%" cellspacing="0" cellpadding="0" border="0">'
        '<tr><td align="right">'
        '<table cellspacing="0" cellpadding="12" border="0" '
        'bgcolor="#17263F" style="background-color:#17263F; border-radius:14px;">'
        "<tr><td>"
        '<div style="color:#9AA7BD; font-family:Segoe UI; font-size:9pt; '
        'font-weight:600;">Вы' + time_html + "</div>"
        f'<div style="color:#F0F4F8; font-family:Segoe UI; font-size:{font_size}pt;">'
        + esc + "</div>"
        "</td></tr></table>"
        "</td></tr></table>"
    )


def build_ai_html(text, model, ts=None, show_time=False, show_model=True, font_size=12):
    body = md_to_html(text, font_size) if text and text.strip() else ""
    model_badge = ""
    if show_model and model:
        model_badge = (
            '<span style="background-color:#10233C; color:#7DD3FC; '
            'font-family:Segoe UI; font-size:9pt; font-weight:700;">'
            + "&nbsp;" + html.escape(model) + "&nbsp;</span>"
        )
    time_html = ""
    if show_time and ts:
        time_html = (
            '<span style="color:#7C8AA5; font-family:Segoe UI; font-size:8pt;"> '
            + time.strftime("%H:%M", time.localtime(ts)) + "</span>"
        )
    return (
        '<table width="100%" cellspacing="0" cellpadding="0" border="0">'
        '<tr><td align="left">'
        + model_badge + time_html +
        f'<div style="color:#F0F4F8; font-family:Segoe UI; font-size:{font_size}pt;">'
        + body + "</div>"
        "</td></tr></table>"
    )


class AIOrb(QWidget):
    def __init__(self, size=32, parent=None):
        super().__init__(parent)
        self._size = size
        self.setFixedSize(size, size)
        self.phase = 0.0
        self.active = False
        self.timer = QTimer(self)
        self.timer.timeout.connect(self._tick)
        self.timer.start(35)

    def _tick(self):
        speed = 0.14 if self.active else 0.03
        self.phase = (self.phase + speed) % (2 * math.pi)
        self.update()

    def set_active(self, active):
        self.active = active

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        w, h = self.width(), self.height()
        cx, cy = w / 2, h / 2
        scale = self._size / 56.0
        r = (15 if not self.active else 16 + 1.8 * math.sin(self.phase * 2)) * scale
        glow = QRadialGradient(cx, cy, r * 2.2)
        if self.active:
            glow.setColorAt(0, QColor(139, 92, 246, 220))
            glow.setColorAt(1, QColor(139, 92, 246, 0))
        else:
            glow.setColorAt(0, QColor(56, 189, 248, 160))
            glow.setColorAt(1, QColor(56, 189, 248, 0))
        p.setBrush(glow)
        p.setPen(Qt.PenStyle.NoPen)
        p.drawEllipse(QRectF(cx - r * 2, cy - r * 2, r * 4, r * 4))

        grad = QLinearGradient(cx - r, cy - r, cx + r, cy + r)
        if self.active:
            grad.setColorAt(0, QColor(99, 102, 241))
            grad.setColorAt(1, QColor(168, 85, 247))
        else:
            grad.setColorAt(0, QColor(30, 64, 175))
            grad.setColorAt(1, QColor(15, 23, 42))
        p.setPen(QPen(QColor(255, 255, 255, 40), 1.0 * scale))
        p.setBrush(grad)
        p.drawEllipse(QRectF(cx - r, cy - r, r * 2, r * 2))


class TypingDots(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFixedSize(48, 22)
        self._phase = 0
        self._timer = QTimer(self)
        self._timer.timeout.connect(self._tick)
        self._timer.start(260)

    def _tick(self):
        self._phase = (self._phase + 1) % 3
        self.update()

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        filled_count = self._phase + 1
        for i in range(3):
            x = 9 + i * 14
            y = 11
            if i < filled_count:
                p.setBrush(QColor("#79C0FF"))
                p.setPen(Qt.PenStyle.NoPen)
            else:
                p.setBrush(Qt.BrushStyle.NoBrush)
                p.setPen(QPen(QColor("#7C8AA5"), 1.8))
            p.drawEllipse(QPointF(x, y), 4.0, 4.0)


class ModernComboBox(QComboBox):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setMinimumHeight(32)

    def paintEvent(self, event):
        super().paintEvent(event)
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        w, h = self.width(), self.height()
        cx = w - 14
        cy = h / 2
        path = QPainterPath()
        path.moveTo(cx - 4, cy - 2)
        path.lineTo(cx + 4, cy - 2)
        path.lineTo(cx, cy + 3)
        path.closeSubpath()
        p.setBrush(QColor("#9AA7BD"))
        p.setPen(Qt.PenStyle.NoPen)
        p.drawPath(path)


class SessionTabButton(QFrame):
    clicked = pyqtSignal(int)
    close_requested = pyqtSignal(int)

    def __init__(self, idx, name, active=False):
        super().__init__()
        self._idx = idx
        self._active = active
        self.setObjectName("SessionTabButton")
        self.setFixedHeight(32)
        self.setCursor(Qt.CursorShape.PointingHandCursor)

        lay = QHBoxLayout(self)
        lay.setContentsMargins(12, 0, 4, 0)
        lay.setSpacing(4)

        self.name_lbl = QLabel(name)
        self.name_lbl.setStyleSheet(
            "color: #F0F4F8; font-size: 12px; font-weight: 600; background: transparent;"
        )
        self.name_lbl.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        lay.addWidget(self.name_lbl)

        self.btn_close = QPushButton("×")
        self.btn_close.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_close.setFixedSize(20, 20)
        self.btn_close.setStyleSheet(
            "QPushButton { background: transparent; color: #9AA7BD; "
            "border: none; border-radius: 4px; font-size: 14px; font-weight: 700; padding: 0; }"
            "QPushButton:hover { background: rgba(248,113,113,0.2); color: #FCA5A5; }"
        )
        self.btn_close.clicked.connect(lambda: self.close_requested.emit(self._idx))
        lay.addWidget(self.btn_close)

        self._apply_style()

    def _apply_style(self):
        if self._active:
            self.setStyleSheet(
                "QFrame#SessionTabButton { background: rgba(255,255,255,0.09); "
                "border: 1px solid rgba(56,189,248,0.35); border-radius: 10px; }"
            )
        else:
            self.setStyleSheet(
                "QFrame#SessionTabButton { background: transparent; border-radius: 10px; }"
            )

    def enterEvent(self, event):
        if not self._active:
            self.setStyleSheet(
                "QFrame#SessionTabButton { background: rgba(255,255,255,0.05); border-radius: 10px; }"
            )
        super().enterEvent(event)

    def leaveEvent(self, event):
        self._apply_style()
        super().leaveEvent(event)

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self.clicked.emit(self._idx)
        super().mousePressEvent(event)


class ThinkingCard(QFrame):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("ThinkingCard")
        self.setStyleSheet(
            "QFrame#ThinkingCard { "
            "background: qlineargradient(x1:0, y1:0, x2:1, y2:0, "
            "stop:0 #121A2A, stop:1 #171228); "
            "border: 1px solid rgba(56,189,248,0.28); border-radius: 14px; }"
        )
        lay = QHBoxLayout(self)
        lay.setContentsMargins(14, 10, 14, 10)
        lay.setSpacing(12)

        self.dots = TypingDots()
        lay.addWidget(self.dots, 0, Qt.AlignmentFlag.AlignVCenter)

        col = QVBoxLayout()
        col.setSpacing(2)
        self.status_lbl = QLabel(DEFAULT_STATUSES[0])
        self.status_lbl.setStyleSheet(
            "color: #F0F4F8; font-size: 13px; font-weight: 600;"
        )
        self.sub_lbl = QLabel("NeuralDeck обрабатывает запрос")
        self.sub_lbl.setStyleSheet("color: #7C8AA5; font-size: 11px;")
        col.addWidget(self.status_lbl)
        col.addWidget(self.sub_lbl)
        lay.addLayout(col, 1)

        self._idx = 0
        self._rotate_timer = QTimer(self)
        self._rotate_timer.timeout.connect(self._rotate)
        self._rotate_timer.start(2600)

    def _rotate(self):
        if not self.isVisible():
            return
        self._idx = (self._idx + 1) % len(DEFAULT_STATUSES)
        self.status_lbl.setText(DEFAULT_STATUSES[self._idx])

    def set_status(self, text):
        if not text:
            return
        self.status_lbl.setText(text)
        self._rotate_timer.stop()
        QTimer.singleShot(3500, self._resume)

    def _resume(self):
        if self.isVisible():
            self._rotate_timer.start(2600)

    def showEvent(self, event):
        super().showEvent(event)
        self._rotate_timer.start(2600)


class EmptyStateWidget(QWidget):
    prompt_chosen = pyqtSignal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFixedWidth(800)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(14)

        orb_row = QHBoxLayout()
        orb_row.addStretch(1)
        orb_row.addWidget(AIOrb(64))
        orb_row.addStretch(1)
        lay.addLayout(orb_row)

        title = QLabel("NeuralDeck")
        title.setAlignment(Qt.AlignmentFlag.AlignCenter)
        title.setStyleSheet(
            "font-size: 30px; font-weight: 800; color: #F0F4F8; letter-spacing: 0.5px;"
        )
        lay.addWidget(title)

        sub = QLabel("Локальные модели unlimited-ai · opencode.exe")
        sub.setAlignment(Qt.AlignmentFlag.AlignCenter)
        sub.setStyleSheet("font-size: 13px; color: #7C8AA5;")
        lay.addWidget(sub)

        grid = QGridLayout()
        grid.setSpacing(12)
        grid.setContentsMargins(0, 18, 0, 0)

        cards = [
            ("code", "Создать Python-скрипт",
             "Создай Python-скрипт, который "),
            ("folder", "Проверить файлы в папке",
             "Проверь файлы в рабочей папке проекта и кратко опиши, что в них находится."),
            ("bug", "Найти и исправить баги",
             "Найди баги в проекте рабочей папки и предложи исправления."),
            ("brain", "Объяснить архитектуру",
             "Объясни архитектуру проекта в рабочей папке."),
        ]
        for i, (icon_name, title_txt, prompt_val) in enumerate(cards):
            btn = QPushButton("  " + title_txt)
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            btn.setMinimumHeight(76)
            btn.setIcon(make_icon(icon_name, "#9AA7BD", 20))
            btn.setIconSize(QSize(20, 20))
            btn.setStyleSheet(
                "QPushButton { background: rgba(255,255,255,0.04); "
                "border: 1px solid rgba(148,163,184,0.16); border-radius: 16px; "
                "text-align: left; padding: 14px 16px; color: #F0F4F8; "
                "font-size: 13px; font-weight: 500; } "
                "QPushButton:hover { background: rgba(56,189,248,0.08); "
                "border-color: rgba(56,189,248,0.4); }"
            )
            btn.clicked.connect(
                lambda checked=False, p=prompt_val: self.prompt_chosen.emit(p)
            )
            grid.addWidget(btn, i // 2, i % 2)
        lay.addLayout(grid)
        lay.addStretch(1)


# ---------------- Файлы проекта: снапшот / бэкап / diff перед правками ИИ ----------------
_SKIP_DIRS = {
    ".git", "__pycache__", "node_modules", ".venv", "venv", "build", "dist",
    ".mypy_cache", ".pytest_cache", ".idea", ".vscode", "target", ".next",
}
_TEXT_EXTS = {
    ".txt", ".md", ".py", ".js", ".ts", ".tsx", ".jsx", ".json", ".html", ".htm",
    ".css", ".scss", ".xml", ".yml", ".yaml", ".toml", ".ini", ".cfg", ".conf",
    ".java", ".c", ".h", ".cpp", ".hpp", ".cs", ".go", ".rs", ".rb", ".php",
    ".sh", ".bat", ".ps1", ".sql", ".csv", ".log", ".vue", ".kt", ".swift",
    ".lua", ".pl", ".r", ".dart", ".scala", ".groovy", ".scss", ".less", "",
}


def _sha1_file(path):
    h = hashlib.sha1()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(65536), b""):
            h.update(block)
    return h.hexdigest()


def snapshot_project_files(root, max_files=20000):
    """relpath -> (size, mtime_ns, sha1|\"\"). sha1 только для файлов <= 2 МБ."""
    snap = {}
    if not root or not os.path.isdir(root):
        return snap
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = sorted(d for d in dirnames if d not in _SKIP_DIRS)
        for fn in sorted(filenames):
            if len(snap) >= max_files:
                return snap
            full = os.path.join(dirpath, fn)
            rel = os.path.relpath(full, root)
            try:
                st = os.stat(full)
                digest = _sha1_file(full) if st.st_size <= 2_000_000 else ""
                snap[rel] = (st.st_size, st.st_mtime_ns, digest)
            except Exception:
                continue
    return snap


def _changed_between(old, new):
    if old[0] != new[0]:
        return True
    if old[2] and new[2]:
        return old[2] != new[2]
    return old[1] != new[1]


def _read_text_capped(path, max_chars=20000):
    try:
        with open(path, "r", encoding="utf-8", errors="strict") as f:
            text = f.read(max_chars + 1)
        if "\x00" in text:
            return ""
        return text[:max_chars]
    except Exception:
        try:
            with open(path, "r", encoding="utf-8", errors="replace") as f:
                text = f.read(max_chars)
            return "" if "\x00" in text else text
        except Exception:
            return ""


def make_pre_edit_backup(root, before, max_total=100 * 1024 * 1024, max_file=5 * 1024 * 1024):
    """Копия файлов ДО запуска ИИ — для кнопки «Откатить».

    Копируются ВСЕ файлы (включая бинарные): иначе изменённый ИИ бинарник
    откатить было нечем, а диалог об этом молчал. Файлы больше max_file
    и сверх общего лимита в копию не попадают — diff_project_snapshots
    помечает их в no_backup, чтобы интерфейс честно предупредил.
    """
    backup_dir = tempfile.mkdtemp(prefix="neuraldeck_backup_")
    total = 0
    copied = 0
    for rel, (size, _mtime, _digest) in before.items():
        if size > max_file or total + size > max_total:
            continue
        src = os.path.join(root, rel)
        dst = os.path.join(backup_dir, rel)
        try:
            os.makedirs(os.path.dirname(dst), exist_ok=True)
            shutil.copy2(src, dst)
            total += size
            copied += 1
        except Exception:
            continue
    return backup_dir if copied else ""


def diff_project_snapshots(root, before, after, backup_dir="", max_diff_chars=30000):
    changes = []
    no_backup = []
    diff_parts = []
    used = 0
    for rel in sorted(set(before) | set(after)):
        if rel not in before:
            action = "created"
        elif rel not in after:
            action = "deleted"
        elif _changed_between(before[rel], after[rel]):
            action = "modified"
        else:
            continue
        changes.append({"path": rel, "action": action})
        if action in ("modified", "deleted"):
            bak_file = os.path.join(backup_dir, rel) if backup_dir else ""
            if not bak_file or not os.path.isfile(bak_file):
                no_backup.append(rel)
        if used >= max_diff_chars:
            continue
        ext = os.path.splitext(rel)[1].lower()
        if ext not in _TEXT_EXTS:
            line = f"[{action}] {rel} (бинарный/большой файл, diff не показан)\n"
            diff_parts.append(line)
            used += len(line)
            continue
        old_text = ""
        if action in ("modified", "deleted") and backup_dir:
            old_text = _read_text_capped(os.path.join(backup_dir, rel), 8000)
        new_text = ""
        if action in ("modified", "created"):
            new_text = _read_text_capped(os.path.join(root, rel), 8000)
        if not old_text and not new_text:
            continue
        delta = "\n".join(difflib.unified_diff(
            old_text.splitlines(), new_text.splitlines(),
            fromfile=f"a/{rel}", tofile=f"b/{rel}", lineterm="",
        ))
        if delta:
            delta = delta[: max(0, max_diff_chars - used)]
            diff_parts.append(delta + "\n")
            used += len(delta)
    return {"changes": changes, "diff": "".join(diff_parts),
            "backup_dir": backup_dir, "no_backup": no_backup}


def restore_project_backup(root, backup_dir, changes):
    """Откат: created — удалить, modified/deleted — вернуть из бэкапа.

    Контейнмент проверяется по realpath: abspath не раскрывает симлинки/джанкшены
    внутри проекта, и откат мог бы записать файл наружу, следуя за линком.
    """
    restored = 0
    root_abs = os.path.realpath(root)
    bak_root = os.path.realpath(backup_dir) if backup_dir else ""
    for ch in changes or []:
        rel = ch.get("path", "")
        if not rel:
            continue
        dest = os.path.realpath(os.path.join(root_abs, rel))
        try:
            if os.path.commonpath([root_abs, dest]) != root_abs:
                continue
        except ValueError:
            continue
        try:
            if ch.get("action") == "created":
                if os.path.isfile(dest):
                    os.remove(dest)
                    restored += 1
                # Подчистить пустые папки, созданные вместе с файлом (до корня проекта).
                parent = os.path.dirname(dest)
                while parent and parent != root_abs:
                    try:
                        os.rmdir(parent)
                    except OSError:
                        break
                    parent = os.path.dirname(parent)
                continue
            if not bak_root:
                continue
            bak = os.path.realpath(os.path.join(bak_root, rel))
            try:
                if os.path.commonpath([bak_root, bak]) != bak_root:
                    continue
            except ValueError:
                continue
            if os.path.isfile(bak) and not os.path.isdir(dest):
                os.makedirs(os.path.dirname(dest), exist_ok=True)
                shutil.copy2(bak, dest)
                restored += 1
        except Exception:
            continue
    return restored


def _open_folder_quiet(folder):
    try:
        if os.name == "nt":
            os.startfile(folder)
        else:
            subprocess.Popen(["xdg-open", folder])
    except Exception:
        pass


class OpenCodeWorker(QThread):
    chunk = pyqtSignal(str)
    status = pyqtSignal(str)
    done = pyqtSignal(str, bool, float)
    files_changed = pyqtSignal(object)

    def __init__(self, prompt, model, workdir, history="", exe=None,
                 timeout=300, extra_args="", hide_console=True, encoding="utf-8",
                 allow_edits=True, attach_files=None):
        super().__init__()
        self.prompt = prompt
        self.model = model
        self.workdir = workdir
        self.history = history
        self.exe = exe or OPENCODE_EXE
        self.timeout = max(5, int(timeout or 300))
        self.extra_args = extra_args or ""
        self.hide_console = hide_console
        self.encoding = encoding or "utf-8"
        self.allow_edits = bool(allow_edits)
        self.attach_files = [p for p in (attach_files or []) if p and os.path.isfile(p)]
        self._proc = None
        self._stop = False
        self._timed_out = False

    def _timeout_stop(self):
        self._timed_out = True
        self.stop()

    def stop(self):
        self._stop = True
        if self._proc is not None:
            try:
                if os.name == "nt":
                    subprocess.run(
                        f"taskkill /F /T /PID {self._proc.pid}",
                        shell=True,
                        stdout=subprocess.DEVNULL,
                        stderr=subprocess.DEVNULL,
                    )
                else:
                    self._proc.terminate()
            except Exception:
                pass

    def run(self):
        start_t = time.monotonic()
        full_prompt = self.prompt
        if self.history.strip():
            full_prompt = (
                "Контекст предыдущего диалога:\n"
                + self.history
                + "\n\nНовый запрос: "
                + self.prompt
            )
        if self.allow_edits:
            full_prompt += (
                "\n\n[NeuralDeck] Ты выполняешься локально в рабочей папке проекта: "
                f"{self.workdir}\n"
                "Тебе разрешено ЧИТАТЬ, СОЗДАВАТЬ и РЕДАКТИРОВАТЬ файлы в этой папке "
                "напрямую своими инструментами. Категорически запрещено изменять "
                "файлы вне этой рабочей папки. Команды оболочки (bash) запрещены — "
                "используй только файловые инструменты. Если пользователь просит исправить, "
                "создать или изменить файл — обязательно сделай это на диске, а не "
                "только в тексте ответа. В конце кратко перечисли изменённые файлы."
            )
        env = os.environ.copy()
        env["NO_COLOR"] = "1"
        env["TERM"] = "dumb"
        env["PYTHONIOENCODING"] = self.encoding
        if self.allow_edits:
            # Конфайнмент opencode рабочей папкой: external_directory=deny закрывает
            # файловые инструменты, bash=deny — оболочку (иначе модель обходит запрет
            # через `echo > C:\outside\file`; проверено вживую на opencode v2.3.2).
            # --standalone нужен, чтобы свежий сервер прочитал OPENCODE_CONFIG_CONTENT,
            # а не уже запущенный фоновый сервис со старой конфигурацией.
            _raw_cfg = (env.get("OPENCODE_CONFIG_CONTENT") or "").strip()
            _inline_cfg = {}
            try:
                _parsed = json.loads(_raw_cfg) if _raw_cfg else {}
                if isinstance(_parsed, dict):
                    _inline_cfg = _parsed
            except Exception:
                _inline_cfg = {}
            if _inline_cfg or not _raw_cfg:
                _perm = _inline_cfg.get("permission")
                if not isinstance(_perm, dict):
                    _perm = {}
                    _inline_cfg["permission"] = _perm
                _perm.setdefault("external_directory", "deny")
                _perm.setdefault("bash", "deny")
                env["OPENCODE_CONFIG_CONTENT"] = json.dumps(_inline_cfg)
        api_key = CFG.get("api_key", "")
        if api_key:
            env["OPENCODE_API_KEY"] = api_key

        creationflags = 0
        if os.name == "nt" and self.hide_console:
            creationflags = 0x08000000

        args = [self.exe, "run", full_prompt, "--model", self.model]
        for _p in self.attach_files:
            args.extend(["--file", _p])
        if self.allow_edits:
            # Без --auto opencode в неинтерактивном run запрещает правки файлов.
            args.append("--auto")
            # --standalone: отдельный сервер вместо фонового сервиса, иначе
            # OPENCODE_CONFIG_CONTENT (deny external_directory) не применяется.
            args.append("--standalone")
        if self.extra_args.strip():
            try:
                args.extend(shlex.split(self.extra_args, posix=False))
            except Exception:
                pass

        # None = снапшот не снят (diff невозможен). Пустой {} — валидный снапшот
        # пустого проекта: раньше он был falsy, и созданные ИИ файлы не отслеживались.
        before_snap = None
        backup_dir = ""
        if self.allow_edits:
            try:
                self.status.emit("Проверяю файлы проекта перед правками…")
                before_snap = snapshot_project_files(self.workdir)
                backup_dir = make_pre_edit_backup(self.workdir, before_snap)
            except Exception:
                before_snap, backup_dir = None, ""

        collected = []
        timer = None
        try:
            self._proc = subprocess.Popen(
                args,
                cwd=self.workdir,
                env=env,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
                encoding=self.encoding,
                errors="replace",
                bufsize=1,
                creationflags=creationflags,
            )
            timer = threading.Timer(self.timeout, self._timeout_stop)
            timer.daemon = True
            timer.start()
            for raw in iter(self._proc.stdout.readline, ""):
                if self._stop:
                    break
                line = strip_ansi(raw).rstrip("\r\n")
                if is_noise_line(line):
                    continue
                collected.append(line)
                self.chunk.emit(line + "\n")
                st = detect_status(line)
                if st:
                    self.status.emit(st)
            returncode = self._proc.wait()
            elapsed = time.monotonic() - start_t
            if self.allow_edits and before_snap is not None:
                try:
                    self.status.emit("Проверяю, какие файлы изменил ИИ…")
                    after_snap = snapshot_project_files(self.workdir)
                    report = diff_project_snapshots(self.workdir, before_snap,
                                                    after_snap, backup_dir)
                    if report.get("changes"):
                        self.files_changed.emit(report)
                except Exception:
                    pass
            if self._timed_out:
                final = (f"Таймаут {self.timeout} сек. Генерация остановлена.\n\n"
                         + "\n".join(collected)).strip()
                self.done.emit(final, False, elapsed)
                return
            final = "\n".join(collected).strip() or "Модель не выдала текст."
            ok = not self._stop and returncode in (0, None)
            if returncode not in (0, None):
                final = f"[opencode завершился с кодом {returncode}]\n" + final
            self.done.emit(final, ok, elapsed)
        except Exception as e:
            self.done.emit(
                f"Ошибка запуска opencode.exe: {e}", False,
                time.monotonic() - start_t,
            )
        finally:
            if timer is not None:
                timer.cancel()
            self._proc = None


# Ключ в код не зашиваем: Groq-fallback работает только со своим ключом из настроек.
_GROQ_API_KEY_DEFAULT = ""
_GROQ_MODEL_DEFAULT = "openai/gpt-oss-120b"


def groq_fallback(prompt, api_key=""):
    """Отправить промпт в Groq (бесплатный OpenAI-совместимый API). Возвращает текст или None."""
    key = (api_key or _GROQ_API_KEY_DEFAULT or "").strip()
    if not key:
        return None
    import json as _json
    import urllib.request as _ur
    payload = {
        "model": _GROQ_MODEL_DEFAULT,
        "messages": [
            {"role": "system", "content": "Ты полезный ИИ-ассистент. Отвечай на языке пользователя, кратко и по делу."},
            {"role": "user", "content": prompt},
        ],
        "temperature": 0.7,
        "max_tokens": 2048,
    }
    data = _json.dumps(payload).encode("utf-8")
    req = _ur.Request(
        "https://api.groq.com/openai/v1/chat/completions",
        data=data,
        headers={
            "Content-Type": "application/json",
            "Authorization": f"Bearer {key}",
            "User-Agent": "NeuralDeck/1.0",
        },
        method="POST",
    )
    try:
        with _ur.urlopen(req, timeout=45) as resp:
            obj = _json.loads(resp.read().decode("utf-8", errors="replace"))
        return obj["choices"][0]["message"]["content"].strip()
    except Exception:
        return None


class RemoteChatWorker(QThread):
    chunk = pyqtSignal(str)
    status = pyqtSignal(str)
    done = pyqtSignal(str, bool, float)

    def __init__(self, hub_url, access_code, access_password, prompt, model, proxy_url="", groq_key=""):
        super().__init__()
        self.hub_url = (hub_url or "").rstrip("/")
        self.access_code = access_code
        self.access_password = access_password
        self.prompt = prompt
        self.model = model
        self.proxy_url = proxy_url
        self.groq_key = groq_key
        self._stop = False

    def stop(self):
        self._stop = True

    def _try_groq(self, start_t, reason):
        self.status.emit("Локальный ИИ недоступен — пробую Groq...")
        text = groq_fallback(self.prompt, api_key=self.groq_key)
        if text:
            out = f"🌐 Локальный ИИ недоступен ({reason}). Ответ через Groq:\n\n{text}"
            self.chunk.emit(out)
            self.done.emit(out, True, time.monotonic() - start_t)
            return True
        return False

    def run(self):
        start_t = time.monotonic()
        if not self.hub_url:
            if self._try_groq(start_t, "локальный opencode не найден"):
                return
            self.done.emit("Нет ни хаба, ни локального opencode, и Groq не ответил.", False, time.monotonic() - start_t)
            return
        try:
            opener = get_opener(self.proxy_url)
            payload = json.dumps({
                "prompt": self.prompt,
                "model": self.model,
                "access_code": self.access_code,
                "access_password": self.access_password,
            }).encode("utf-8")
            req = urllib.request.Request(
                f"{self.hub_url}/api/chat",
                data=payload,
                headers={"Content-Type": "application/json", "User-Agent": "NeuralDeck"},
                method="POST",
            )
            with opener.open(req, timeout=300) as resp:
                data = json.loads(resp.read().decode("utf-8"))
            text = data.get("response", "") or "Пустой ответ от хаба"
            self.chunk.emit(text)
            self.done.emit(text, True, time.monotonic() - start_t)
        except urllib.error.HTTPError as e:
            if e.code == 403:
                self.done.emit("Неверный код доступа или пароль.", False, time.monotonic() - start_t)
                return
            if self._try_groq(start_t, f"HTTP {e.code}"):
                return
            self.done.emit(f"Ошибка хаба: HTTP {e.code}", False, time.monotonic() - start_t)
        except Exception as e:
            if self._try_groq(start_t, f"{e}"):
                return
            self.done.emit(f"Ошибка соединения с хабом: {e}", False, time.monotonic() - start_t)


class ModelsWorker(QThread):
    loaded = pyqtSignal(list, str)

    def __init__(self, exe, workdir, filter_local=True):
        super().__init__()
        self.exe = exe
        self.workdir = workdir
        self.filter_local = filter_local

    def run(self):
        try:
            res = subprocess.run(
                [self.exe, "models"],
                capture_output=True, text=True, encoding="utf-8", errors="replace",
                timeout=30, cwd=self.workdir,
                creationflags=(0x08000000 if os.name == "nt" else 0),
            )
            if res.returncode != 0:
                err = (res.stderr or res.stdout or "").strip()[:200]
                self.loaded.emit([], err or "OpenCode вернул ошибку")
                return
            lines = [line.strip() for line in res.stdout.splitlines() if line.strip()]
            if self.filter_local:
                models = [m for m in lines if m.startswith("unlimited-ai/")]
            else:
                models = [m for m in lines if not m.startswith(">")]
            self.loaded.emit(models, "")
        except subprocess.TimeoutExpired:
            self.loaded.emit([], "OpenCode не ответил за 30 секунд")
        except FileNotFoundError:
            self.loaded.emit([], "opencode.exe не найден")
        except Exception as e:
            self.loaded.emit([], str(e))


class UpdateWorker(QThread):
    update_available = pyqtSignal(dict)
    update_checked = pyqtSignal(bool, str)

    def __init__(self, url, current_version, proxy_url=""):
        super().__init__()
        self.url = url
        self.current_version = current_version
        self.proxy_url = proxy_url

    def _version_newer(self, latest, current):
        def _vt(v):
            nums = [int(x) for x in re.findall(r"\d+", str(v))[:4]]
            return tuple(nums + [0] * (4 - len(nums)))
        try:
            return _vt(latest) > _vt(current)
        except Exception:
            return latest != current

    @staticmethod
    def _is_local_host(host):
        h = (host or "").lower()
        if h in ("localhost", "::1") or h.startswith("127.") or h.startswith("192.168.") or h.startswith("10."):
            return True
        if h.startswith("172."):
            try:
                return 16 <= int(h.split(".")[1]) <= 31
            except Exception:
                return False
        return False

    def run(self):
        if not self.url:
            self.update_checked.emit(False, "URL обновления не задан")
            return
        try:
            opener = get_opener(self.proxy_url)
            req = urllib.request.Request(
                self.url,
                headers={
                    "User-Agent": f"NeuralDeck/{self.current_version}",
                    "Accept": "application/vnd.github+json",
                }
            )
            with opener.open(req, timeout=15) as resp:
                try:
                    data = json.loads(resp.read().decode("utf-8"))
                except Exception:
                    self.update_checked.emit(False, "По Update URL пришёл не JSON (нужен manifest типа version.json или ответ GitHub API)")
                    return
            if not isinstance(data, dict):
                self.update_checked.emit(False, "Некорректный ответ сервера обновлений")
                return

            # Поддерживаются два формата:
            # 1) GitHub Releases API: {tag_name, body, assets:[{name, browser_download_url, digest}]}
            # 2) Собственный manifest (version.json): {version, url, sha256, notes}
            latest = str(data.get("tag_name") or data.get("version") or "").strip().lstrip("v")
            notes = str(data.get("body") or data.get("notes") or "").strip()
            sha256 = str(data.get("sha256") or "").strip().lower()
            dl_url = ""
            exe_assets = []
            for a in data.get("assets", []) or []:
                name = str(a.get("name", "")).lower()
                if name.endswith(".exe"):
                    exe_assets.append(a)
            chosen = None
            for a in exe_assets:
                if "neuraldeck" in str(a.get("name", "")).lower():
                    chosen = a
                    break
            if chosen is None and exe_assets:
                chosen = exe_assets[0]
            if chosen is not None:
                dl_url = str(chosen.get("browser_download_url", "") or "")
                digest = str(chosen.get("digest", "") or "").strip().lower()
                if digest.startswith("sha256:"):
                    sha256 = digest[len("sha256:"):].strip()
            if not dl_url:
                # Манифест: прямой URL на .exe. Произвольный assets[0] больше НЕ берём:
                # раньше туда мог попасть zip/прочий файл, и он ставился как NeuralDeck.exe.
                dl_url = str(data.get("url") or "").strip()

            if not latest or not dl_url:
                self.update_checked.emit(False, "В релизе/манифесте не найден .exe, версия или поле url")
                return

            parsed = urllib.parse.urlparse(dl_url)
            if parsed.scheme not in ("http", "https"):
                self.update_checked.emit(False, f"Недопустимая схема URL загрузки: {parsed.scheme or '(пусто)'}")
                return
            if parsed.scheme == "http" and not self._is_local_host(parsed.hostname):
                self.update_checked.emit(False, "Скачивание обновления по http заблокировано (нужен https или локальная сеть)")
                return

            if self._version_newer(latest, self.current_version):
                self.update_available.emit({
                    "version": latest,
                    "url": dl_url,
                    "sha256": sha256,
                    "notes": notes,
                })
                self.update_checked.emit(True, f"Доступна версия {latest}")
            else:
                self.update_checked.emit(False, f"Установлена последняя версия ({self.current_version})")
        except urllib.error.HTTPError as e:
            self.update_checked.emit(False, f"Сервер обновлений: HTTP {e.code}")
        except Exception as e:
            self.update_checked.emit(False, f"Ошибка проверки: {e}")


class DownloadWorker(QThread):
    progress = pyqtSignal(int)
    done = pyqtSignal(str, bool, str)

    def __init__(self, url, dest_path, proxy_url="", expected_sha256=""):
        super().__init__()
        self.url = url
        self.dest_path = dest_path
        self.proxy_url = proxy_url
        self.expected_sha256 = str(expected_sha256 or "").strip().lower()
        self._stop = False

    def stop(self):
        self._stop = True

    def run(self):
        # Раньше stop() прерывал цикл, но done(True) эмитился безусловно:
        # частичный файл уходил в установку и приложение ломалось.
        # Теперь успех — только при полной загрузке, заголовке MZ и совпадении sha256 (если задан).
        ok = False
        error = ""
        try:
            opener = get_opener(self.proxy_url)
            req = urllib.request.Request(self.url, headers={"User-Agent": "NeuralDeck"})
            total = 0
            downloaded = 0
            with opener.open(req, timeout=120) as resp:
                total = int(resp.headers.get("Content-Length", "0") or "0")
                with open(self.dest_path, "wb") as f:
                    while not self._stop:
                        chunk = resp.read(65536)
                        if not chunk:
                            break
                        f.write(chunk)
                        downloaded += len(chunk)
                        if total > 0:
                            self.progress.emit(int(downloaded * 100 / total))
            if self._stop:
                error = "Загрузка отменена"
            elif total > 0 and downloaded < total:
                error = f"Загрузка оборвалась ({downloaded}/{total} байт)"
            elif downloaded == 0:
                error = "Скачан пустой файл"
            else:
                with open(self.dest_path, "rb") as f:
                    magic = f.read(2)
                if magic != b"MZ":
                    error = "Скачанный файл не является .exe (нет заголовка MZ)"
                elif self.expected_sha256:
                    h = hashlib.sha256()
                    with open(self.dest_path, "rb") as f:
                        for block in iter(lambda: f.read(65536), b""):
                            h.update(block)
                    if h.hexdigest().lower() != self.expected_sha256:
                        error = "SHA256 не совпадает с ожидаемым — обновление не установлено"
                    else:
                        ok = True
                else:
                    ok = True
        except Exception as e:
            error = str(e)
        if not ok:
            try:
                os.remove(self.dest_path)
            except Exception:
                pass
        self.done.emit(self.dest_path, ok, error)


LOADED_MODELS = []


class HubWorker(QThread):
    job_received = pyqtSignal(str, str, int)
    hub_status = pyqtSignal(str, bool)

    def __init__(self, hub_url, device_id, device_name="MyPC", proxy_url=""):
        super().__init__()
        self.hub_url = hub_url.rstrip("/")
        self.device_id = device_id
        self.device_name = device_name
        self.proxy_url = proxy_url
        self._stop = False
        self._opener = get_opener(proxy_url)

    def stop(self):
        self._stop = True

    def send_result(self, job_id, response):
        if not self.hub_url:
            return
        try:
            payload = json.dumps({
                "code": self.device_id,
                "job_id": job_id,
                "response": response,
            }).encode("utf-8")
            req = urllib.request.Request(
                f"{self.hub_url}/api/agent/result",
                data=payload,
                headers={"Content-Type": "application/json", "User-Agent": "NeuralDeck"},
                method="POST",
            )
            with self._opener.open(req, timeout=15) as resp:
                resp.read()
        except Exception as e:
            logging.error(f"Hub send_result error: {e}")

    def run(self):
        if not self.hub_url:
            self.hub_status.emit("Хаб: не задан", False)
            return
        online_prev = None
        while not self._stop:
            try:
                _q_params = {
                    "code": self.device_id,
                    "name": self.device_name,
                }
                try:
                    if LOADED_MODELS:
                        _q_params["models"] = json.dumps(LOADED_MODELS, ensure_ascii=False)
                except Exception:
                    pass
                q = urllib.parse.urlencode(_q_params)
                req = urllib.request.Request(
                    f"{self.hub_url}/api/agent/poll?{q}",
                    headers={"User-Agent": "NeuralDeck"},
                )
                with self._opener.open(req, timeout=30) as resp:
                    data = json.loads(resp.read().decode("utf-8"))
                if online_prev is not True:
                    self.hub_status.emit("Хаб: онлайн", True)
                    online_prev = True
                job = data.get("job")
                if job:
                    self.job_received.emit(
                        str(job.get("prompt", "")),
                        str(job.get("model", "")),
                        int(job.get("job_id", 0)),
                    )
            except Exception:
                if online_prev is not False:
                    self.hub_status.emit("Хаб: офлайн", False)
                    online_prev = False
                time.sleep(3)
            time.sleep(0.4)


class AccessDialog(QDialog):
    def __init__(self, parent=None):
        super().__init__(parent)
        from PyQt6.QtWidgets import QFrame, QGraphicsDropShadowEffect
        from PyQt6.QtGui import QColor

        self.setWindowTitle("Подключение к NeuralDeck Hub")
        self.setModal(True)
        self.setWindowFlags(Qt.WindowType.Dialog | Qt.WindowType.FramelessWindowHint)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setMinimumWidth(500)
        self._drag_pos = None

        outer = QVBoxLayout(self)
        outer.setContentsMargins(20, 20, 20, 20)

        self.card = QFrame(self)
        self.card.setObjectName("ndCard")
        self.card.setStyleSheet("""
            QFrame#ndCard {
                background: qlineargradient(x1:0, y1:0, x2:1, y2:1,
                    stop:0 #0E131B, stop:0.55 #121826, stop:1 #1A1329);
                border: 1px solid rgba(148, 163, 184, 0.18);
                border-radius: 18px;
            }
            QLabel {
                color: #E2E8F0;
                font-size: 12px;
                background: transparent;
                border: none;
            }
            QLabel#ndTitle {
                color: #F8FAFC;
                font-size: 17px;
                font-weight: 700;
            }
            QLabel#ndSubtitle {
                color: #94A3B8;
                font-size: 12px;
            }
            QLabel#fieldLabel {
                color: #CBD5E1;
                font-size: 11px;
                font-weight: 600;
            }
            QLabel#errorLabel {
                color: #F87171;
                font-size: 12px;
                font-weight: 500;
            }
            QLineEdit {
                background: rgba(15, 23, 42, 0.78);
                border: 1px solid rgba(148, 163, 184, 0.20);
                border-radius: 10px;
                padding: 10px 12px;
                color: #F8FAFC;
                font-size: 13px;
                selection-background-color: #2563EB;
            }
            QLineEdit:hover {
                border: 1px solid rgba(148, 163, 184, 0.38);
            }
            QLineEdit:focus {
                border: 1px solid #38BDF8;
                background: rgba(15, 23, 42, 0.96);
            }
            QPushButton#closeBtn {
                background: transparent;
                color: #94A3B8;
                border: none;
                border-radius: 8px;
                font-size: 14px;
                font-weight: 700;
            }
            QPushButton#closeBtn:hover {
                background: rgba(239, 68, 68, 0.22);
                color: #FCA5A5;
            }
            QPushButton#toggleBtn {
                background: rgba(255, 255, 255, 0.05);
                color: #CBD5E1;
                border: 1px solid rgba(148, 163, 184, 0.18);
                border-radius: 10px;
                font-size: 13px;
                padding: 0px 10px;
            }
            QPushButton#toggleBtn:hover {
                background: rgba(255, 255, 255, 0.11);
            }
            QPushButton#ghostBtn {
                background: rgba(255, 255, 255, 0.04);
                color: #CBD5E1;
                border: 1px solid rgba(148, 163, 184, 0.18);
                border-radius: 10px;
                padding: 10px 16px;
                font-size: 12px;
                font-weight: 600;
            }
            QPushButton#ghostBtn:hover {
                background: rgba(255, 255, 255, 0.10);
                color: #F8FAFC;
            }
            QPushButton#primaryBtn {
                background: qlineargradient(x1:0, y1:0, x2:1, y2:1,
                    stop:0 #2563EB, stop:1 #7C3AED);
                color: #FFFFFF;
                border: none;
                border-radius: 10px;
                padding: 10px 22px;
                font-size: 12px;
                font-weight: 700;
            }
            QPushButton#primaryBtn:hover {
                background: qlineargradient(x1:0, y1:0, x2:1, y2:1,
                    stop:0 #3B82F6, stop:1 #8B5CF6);
            }
            QPushButton#primaryBtn:pressed {
                background: qlineargradient(x1:0, y1:0, x2:1, y2:1,
                    stop:0 #1D4ED8, stop:1 #6D28D9);
            }
        """)
        outer.addWidget(self.card)

        shadow = QGraphicsDropShadowEffect(self.card)
        shadow.setBlurRadius(36)
        shadow.setOffset(0, 8)
        shadow.setColor(QColor(0, 0, 0, 170))
        self.card.setGraphicsEffect(shadow)

        lay = QVBoxLayout(self.card)
        lay.setContentsMargins(24, 20, 24, 22)
        lay.setSpacing(12)

        # --- Шапка ---
        header = QHBoxLayout()
        header.setSpacing(12)

        badge = QLabel("ND")
        badge.setFixedSize(38, 38)
        badge.setAlignment(Qt.AlignmentFlag.AlignCenter)
        badge.setStyleSheet("""
            background: qlineargradient(x1:0, y1:0, x2:1, y2:1,
                stop:0 #2563EB, stop:1 #7C3AED);
            color: #FFFFFF;
            font-size: 13px;
            font-weight: 800;
            border-radius: 11px;
        """)
        header.addWidget(badge)

        title_col = QVBoxLayout()
        title_col.setSpacing(2)
        title = QLabel("NeuralDeck Hub")
        title.setObjectName("ndTitle")
        sub = QLabel("Подключение к удалённым локальным нейросетям")
        sub.setObjectName("ndSubtitle")
        title_col.addWidget(title)
        title_col.addWidget(sub)
        header.addLayout(title_col, 1)

        btn_close = QPushButton("✕")
        btn_close.setObjectName("closeBtn")
        btn_close.setFixedSize(32, 32)
        btn_close.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_close.clicked.connect(self.reject)
        header.addWidget(btn_close)
        lay.addLayout(header)

        # --- Поля ---
        lbl_hub = QLabel("АДРЕС ХАБА (HUB URL)")
        lbl_hub.setObjectName("fieldLabel")
        lay.addWidget(lbl_hub)
        self.hub_edit = QLineEdit(CFG.get("hub_url", ""))
        self.hub_edit.setPlaceholderText("http://26.7.87.71:8080")
        lay.addWidget(self.hub_edit)

        lbl_code = QLabel("КОД ДОСТУПА")
        lbl_code.setObjectName("fieldLabel")
        lay.addWidget(lbl_code)
        self.code_edit = QLineEdit(CFG.get("access_code", ""))
        self.code_edit.setPlaceholderText("ND-XXXXXXXX")
        lay.addWidget(self.code_edit)

        lbl_pass = QLabel("ПАРОЛЬ")
        lbl_pass.setObjectName("fieldLabel")
        lay.addWidget(lbl_pass)
        pass_row = QHBoxLayout()
        pass_row.setSpacing(8)
        self.pass_edit = QLineEdit(CFG.get("access_password", ""))
        self.pass_edit.setEchoMode(QLineEdit.EchoMode.Password)
        self.pass_edit.setPlaceholderText("••••••••••••")
        pass_row.addWidget(self.pass_edit, 1)
        self.btn_toggle_pass = QPushButton("👁")
        self.btn_toggle_pass.setObjectName("toggleBtn")
        self.btn_toggle_pass.setFixedWidth(44)
        self.btn_toggle_pass.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_toggle_pass.clicked.connect(self._toggle_password)
        pass_row.addWidget(self.btn_toggle_pass)
        lay.addLayout(pass_row)

        self.error_lbl = QLabel("")
        self.error_lbl.setObjectName("errorLabel")
        self.error_lbl.setWordWrap(True)
        self.error_lbl.setVisible(False)
        lay.addWidget(self.error_lbl)

        # --- Кнопки ---
        btn_row = QHBoxLayout()
        btn_row.setSpacing(10)
        btn_skip = QPushButton("Пропустить — локальный ИИ")
        btn_skip.setObjectName("ghostBtn")
        btn_skip.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_skip.setToolTip("Работать без хаба через локальный opencode.exe")
        btn_skip.clicked.connect(self._on_skip_local)
        btn_ok = QPushButton("Подключиться")
        btn_ok.setObjectName("primaryBtn")
        btn_ok.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_ok.clicked.connect(self._on_connect)
        btn_row.addWidget(btn_skip)
        btn_row.addStretch(1)
        btn_row.addWidget(btn_ok)
        lay.addSpacing(4)
        lay.addLayout(btn_row)

        self.hub_edit.returnPressed.connect(self._on_connect)
        self.code_edit.returnPressed.connect(self._on_connect)
        self.pass_edit.returnPressed.connect(self._on_connect)

    def _toggle_password(self):
        if self.pass_edit.echoMode() == QLineEdit.EchoMode.Password:
            self.pass_edit.setEchoMode(QLineEdit.EchoMode.Normal)
            self.btn_toggle_pass.setText("🙈")
        else:
            self.pass_edit.setEchoMode(QLineEdit.EchoMode.Password)
            self.btn_toggle_pass.setText("👁")

    def _show_error(self, text):
        self.error_lbl.setText(text)
        self.error_lbl.setVisible(bool(text))

    def _on_skip_local(self):
        # Пустой хаб = локальный режим: приложение открывается, ИИ ходит в opencode.exe на этом ПК.
        self.hub_edit.clear()
        self.code_edit.clear()
        self.pass_edit.clear()
        self._show_error("")
        self.accept()

    def _on_connect(self):
        url = self.hub_edit.text().strip()
        if url and not (url.startswith("http://") or url.startswith("https://")):
            url = "http://" + url
            self.hub_edit.setText(url)
        if not url:
            self._show_error("Укажите адрес хаба (Hub URL)")
            return
        if not self.code_edit.text().strip():
            self._show_error("Введите код доступа")
            return
        if not self.pass_edit.text().strip():
            self._show_error("Введите пароль")
            return
        self._show_error("")
        self.accept()

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self._drag_pos = event.globalPosition().toPoint() - self.frameGeometry().topLeft()
            event.accept()

    def mouseMoveEvent(self, event):
        if self._drag_pos is not None and (event.buttons() & Qt.MouseButton.LeftButton):
            self.move(event.globalPosition().toPoint() - self._drag_pos)
            event.accept()

    def mouseReleaseEvent(self, event):
        self._drag_pos = None

    def get_values(self):
        return {
            "hub_url": self.hub_edit.text().strip(),
            "access_code": self.code_edit.text().strip(),
            "access_password": self.pass_edit.text().strip(),
        }


class SettingsDialog(QDialog):
    def __init__(self, parent=None, clear_history_cb=None):
        super().__init__(parent)
        self.clear_history_cb = clear_history_cb
        self.setWindowTitle("Настройки NeuralDeck")
        self.setModal(True)
        self.setMinimumSize(680, 620)
        self.setStyleSheet("""
            QDialog { background: qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 #10151F, stop:1 #0A0D13); }
            QWidget { color: #E6EDF3; font-family: 'Segoe UI'; }
            QScrollArea, QScrollArea > QWidget, QScrollArea > QWidget > QWidget { background: transparent; border: none; }
            QTabWidget, QTabWidget > QWidget { background: transparent; }
            QLabel { color: #E6EDF3; font-size: 12px; background: transparent; }
            QLineEdit, QTextEdit, QComboBox, QSpinBox {
                background: rgba(255,255,255,0.045);
                border: 1px solid rgba(148,163,184,0.18);
                border-radius: 9px;
                padding: 6px 10px;
                color: #F0F4F8;
                font-size: 12px;
                selection-background-color: #0EA5E9;
            }
            QLineEdit:focus, QTextEdit:focus, QComboBox:focus, QSpinBox:focus {
                border: 1px solid #38BDF8;
            }
            QComboBox::drop-down { border: none; width: 20px; }
            QComboBox QAbstractItemView { background: #131926; color: #EEF2F8; border: 1px solid rgba(148,163,184,0.2); border-radius: 10px; outline: none; padding: 4px; selection-background-color: rgba(56,189,248,0.22); }
            QSpinBox::up-button, QSpinBox::down-button { background: rgba(255,255,255,0.06); border: none; width: 18px; }
            QSpinBox::up-button { border-top-right-radius: 8px; }
            QSpinBox::down-button { border-bottom-right-radius: 8px; }
            QSpinBox::up-arrow, QSpinBox::down-arrow { width: 8px; height: 8px; }
            QCheckBox { color: #E6EDF3; font-size: 12px; spacing: 8px; background: transparent; }
            QCheckBox::indicator { width: 15px; height: 15px; border-radius: 5px; border: 1px solid rgba(148,163,184,0.35); background: rgba(255,255,255,0.04); }
            QCheckBox::indicator:checked { background: #0EA5E9; border-color: #0EA5E9; }
            QCheckBox::indicator:hover { border-color: rgba(56,189,248,0.6); }
            QPushButton {
                background: rgba(255,255,255,0.055);
                color: #E6EDF3;
                border: 1px solid rgba(148,163,184,0.18);
                border-radius: 10px;
                padding: 7px 14px;
                font-size: 12px;
                font-weight: 600;
            }
            QPushButton:hover { background: rgba(56,189,248,0.12); border-color: rgba(56,189,248,0.4); color: #FFFFFF; }
            QPushButton:pressed { background: rgba(56,189,248,0.2); }
            QTabWidget::pane { border: 1px solid rgba(148,163,184,0.16); border-radius: 12px; background: transparent; }
            QTabBar::tab {
                background: transparent; color: #9AA7BD; padding: 8px 16px;
                border: 1px solid transparent; border-radius: 10px;
                margin-right: 2px; font-size: 12px; font-weight: 600;
            }
            QTabBar::tab:hover { color: #F0F4F8; }
            QTabBar::tab:selected { background: rgba(56,189,248,0.14); color: #7DD3FC; border-color: rgba(56,189,248,0.35); }
            QGroupBox {
                border: 1px solid rgba(148,163,184,0.16); border-radius: 12px;
                margin-top: 12px; padding-top: 10px; font-weight: 600; color: #C9D1D9;
            }
            QGroupBox::title { subcontrol-origin: margin; left: 10px; padding: 0 5px; }
            QScrollArea { border: none; background: transparent; }
            QScrollBar:vertical { background: transparent; width: 10px; margin: 2px; }
            QScrollBar::handle:vertical { background: rgba(148,163,184,0.28); border-radius: 5px; min-height: 40px; }
            QScrollBar::handle:vertical:hover { background: rgba(148,163,184,0.5); }
            QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical { height: 0; }
            QScrollBar:horizontal { background: transparent; height: 10px; margin: 2px; }
            QScrollBar::handle:horizontal { background: rgba(148,163,184,0.28); border-radius: 5px; min-width: 40px; }
            QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal { width: 0; }
            QToolTip { background-color: #151B29; color: #EEF2F8; border: 1px solid rgba(148,163,184,0.28); border-radius: 8px; padding: 5px 9px; font-size: 11px; }
        """)

        outer = QVBoxLayout(self)
        outer.setContentsMargins(16, 16, 16, 16)
        outer.setSpacing(10)

        title = QLabel("Настройки NeuralDeck")
        title.setStyleSheet("font-size: 16px; font-weight: 700; color: #F0F4F8;")
        outer.addWidget(title)

        self.tabs = QTabWidget()
        outer.addWidget(self.tabs, 1)

        self._build_tab_interface()
        self._build_tab_ai()
        self._build_tab_workspace()
        self._build_tab_network()
        self._build_tab_advanced()

        btn_row = QHBoxLayout()
        btn_row.addStretch(1)
        btn_cancel = QPushButton("Отмена")
        btn_cancel.clicked.connect(self.reject)
        btn_ok = QPushButton("Сохранить")
        btn_ok.setStyleSheet(
            "QPushButton { background: qlineargradient(x1:0,y1:0,x2:1,y2:1, "
            "stop:0 #2563EB, stop:1 #7C3AED); color: #FFFFFF; border: none; "
            "border-radius: 8px; padding: 8px 18px; font-size: 12px; font-weight: 700; } "
            "QPushButton:hover { background: qlineargradient(x1:0,y1:0,x2:1,y2:1, "
            "stop:0 #3B82F6, stop:1 #8B5CF6); }"
        )
        btn_ok.clicked.connect(self.accept)
        btn_row.addWidget(btn_cancel)
        btn_row.addWidget(btn_ok)
        outer.addLayout(btn_row)

    def _scroll_form(self, widget):
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setWidget(widget)
        return scroll

    def _build_tab_interface(self):
        page = QWidget()
        form = QFormLayout(page)
        form.setContentsMargins(16, 16, 16, 16)
        form.setSpacing(10)

        self.font_size_spin = QSpinBox()
        self.font_size_spin.setRange(9, 18)
        self.font_size_spin.setValue(int(CFG.get("font_size", 12)))
        form.addRow("Размер шрифта чата (pt):", self.font_size_spin)

        self.accent_combo = QComboBox()
        self.accent_combo.addItems(["blue", "purple", "green", "amber"])
        self.accent_combo.setCurrentText(str(CFG.get("accent_color", "blue")))
        form.addRow("Акцентный цвет:", self.accent_combo)

        self.animations_check = QCheckBox("Плавные анимации интерфейса")
        self.animations_check.setChecked(bool(CFG.get("animations", True)))
        form.addRow("", self.animations_check)

        self.show_time_check = QCheckBox("Показывать время сообщений")
        self.show_time_check.setChecked(bool(CFG.get("show_time", True)))
        form.addRow("", self.show_time_check)

        self.show_model_check = QCheckBox("Показывать бейдж модели в ответах")
        self.show_model_check.setChecked(bool(CFG.get("show_model_badge", True)))
        form.addRow("", self.show_model_check)

        self.autoscroll_check = QCheckBox("Автоскролл при генерации")
        self.autoscroll_check.setChecked(bool(CFG.get("autoscroll", True)))
        form.addRow("", self.autoscroll_check)

        self.tabs.addTab(self._scroll_form(page), "Интерфейс")

    def _build_tab_ai(self):
        page = QWidget()
        form = QFormLayout(page)
        form.setContentsMargins(16, 16, 16, 16)
        form.setSpacing(10)

        self.exe_edit = QLineEdit(CFG.get("opencode_exe") or OPENCODE_EXE)
        row1 = QHBoxLayout()
        row1.addWidget(self.exe_edit, 1)
        btn_browse = QPushButton("Обзор…")
        btn_browse.clicked.connect(self._browse_exe)
        row1.addWidget(btn_browse)
        form.addRow("Путь к opencode.exe:", row1)

        self.api_edit = QLineEdit(CFG.get("api_key", ""))
        self.api_edit.setEchoMode(QLineEdit.EchoMode.Password)
        row2 = QHBoxLayout()
        row2.addWidget(self.api_edit, 1)
        self.btn_show_key = QPushButton("Показать")
        self.btn_show_key.setCheckable(True)
        self.btn_show_key.toggled.connect(self._toggle_key)
        row2.addWidget(self.btn_show_key)
        form.addRow("API-ключ (опционально):", row2)

        self.sys_prompt_edit = QTextEdit()
        self.sys_prompt_edit.setPlainText(CFG.get("system_prompt", ""))
        self.sys_prompt_edit.setFixedHeight(90)
        form.addRow("Системный промпт:", self.sys_prompt_edit)

        self.filter_local_check = QCheckBox("Показывать только локальные модели (unlimited-ai/)")
        self.filter_local_check.setChecked(bool(CFG.get("filter_local_models", True)))
        form.addRow("", self.filter_local_check)

        self.auto_pick_check = QCheckBox("Автовыбор лучшей модели (30b/32b/32k) при запуске")
        self.auto_pick_check.setChecked(bool(CFG.get("auto_pick_best_model", True)))
        form.addRow("", self.auto_pick_check)

        self.history_spin = QSpinBox()
        self.history_spin.setRange(2, 30)
        self.history_spin.setValue(int(CFG.get("history_messages", 6)))
        form.addRow("Сообщений в контексте (2–30):", self.history_spin)

        self.fast_mode_check = QCheckBox("Быстрый режим (отправлять меньше истории)")
        self.fast_mode_check.setChecked(bool(CFG.get("fast_mode", False)))
        form.addRow("", self.fast_mode_check)

        self.timeout_spin = QSpinBox()
        self.timeout_spin.setRange(30, 1800)
        self.timeout_spin.setValue(int(CFG.get("opencode_timeout", 300)))
        form.addRow("Таймаут ответа (сек):", self.timeout_spin)

        self.extra_args_edit = QLineEdit(CFG.get("opencode_extra_args", ""))
        self.extra_args_edit.setPlaceholderText("Например: --temperature 0.7")
        form.addRow("Доп. аргументы opencode.exe:", self.extra_args_edit)

        self.hide_console_check = QCheckBox("Скрывать консольное окно opencode.exe")
        self.hide_console_check.setChecked(bool(CFG.get("hide_console", True)))
        form.addRow("", self.hide_console_check)

        self.encoding_combo = QComboBox()
        self.encoding_combo.addItems(["utf-8", "cp1251"])
        self.encoding_combo.setCurrentText(str(CFG.get("encoding", "utf-8")))
        form.addRow("Кодировка вывода:", self.encoding_combo)

        self.tabs.addTab(self._scroll_form(page), "ИИ и генерация")

    def _build_tab_workspace(self):
        page = QWidget()
        form = QFormLayout(page)
        form.setContentsMargins(16, 16, 16, 16)
        form.setSpacing(10)

        self.workdir_edit = QLineEdit(CFG.get("workdir", DEFAULT_DIRECTORY))
        row_wd = QHBoxLayout()
        row_wd.addWidget(self.workdir_edit, 1)
        btn_wd = QPushButton("Обзор…")
        btn_wd.clicked.connect(self._browse_workdir)
        row_wd.addWidget(btn_wd)
        form.addRow("Рабочая папка проекта:", row_wd)

        self.allow_edits_check = QCheckBox(
            "Разрешить ИИ редактировать и создавать файлы в рабочей папке")
        self.allow_edits_check.setChecked(bool(CFG.get("allow_file_edits", True)))
        self.allow_edits_check.setToolTip(
            "Локальный opencode запускается с --auto: ИИ сам читает, правит и создаёт файлы "
            "только внутри рабочей папки (external_directory=deny, bash запрещён — иначе модель "
            "обойдёт ограничение через shell). Перед правками делается резервная копия, "
            "после — показывается diff с откатом.")
        form.addRow("", self.allow_edits_check)

        self.prefer_local_check = QCheckBox(
            "Сначала локальный ИИ, хаб — только если локальный недоступен")
        self.prefer_local_check.setChecked(bool(CFG.get("prefer_local_model", True)))
        form.addRow("", self.prefer_local_check)

        self.confirm_remote_check = QCheckBox(
            "Спрашивать подтверждение перед задачами с хаба / Telegram")
        self.confirm_remote_check.setChecked(bool(CFG.get("confirm_remote_edits", True)))
        form.addRow("", self.confirm_remote_check)

        self.max_attach_spin = QSpinBox()
        self.max_attach_spin.setRange(1000, 200000)
        self.max_attach_spin.setSingleStep(1000)
        self.max_attach_spin.setValue(int(CFG.get("max_attach_chars", 20000)))
        form.addRow("Макс. символов на файл (вложение):", self.max_attach_spin)

        self.autosave_check = QCheckBox("Автосохранять историю чатов в chats.json")
        self.autosave_check.setChecked(bool(CFG.get("autosave_sessions", True)))
        form.addRow("", self.autosave_check)

        self.max_sessions_spin = QSpinBox()
        self.max_sessions_spin.setRange(1, 100)
        self.max_sessions_spin.setValue(int(CFG.get("max_sessions", 20)))
        form.addRow("Максимум сессий:", self.max_sessions_spin)

        btn_clear_hist = QPushButton("Очистить всю историю чатов…")
        btn_clear_hist.clicked.connect(self._on_clear_history)
        form.addRow("", btn_clear_hist)

        btn_open_hist = QPushButton("Открыть папку с историей")
        btn_open_hist.clicked.connect(self._open_history_folder)
        form.addRow("", btn_open_hist)

        path_lbl = QLabel(SESSIONS_PATH)
        path_lbl.setStyleSheet("color: #7C8AA5; font-size: 10px;")
        path_lbl.setWordWrap(True)
        form.addRow("Файл истории:", path_lbl)

        self.tabs.addTab(self._scroll_form(page), "Рабочая папка и файлы")

    def _build_tab_network(self):
        page = QWidget()
        form = QFormLayout(page)
        form.setContentsMargins(16, 16, 16, 16)
        form.setSpacing(10)

        self.enable_hub_check = QCheckBox("Включить подключение к Хабу")
        self.enable_hub_check.setChecked(bool(CFG.get("enable_hub", True)))
        form.addRow("", self.enable_hub_check)

        self.hub_edit = QLineEdit(CFG.get("hub_url", ""))
        self.hub_edit.setPlaceholderText("http://192.168.1.10:8080")
        form.addRow("Hub URL:", self.hub_edit)

        self.device_name_edit = QLineEdit(CFG.get("device_name", "MyPC"))
        form.addRow("Имя устройства (для Хаба):", self.device_name_edit)

        self.device_id_edit = QLineEdit(CFG.get("device_id", ""))
        _id_row = QHBoxLayout()
        _id_row.setContentsMargins(0, 0, 0, 0)
        _id_row.setSpacing(6)
        _id_row.addWidget(self.device_id_edit, 1)
        self.regen_id_btn = QPushButton("↻ Новый ID")
        self.regen_id_btn.setToolTip("Сгенерировать новый ID (ND-XXXXXXXX)")
        self.regen_id_btn.clicked.connect(self._regen_device_id)
        _id_row.addWidget(self.regen_id_btn)
        _id_wrap = QWidget()
        _id_wrap.setLayout(_id_row)
        form.addRow("ID устройства (для /connect):", _id_wrap)

        self.access_code_edit = QLineEdit(CFG.get("access_code", ""))
        self.access_code_edit.setPlaceholderText("ND-XXXXXXXX")
        form.addRow("Код доступа к хабу:", self.access_code_edit)

        self.access_pass_edit = QLineEdit(CFG.get("access_password", ""))
        self.access_pass_edit.setEchoMode(QLineEdit.EchoMode.Password)
        form.addRow("Пароль к хабу:", self.access_pass_edit)

        self.groq_key_edit = QLineEdit(CFG.get("groq_api_key", ""))
        self.groq_key_edit.setEchoMode(QLineEdit.EchoMode.Password)
        self.groq_key_edit.setPlaceholderText("gsk_... (необязательно; пусто = Groq не используется)")
        form.addRow("Groq API-ключ (fallback):", self.groq_key_edit)

        self.update_edit = QLineEdit(CFG.get("update_url", ""))
        self.update_edit.setPlaceholderText("https://api.github.com/repos/bymerkirill-cyber/NeuralDeck/releases/latest")
        form.addRow("Update URL:", self.update_edit)

        self.auto_updates_check = QCheckBox("Автоматически проверять обновления при запуске")
        self.auto_updates_check.setChecked(bool(CFG.get("auto_check_updates", True)))
        form.addRow("", self.auto_updates_check)

        self.update_delay_spin = QSpinBox()
        self.update_delay_spin.setRange(0, 60)
        self.update_delay_spin.setValue(int(CFG.get("update_delay_sec", 2)))
        form.addRow("Задержка проверки обновлений (сек):", self.update_delay_spin)

        self.proxy_edit = QLineEdit(CFG.get("proxy_url", ""))
        self.proxy_edit.setPlaceholderText("http://127.0.0.1:10810 (пусто = без прокси)")
        form.addRow("Прокси для Хаба/обновлений:", self.proxy_edit)

        self.tabs.addTab(self._scroll_form(page), "Сеть, хаб и обновления")

    def _build_tab_advanced(self):
        page = QWidget()
        form = QFormLayout(page)
        form.setContentsMargins(16, 16, 16, 16)
        form.setSpacing(10)

        self.log_level_combo = QComboBox()
        self.log_level_combo.addItems(["DEBUG", "INFO", "WARNING", "ERROR"])
        self.log_level_combo.setCurrentText(str(CFG.get("log_level", "INFO")))
        form.addRow("Уровень логирования:", self.log_level_combo)

        btn_test = QPushButton("Проверить opencode.exe")
        btn_test.clicked.connect(self._test_opencode)
        form.addRow("", btn_test)

        btn_reset = QPushButton("Сбросить настройки к значениям по умолчанию")
        btn_reset.clicked.connect(self._reset_defaults)
        form.addRow("", btn_reset)

        info = QLabel(
            f"Версия: {APP_VERSION}\n"
            f"ID устройства: {DEVICE_ID}\n"
            f"Конфиг: {CONFIG_PATH}\n"
            f"Python: {sys.version.split()[0]}"
        )
        info.setStyleSheet("color: #7C8AA5; font-size: 10px;")
        info.setWordWrap(True)
        form.addRow("Информация:", info)

        self.tabs.addTab(self._scroll_form(page), "Дополнительно")

    def _browse_workdir(self):
        start = self.workdir_edit.text().strip() or DEFAULT_DIRECTORY
        path = QFileDialog.getExistingDirectory(self, "Выберите рабочую папку", start)
        if path:
            self.workdir_edit.setText(path)

    def _browse_exe(self):
        start = os.path.dirname(self.exe_edit.text().strip() or OPENCODE_EXE)
        p, _ = QFileDialog.getOpenFileName(
            self, "Выберите opencode.exe", start,
            "EXE (*.exe);;Все файлы (*.*)"
        )
        if p:
            self.exe_edit.setText(p)

    def _toggle_key(self, checked):
        self.api_edit.setEchoMode(
            QLineEdit.EchoMode.Normal if checked else QLineEdit.EchoMode.Password
        )
        self.btn_show_key.setText("Скрыть" if checked else "Показать")

    def _on_clear_history(self):
        if self.clear_history_cb:
            if QMessageBox.question(
                self, "Очистка истории",
                "Удалить все чаты и историю сообщений?",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No
            ) == QMessageBox.StandardButton.Yes:
                self.clear_history_cb()

    def _open_history_folder(self):
        folder = os.path.dirname(SESSIONS_PATH)
        try:
            if os.name == "nt":
                os.startfile(folder)
            else:
                subprocess.Popen(["xdg-open", folder])
        except Exception:
            pass

    def _test_opencode(self):
        exe = self.exe_edit.text().strip()
        if not os.path.isfile(exe):
            QMessageBox.warning(self, "Проверка", "Файл opencode.exe не найден.")
            return
        try:
            res = subprocess.run(
                [exe, "--version"],
                capture_output=True, text=True, timeout=15,
                encoding="utf-8", errors="replace",
                creationflags=(0x08000000 if os.name == "nt" else 0),
            )
            out = (res.stdout or res.stderr or "").strip()[:400] or f"Код возврата: {res.returncode}"
            QMessageBox.information(self, "opencode.exe", out)
        except Exception:
            try:
                res = subprocess.run(
                    [exe, "models"],
                    capture_output=True, text=True, timeout=20,
                    encoding="utf-8", errors="replace",
                    creationflags=(0x08000000 if os.name == "nt" else 0),
                )
                out = (res.stdout or res.stderr or "").strip()[:400] or f"Код возврата: {res.returncode}"
                QMessageBox.information(self, "opencode.exe (models)", out)
            except Exception as e2:
                QMessageBox.warning(self, "Проверка", f"Не удалось запустить: {e2}")

    def _reset_defaults(self):
        self.font_size_spin.setValue(DEFAULT_CONFIG["font_size"])
        self.accent_combo.setCurrentText(DEFAULT_CONFIG["accent_color"])
        self.animations_check.setChecked(DEFAULT_CONFIG["animations"])
        self.show_time_check.setChecked(DEFAULT_CONFIG["show_time"])
        self.show_model_check.setChecked(DEFAULT_CONFIG["show_model_badge"])
        self.autoscroll_check.setChecked(DEFAULT_CONFIG["autoscroll"])
        self.exe_edit.setText(DEFAULT_CONFIG["opencode_exe"])
        self.api_edit.setText(DEFAULT_CONFIG["api_key"])
        self.sys_prompt_edit.setPlainText(DEFAULT_CONFIG["system_prompt"])
        self.filter_local_check.setChecked(DEFAULT_CONFIG["filter_local_models"])
        self.auto_pick_check.setChecked(DEFAULT_CONFIG["auto_pick_best_model"])
        self.history_spin.setValue(DEFAULT_CONFIG["history_messages"])
        self.fast_mode_check.setChecked(DEFAULT_CONFIG["fast_mode"])
        self.timeout_spin.setValue(DEFAULT_CONFIG["opencode_timeout"])
        self.extra_args_edit.setText(DEFAULT_CONFIG["opencode_extra_args"])
        self.hide_console_check.setChecked(DEFAULT_CONFIG["hide_console"])
        self.encoding_combo.setCurrentText(DEFAULT_CONFIG["encoding"])
        self.workdir_edit.setText(DEFAULT_CONFIG["workdir"])
        self.allow_edits_check.setChecked(DEFAULT_CONFIG["allow_file_edits"])
        self.prefer_local_check.setChecked(DEFAULT_CONFIG["prefer_local_model"])
        self.confirm_remote_check.setChecked(DEFAULT_CONFIG["confirm_remote_edits"])
        self.max_attach_spin.setValue(DEFAULT_CONFIG["max_attach_chars"])
        self.autosave_check.setChecked(DEFAULT_CONFIG["autosave_sessions"])
        self.max_sessions_spin.setValue(DEFAULT_CONFIG["max_sessions"])
        self.enable_hub_check.setChecked(DEFAULT_CONFIG["enable_hub"])
        self.hub_edit.setText(DEFAULT_CONFIG["hub_url"])
        self.device_name_edit.setText(DEFAULT_CONFIG["device_name"])
        # Раньше сброс не трогал device_id/access/groq — после «Сбросить» и «Сохранить»
        # в конфиге оставались старые креды и холст хаба при пустом hub_url.
        self.device_id_edit.setText(DEFAULT_CONFIG.get("device_id", "") or self._new_device_id())
        self.access_code_edit.setText(DEFAULT_CONFIG["access_code"])
        self.access_pass_edit.setText(DEFAULT_CONFIG["access_password"])
        self.groq_key_edit.setText(DEFAULT_CONFIG["groq_api_key"])
        self.update_edit.setText(DEFAULT_CONFIG["update_url"])
        self.auto_updates_check.setChecked(DEFAULT_CONFIG["auto_check_updates"])
        self.update_delay_spin.setValue(DEFAULT_CONFIG["update_delay_sec"])
        self.proxy_edit.setText(DEFAULT_CONFIG["proxy_url"])
        self.log_level_combo.setCurrentText(DEFAULT_CONFIG["log_level"])
        QMessageBox.information(self, "Сброс", "Поля заполнены значениями по умолчанию. Нажмите «Сохранить».")

    @staticmethod
    def _new_device_id():
        import secrets
        return 'ND-' + secrets.token_hex(4).upper()

    def _regen_device_id(self):
        self.device_id_edit.setText(self._new_device_id())

    def get_values(self):
        # device_id всегда валиден: load_config на старте породил бы случайный новый,
        # если сохранить мусор/пустоту — пользователь увидел бы одно значение, а работал бы другой ID.
        _dev_id = self.device_id_edit.text().strip()
        if not re.fullmatch(r"ND-[A-F0-9]{8}", _dev_id):
            _dev_id = self._new_device_id()
            self.device_id_edit.setText(_dev_id)
        return {
            "opencode_exe": self.exe_edit.text().strip() or OPENCODE_EXE,
            "workdir": self.workdir_edit.text().strip() or DEFAULT_DIRECTORY,
            "hub_url": self.hub_edit.text().strip(),
            "update_url": self.update_edit.text().strip(),
            "api_key": self.api_edit.text().strip(),
            "system_prompt": self.sys_prompt_edit.toPlainText().strip(),
            "animations": self.animations_check.isChecked(),
            "fast_mode": self.fast_mode_check.isChecked(),
            "history_messages": self.history_spin.value(),
            "font_size": self.font_size_spin.value(),
            "accent_color": self.accent_combo.currentText(),
            "show_time": self.show_time_check.isChecked(),
            "show_model_badge": self.show_model_check.isChecked(),
            "autoscroll": self.autoscroll_check.isChecked(),
            "filter_local_models": self.filter_local_check.isChecked(),
            "auto_pick_best_model": self.auto_pick_check.isChecked(),
            "opencode_timeout": self.timeout_spin.value(),
            "opencode_extra_args": self.extra_args_edit.text().strip(),
            "hide_console": self.hide_console_check.isChecked(),
            "encoding": self.encoding_combo.currentText(),
            "max_attach_chars": self.max_attach_spin.value(),
            "autosave_sessions": self.autosave_check.isChecked(),
            "max_sessions": self.max_sessions_spin.value(),
            "auto_check_updates": self.auto_updates_check.isChecked(),
            "update_delay_sec": self.update_delay_spin.value(),
            "enable_hub": self.enable_hub_check.isChecked(),
            "proxy_url": self.proxy_edit.text().strip(),
            "device_name": self.device_name_edit.text().strip() or "MyPC",
            "access_code": self.access_code_edit.text().strip(),
            "access_password": self.access_pass_edit.text().strip(),
            "groq_api_key": self.groq_key_edit.text().strip(),
            "device_id": _dev_id,
            "log_level": self.log_level_combo.currentText(),
            "allow_file_edits": self.allow_edits_check.isChecked(),
            "prefer_local_model": self.prefer_local_check.isChecked(),
            "confirm_remote_edits": self.confirm_remote_check.isChecked(),
        }


GLOBAL_STYLES = """
QMainWindow { background: qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 #0D1119, stop:0.55 #0A0D13, stop:1 #080A0F); }
QWidget { color: #EEF2F8; font-family: Segoe UI; font-size: 12px; }
QFrame#Sidebar { background: qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 #11161F, stop:1 #0B0E15); border-right: 1px solid rgba(148, 163, 184, 0.14); }
QFrame#Header { background: rgba(255,255,255,0.02); border-bottom: 1px solid rgba(148, 163, 184, 0.12); }
QFrame#InputCapsule { background: rgba(255,255,255,0.035); border: 1px solid rgba(148, 163, 184, 0.18); border-radius: 20px; }
QTextBrowser { background: transparent; border: none; }
QComboBox { background: rgba(255,255,255,0.045); border: 1px solid rgba(148, 163, 184, 0.18); border-radius: 10px; padding: 4px 24px 4px 10px; color: #EEF2F8; font-size: 12px; }
QComboBox:hover { border-color: rgba(148, 163, 184, 0.32); }
QComboBox:focus { border: 1px solid #38BDF8; }
QComboBox::drop-down { border: none; width: 22px; }
QComboBox::down-arrow { image: none; width: 0; height: 0; }
QComboBox QAbstractItemView { background: #131926; color: #EEF2F8; selection-background-color: rgba(56, 189, 248, 0.22); border: 1px solid rgba(148, 163, 184, 0.18); border-radius: 10px; outline: none; padding: 4px; }
QScrollBar:vertical { background: transparent; width: 10px; margin: 2px; }
QScrollBar::handle:vertical { background: rgba(148, 163, 184, 0.28); border-radius: 5px; min-height: 40px; }
QScrollBar::handle:vertical:hover { background: rgba(148, 163, 184, 0.5); }
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical { height: 0; }
QScrollBar:horizontal { background: transparent; height: 10px; margin: 2px; }
QScrollBar::handle:horizontal { background: rgba(148, 163, 184, 0.28); border-radius: 5px; min-width: 40px; }
QScrollBar::handle:horizontal:hover { background: rgba(148, 163, 184, 0.5); }
QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal { width: 0; }
QProgressBar { background: rgba(255,255,255,0.07); border: none; border-radius: 3px; }
QProgressBar::chunk { background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 #38BDF8, stop:1 #818CF8); border-radius: 3px; }
QPushButton:focus { outline: none; }
QToolTip { background-color: #151B29; color: #EEF2F8; border: 1px solid rgba(148, 163, 184, 0.28); border-radius: 8px; padding: 5px 9px; font-size: 11px; }
"""

CAPSULE_STYLE = (
    "QFrame#InputCapsule { background: rgba(255,255,255,0.035); "
    "border: 1px solid rgba(148,163,184,0.18); border-radius: 20px; }"
)
CAPSULE_STYLE_FOCUSED = (
    "QFrame#InputCapsule { background: rgba(255,255,255,0.05); "
    "border: 1px solid #38BDF8; border-radius: 20px; }"
)
SEND_BTN_STYLE_TEMPLATE = (
    "QPushButton { background: qlineargradient(x1:0,y1:0,x2:1,y2:1, "
    "stop:0 __C1__, stop:1 __C2__); border: none; border-radius: 18px; padding: 0; } "
    "QPushButton:hover { background: qlineargradient(x1:0,y1:0,x2:1,y2:1, "
    "stop:0 __C3__, stop:1 __C4__); }"
)
STOP_BTN_STYLE = (
    "QPushButton { background: #DC2626; border: none; border-radius: 18px; padding: 0; } "
    "QPushButton:hover { background: #EF4444; }"
)
ICON_BTN_STYLE = (
    "QPushButton { background: transparent; border: 1px solid transparent; "
    "border-radius: 9px; padding: 0; } "
    "QPushButton:hover { background: rgba(255,255,255,0.07); "
    "border-color: rgba(148,163,184,0.22); }"
)
SMALL_BTN_STYLE = (
    "QPushButton { background: rgba(255,255,255,0.045); color: #E6EDF3; "
    "border: 1px solid rgba(148,163,184,0.18); border-radius: 10px; "
    "padding: 5px 12px; font-size: 11px; font-weight: 600; } "
    "QPushButton:hover { background: rgba(255,255,255,0.08); "
    "border-color: rgba(56,189,248,0.45); color: #FFFFFF; }"
)


class NeuralDeckWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("NeuralDeck")
        self.resize(1280, 820)
        self.setMinimumSize(1020, 680)
        self.setStyleSheet(GLOBAL_STYLES)

        self._sessions = self._load_sessions()
        self._active_session = 0
        self._session_counter = max(1, len(self._sessions))

        self._streaming_text = ""
        self._streaming_model = None
        self._flush_scheduled = False
        self._attachments = []
        self.worker = None
        self._remote_job_id = None
        self._pending_file_report = None

        self._models_worker = None
        self._update_worker = None
        self._download_worker = None
        self._pending_update_sha = ""
        self._hub_worker = None

        central = QWidget()
        self.setCentralWidget(central)
        root = QHBoxLayout(central)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        self._build_sidebar(root)
        self._build_main(root)

        self._update_ram()

        self._ram_timer = QTimer(self)
        self._ram_timer.timeout.connect(self._update_ram)
        if HAS_PSUTIL:
            self._ram_timer.start(2000)

        self._rebuild_tabs()
        self._apply_appearance()
        self._load_models()
        self._update_stack()
        if not CFG.get("hub_skipped") and not (
                CFG.get("hub_url") and CFG.get("access_code") and CFG.get("access_password")):
            dlg = AccessDialog(None)
            if dlg.exec() == QDialog.DialogCode.Accepted:
                vals = dlg.get_values()
                CFG.update(vals)
                # «Пропустить — локальный ИИ» запоминаем: иначе диалог хаба
                # всплывает при КАЖДОМ запуске у локальных пользователей.
                CFG["hub_skipped"] = not bool(vals.get("hub_url"))
                self._save_config()
                self.status_lbl.setText("Подключение к хабу сохранено")
            else:
                raise SystemExit(0)
        self._start_hub_if_configured()
        QTimer.singleShot(800, self._first_run_check)

        if CFG.get("animations", True):
            self.setWindowOpacity(0.0)
            self._fade_animation = QPropertyAnimation(self, b"windowOpacity", self)
            self._fade_animation.setDuration(220)
            self._fade_animation.setStartValue(0.0)
            self._fade_animation.setEndValue(1.0)
            self._fade_animation.start()

        delay = int(CFG.get("update_delay_sec", 2) or 0)
        if CFG.get("auto_check_updates", True):
            QTimer.singleShot(max(100, delay * 1000), self._check_updates)

    def _send_btn_style(self):
        c1, c2, c3, c4 = ACCENTS.get(CFG.get("accent_color", "blue"), ACCENTS["blue"])
        return SEND_BTN_STYLE_TEMPLATE.replace("__C1__", c1).replace("__C2__", c2).replace("__C3__", c3).replace("__C4__", c4)

    def _apply_appearance(self):
        fs = int(CFG.get("font_size", 12))
        self.chat_view.setFont(QFont("Segoe UI", fs))
        self.chat_view.document().setDefaultStyleSheet(
            f"body {{ color: #F0F4F8; font-family: Segoe UI; font-size: {fs}pt; }} "
            "p { margin-top: 6px; margin-bottom: 6px; line-height: 150%; } "
            "li { margin-top: 2px; margin-bottom: 2px; } "
            "strong { color: #FFFFFF; } "
            f"code {{ font-family: Consolas; font-size: {max(9, fs-1)}pt; color: #79C0FF; }} "
            f"pre {{ font-family: Consolas; font-size: {max(9, fs-1)}pt; color: #79C0FF; "
            "background-color: #161B22; }"
        )
        self._set_generating(self._busy())
        self._rebuild_chat_html()

    def _load_sessions(self):
        if not CFG.get("autosave_sessions", True):
            return [{"name": "Сессия 1", "messages": []}]
        try:
            if os.path.isfile(SESSIONS_PATH):
                with open(SESSIONS_PATH, "r", encoding="utf-8") as f:
                    data = json.load(f)
                sessions = data.get("sessions", []) if isinstance(data, dict) else []
                cleaned = []
                for item in sessions:
                    if not isinstance(item, dict):
                        continue
                    name = str(item.get("name") or "Чат")
                    messages = item.get("messages", [])
                    if not isinstance(messages, list):
                        messages = []
                    valid = []
                    for msg in messages:
                        if isinstance(msg, dict) and msg.get("role") in ("user", "ai"):
                            valid.append({
                                "role": msg["role"],
                                "text": str(msg.get("text", "")),
                                "model": str(msg.get("model", "")),
                                "ts": float(msg.get("ts", time.time())),
                            })
                    cleaned.append({"name": name, "messages": valid})
                if cleaned:
                    return cleaned
        except Exception:
            logging.exception("Не удалось загрузить историю чатов")
        return [{"name": "Сессия 1", "messages": []}]

    def _save_sessions(self):
        if not CFG.get("autosave_sessions", True):
            return
        try:
            temp_path = SESSIONS_PATH + ".tmp"
            with open(temp_path, "w", encoding="utf-8") as f:
                json.dump({"sessions": self._sessions}, f, ensure_ascii=False, indent=2)
            os.replace(temp_path, SESSIONS_PATH)
        except Exception:
            logging.exception("Не удалось сохранить историю чатов")

    def _clear_all_history_cb(self):
        self._sessions = [{"name": "Сессия 1", "messages": []}]
        self._active_session = 0
        self._session_counter = 1
        self._save_sessions()
        self._rebuild_tabs()
        self._rebuild_chat_html()
        self._update_stack()
        self.status_lbl.setText("История чатов очищена")

    def _current_msgs(self):
        return self._sessions[self._active_session]["messages"]

    def _opencode_exe(self):
        return CFG.get("opencode_exe") or OPENCODE_EXE

    def _build_sidebar(self, root):
        sidebar = QFrame()
        sidebar.setObjectName("Sidebar")
        sidebar.setFixedWidth(280)
        lay = QVBoxLayout(sidebar)
        lay.setContentsMargins(14, 16, 14, 14)
        lay.setSpacing(10)

        brand_row = QHBoxLayout()
        brand_row.setSpacing(10)
        brand_row.addWidget(AIOrb(28))
        brand_col = QVBoxLayout()
        brand_col.setSpacing(1)
        brand_title = QLabel("NeuralDeck")
        brand_title.setStyleSheet(
            "font-size: 16px; font-weight: 800; color: #F0F4F8; letter-spacing: 0.3px;"
        )
        brand_sub = QLabel("Local AI Client")
        brand_sub.setStyleSheet("font-size: 10px; color: #7C8AA5; font-weight: 500;")
        brand_col.addWidget(brand_title)
        brand_col.addWidget(brand_sub)
        brand_row.addLayout(brand_col)
        brand_row.addStretch(1)
        lay.addLayout(brand_row)

        id_frame = QFrame()
        id_frame.setStyleSheet(
            "QFrame { background: rgba(255,255,255,0.045); "
            "border: 1px solid rgba(148,163,184,0.16); border-radius: 12px; }"
        )
        id_lay = QHBoxLayout(id_frame)
        id_lay.setContentsMargins(10, 7, 6, 7)
        id_lay.setSpacing(6)
        id_cap = QLabel("ID:")
        id_cap.setStyleSheet("font-size: 11px; color: #7C8AA5; font-weight: 600;")
        self.id_value = QLabel(DEVICE_ID)
        self.id_value.setStyleSheet(
            "font-size: 14px; font-weight: 700; color: #7DD3FC; letter-spacing: 1px;"
        )
        self.btn_copy_id = QPushButton()
        self.btn_copy_id.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_copy_id.setFixedSize(26, 26)
        self.btn_copy_id.setIcon(make_icon("copy", "#9AA7BD", 15))
        self.btn_copy_id.setIconSize(QSize(15, 15))
        self.btn_copy_id.setStyleSheet(ICON_BTN_STYLE)
        self.btn_copy_id.setToolTip("Скопировать ID")
        self.btn_copy_id.clicked.connect(self._copy_id)
        id_lay.addWidget(id_cap)
        id_lay.addWidget(self.id_value, 1)
        id_lay.addWidget(self.btn_copy_id)
        lay.addWidget(id_frame)

        self.hub_status_lbl = QLabel("Хаб: не задан")
        self.hub_status_lbl.setStyleSheet(
            "font-size: 11px; color: #7C8AA5; font-weight: 500;"
        )
        lay.addWidget(self.hub_status_lbl)

        lay.addStretch(1)

        self.btn_settings = QPushButton("  Настройки")
        self.btn_settings.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_settings.setIcon(make_icon("settings", "#9AA7BD", 14))
        self.btn_settings.setIconSize(QSize(14, 14))
        self.btn_settings.setMinimumHeight(34)
        self.btn_settings.setStyleSheet(
            "QPushButton { background: rgba(255,255,255,0.045); color: #E6EDF3; "
            "border: 1px solid rgba(148,163,184,0.18); border-radius: 11px; "
            "padding: 6px 12px; font-size: 12px; font-weight: 600; text-align: left; } "
            "QPushButton:hover { background: rgba(56,189,248,0.1); "
            "border-color: rgba(56,189,248,0.4); color: #FFFFFF; }"
        )
        self.btn_settings.clicked.connect(self._open_settings)
        lay.addWidget(self.btn_settings)

        ram_card = QFrame()
        ram_card.setStyleSheet(
            "QFrame { background: rgba(255,255,255,0.045); "
            "border: 1px solid rgba(148,163,184,0.16); border-radius: 12px; }"
        )
        ram_lay = QVBoxLayout(ram_card)
        ram_lay.setContentsMargins(10, 9, 10, 9)
        ram_lay.setSpacing(6)
        ram_top = QHBoxLayout()
        ram_cap = QLabel("RAM")
        ram_cap.setStyleSheet(
            "font-size: 10px; color: #7C8AA5; font-weight: 700;"
        )
        self.ram_val_lbl = QLabel("—")
        self.ram_val_lbl.setStyleSheet(
            "font-size: 10px; color: #9AA7BD; font-weight: 600;"
        )
        ram_top.addWidget(ram_cap)
        ram_top.addStretch(1)
        ram_top.addWidget(self.ram_val_lbl)
        ram_lay.addLayout(ram_top)

        self.ram_bar = QProgressBar()
        self.ram_bar.setRange(0, 100)
        self.ram_bar.setTextVisible(False)
        self.ram_bar.setFixedHeight(4)
        ram_lay.addWidget(self.ram_bar)
        lay.addWidget(ram_card)

        self.status_lbl = QLabel("Готов к работе")
        self.status_lbl.setStyleSheet(
            "font-size: 11px; color: #7C8AA5; font-weight: 500;"
        )
        lay.addWidget(self.status_lbl)

        root.addWidget(sidebar)

    def _build_main(self, root):
        main_frame = QFrame()
        main_frame.setStyleSheet("background: transparent;")
        main_lay = QVBoxLayout(main_frame)
        main_lay.setContentsMargins(0, 0, 0, 0)
        main_lay.setSpacing(0)

        header = QFrame()
        header.setObjectName("Header")
        header.setFixedHeight(52)
        h_lay = QHBoxLayout(header)
        h_lay.setContentsMargins(14, 10, 14, 10)
        h_lay.setSpacing(6)

        self.tabs_widget = QWidget()
        self.tabs_widget.setStyleSheet("background: transparent;")
        self.tabs_lay = QHBoxLayout(self.tabs_widget)
        self.tabs_lay.setContentsMargins(0, 0, 0, 0)
        self.tabs_lay.setSpacing(4)
        h_lay.addWidget(self.tabs_widget, 1)

        self.btn_new_session = QPushButton("+")
        self.btn_new_session.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_new_session.setFixedSize(32, 32)
        self.btn_new_session.setToolTip("Новая сессия")
        self.btn_new_session.setStyleSheet(
            "QPushButton { background: transparent; color: #9AA7BD; "
            "border: 1px solid rgba(148,163,184,0.18); border-radius: 10px; "
            "font-size: 16px; font-weight: 600; padding: 0; } "
            "QPushButton:hover { background: rgba(56,189,248,0.1); "
            "color: #F0F4F8; border-color: rgba(56,189,248,0.4); }"
        )
        self.btn_new_session.clicked.connect(self._new_session)
        h_lay.addWidget(self.btn_new_session, 0, Qt.AlignmentFlag.AlignVCenter)

        self.btn_clear = QPushButton()
        self.btn_clear.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_clear.setFixedSize(32, 32)
        self.btn_clear.setIcon(make_icon("trash", "#9AA7BD", 16))
        self.btn_clear.setIconSize(QSize(16, 16))
        self.btn_clear.setStyleSheet(ICON_BTN_STYLE)
        self.btn_clear.setToolTip("Очистить текущий чат")
        self.btn_clear.clicked.connect(self._clear_chat)
        h_lay.addWidget(self.btn_clear, 0, Qt.AlignmentFlag.AlignVCenter)

        self.btn_update = QPushButton("Проверить обновления")
        self.btn_update.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_update.setStyleSheet(SMALL_BTN_STYLE)
        self.btn_update.clicked.connect(self._check_updates_manual)
        h_lay.addWidget(self.btn_update, 0, Qt.AlignmentFlag.AlignVCenter)

        main_lay.addWidget(header)

        self.stack = QStackedWidget()

        empty_page = QWidget()
        ep_lay = QHBoxLayout(empty_page)
        ep_lay.setContentsMargins(24, 24, 24, 24)
        ep_lay.addStretch(1)
        self.empty_state = EmptyStateWidget()
        self.empty_state.prompt_chosen.connect(self._apply_quick_prompt)
        ep_lay.addWidget(self.empty_state, 0)
        ep_lay.addStretch(1)
        self.stack.addWidget(empty_page)

        chat_page = QWidget()
        cp_lay = QHBoxLayout(chat_page)
        cp_lay.setContentsMargins(24, 16, 24, 16)
        cp_lay.addStretch(1)
        self.chat_view = QTextBrowser()
        self.chat_view.setFixedWidth(800)
        self.chat_view.setOpenExternalLinks(False)
        self.chat_view.setReadOnly(True)
        self.chat_view.setHorizontalScrollBarPolicy(
            Qt.ScrollBarPolicy.ScrollBarAlwaysOff
        )
        self.chat_view.setStyleSheet(
            "QTextBrowser { background: transparent; border: none; }"
        )
        self.chat_view.setFont(QFont("Segoe UI", int(CFG.get("font_size", 12))))
        self.chat_view.document().setDocumentMargin(6)
        cp_lay.addWidget(self.chat_view, 0)
        cp_lay.addStretch(1)
        self.stack.addWidget(chat_page)

        main_lay.addWidget(self.stack, 1)

        think_row = QWidget()
        tl = QHBoxLayout(think_row)
        tl.setContentsMargins(24, 4, 24, 4)
        tl.addStretch(1)
        self.thinking_card = ThinkingCard()
        self.thinking_card.setFixedWidth(800)
        self.thinking_card.hide()
        tl.addWidget(self.thinking_card, 0)
        tl.addStretch(1)
        main_lay.addWidget(think_row)

        self.attach_row = QWidget()
        ar = QHBoxLayout(self.attach_row)
        ar.setContentsMargins(24, 0, 24, 6)
        ar.addStretch(1)
        self.attach_container = QWidget()
        self.attach_container.setFixedWidth(800)
        self.attach_lay = QHBoxLayout(self.attach_container)
        self.attach_lay.setContentsMargins(0, 0, 0, 0)
        self.attach_lay.setSpacing(8)
        ar.addWidget(self.attach_container, 0)
        ar.addStretch(1)
        self.attach_row.hide()
        main_lay.addWidget(self.attach_row)

        input_row = QWidget()
        il = QHBoxLayout(input_row)
        il.setContentsMargins(24, 6, 24, 18)
        il.addStretch(1)

        self.input_capsule = QFrame()
        self.input_capsule.setObjectName("InputCapsule")
        self.input_capsule.setFixedWidth(800)
        self.input_capsule.setStyleSheet(CAPSULE_STYLE)

        cap = QVBoxLayout(self.input_capsule)
        cap.setContentsMargins(12, 8, 10, 8)
        cap.setSpacing(6)

        self.input_edit = QTextEdit()
        self.input_edit.setAcceptRichText(False)
        self.input_edit.setUndoRedoEnabled(True)
        self.input_edit.setTabChangesFocus(False)
        self.input_edit.setPlaceholderText(
            "Напишите запрос... (Enter — отправить, Shift+Enter — новая строка)"
        )
        self.input_edit.setMinimumHeight(38)
        self.input_edit.setMaximumHeight(160)
        self.input_edit.setSizePolicy(
            QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed
        )
        self.input_edit.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop)
        self.input_edit.document().setDocumentMargin(0)
        self.input_edit.setStyleSheet(
            "QTextEdit { background: transparent; border: none; "
            "color: #F0F4F8; font-size: 14px; padding: 4px 2px; "
            "selection-background-color: #0EA5E9; selection-color: #FFFFFF; }"
        )
        self.input_edit.installEventFilter(self)
        self.input_edit.textChanged.connect(self._adjust_input_height)
        cap.addWidget(self.input_edit, 0)

        bottom = QHBoxLayout()
        bottom.setSpacing(6)

        self.btn_attach = QPushButton()
        self.btn_attach.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_attach.setFixedSize(34, 34)
        self.btn_attach.setIcon(make_icon("attach", "#9AA7BD", 17))
        self.btn_attach.setIconSize(QSize(17, 17))
        self.btn_attach.setStyleSheet(ICON_BTN_STYLE)
        self.btn_attach.setToolTip("Прикрепить файлы")
        self.btn_attach.clicked.connect(self._pick_files)
        bottom.addWidget(self.btn_attach, 0, Qt.AlignmentFlag.AlignVCenter)

        self.model_combo = ModernComboBox()
        self.model_combo.setFixedWidth(190)
        self.model_combo.setFixedHeight(32)
        self.model_combo.currentIndexChanged.connect(self._on_model_changed)
        self.model_combo.setToolTip("Модель ИИ")
        self.model_combo.setStyleSheet(
            "QComboBox { background: rgba(255,255,255,0.045); "
            "border: 1px solid rgba(148,163,184,0.18); border-radius: 10px; "
            "padding: 2px 22px 2px 8px; color: #F0F4F8; font-size: 12px; } "
            "QComboBox:focus { border: 1px solid #38BDF8; } "
            "QComboBox::drop-down { border: none; width: 20px; } "
            "QComboBox::down-arrow { image: none; width: 0; height: 0; } "
            "QComboBox QAbstractItemView { background: #121722; color: #F0F4F8; "
            "selection-background-color: rgba(255,255,255,0.08); "
            "border: 1px solid rgba(255,255,255,0.1); outline: none; }"
        )
        bottom.addWidget(self.model_combo, 0, Qt.AlignmentFlag.AlignVCenter)

        self.btn_refresh = QPushButton()
        self.btn_refresh.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_refresh.setFixedSize(30, 30)
        self.btn_refresh.setIcon(make_icon("refresh", "#9AA7BD", 14))
        self.btn_refresh.setIconSize(QSize(14, 14))
        self.btn_refresh.setStyleSheet(ICON_BTN_STYLE)
        self.btn_refresh.setToolTip("Обновить список моделей")
        self.btn_refresh.clicked.connect(self._load_models)
        bottom.addWidget(self.btn_refresh, 0, Qt.AlignmentFlag.AlignVCenter)

        bottom.addStretch(1)

        self.btn_send_stop = QPushButton()
        self.btn_send_stop.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_send_stop.setFixedSize(36, 36)
        self.btn_send_stop.setIconSize(QSize(18, 18))
        self._set_generating(False)
        self.btn_send_stop.clicked.connect(self._on_send_stop_clicked)
        bottom.addWidget(self.btn_send_stop, 0, Qt.AlignmentFlag.AlignVCenter)

        cap.addLayout(bottom)

        il.addWidget(self.input_capsule, 0)
        il.addStretch(1)
        main_lay.addWidget(input_row)

        root.addWidget(main_frame, 1)

    # ============== SESSIONS / TABS ==============

    def _rebuild_tabs(self):
        while self.tabs_lay.count():
            item = self.tabs_lay.takeAt(0)
            w = item.widget()
            if w is not None:
                w.deleteLater()
        for i, s in enumerate(self._sessions):
            tab = SessionTabButton(i, s["name"], active=(i == self._active_session))
            tab.clicked.connect(self._on_tab_clicked)
            tab.close_requested.connect(self._on_tab_close)
            self.tabs_lay.addWidget(tab)
        self.tabs_lay.addStretch(1)

    def _busy(self):
        return self.worker is not None and self.worker.isRunning()

    def _on_tab_clicked(self, idx):
        if idx == self._active_session:
            return
        if self._busy():
            self.status_lbl.setText("Подождите, идёт генерация…")
            return
        self._active_session = idx
        self._save_sessions()
        self._rebuild_tabs()
        self._rebuild_chat_html()
        self._update_stack()

    def _on_tab_close(self, idx):
        if self._busy():
            self.status_lbl.setText("Подождите, идёт генерация…")
            return
        if len(self._sessions) <= 1:
            return
        self._sessions.pop(idx)
        if self._active_session >= len(self._sessions):
            self._active_session = len(self._sessions) - 1
        elif self._active_session > idx:
            self._active_session -= 1
        self._save_sessions()
        self._rebuild_tabs()
        self._rebuild_chat_html()
        self._update_stack()

    def _new_session(self):
        if self._busy():
            self.status_lbl.setText("Подождите, идёт генерация…")
            return
        max_s = max(1, int(CFG.get("max_sessions", 20)))
        if len(self._sessions) >= max_s:
            remove_idx = 0 if self._active_session != 0 else 1
            if remove_idx < len(self._sessions):
                self._sessions.pop(remove_idx)
                if self._active_session > remove_idx:
                    self._active_session -= 1
        self._session_counter += 1
        self._sessions.append(
            {"name": f"Сессия {self._session_counter}", "messages": []}
        )
        self._active_session = len(self._sessions) - 1
        self._save_sessions()
        self._rebuild_tabs()
        self._rebuild_chat_html()
        self._update_stack()

    def _update_stack(self):
        msgs = self._current_msgs()
        if msgs or self._streaming_model is not None:
            self.stack.setCurrentIndex(1)
        else:
            self.stack.setCurrentIndex(0)

    # ============== INPUT / UI EVENTS ==============

    def _adjust_input_height(self):
        doc_h = self.input_edit.document().size().height()
        h = int(doc_h) + 16
        self.input_edit.setFixedHeight(max(38, min(160, h)))

    def _set_generating(self, generating):
        if generating:
            self.btn_send_stop.setIcon(make_icon("stop", "#FFFFFF", 18))
            self.btn_send_stop.setToolTip("Остановить генерацию")
            self.btn_send_stop.setStyleSheet(STOP_BTN_STYLE)
        else:
            self.btn_send_stop.setIcon(make_icon("send", "#FFFFFF", 18))
            self.btn_send_stop.setToolTip("Отправить (Enter)")
            self.btn_send_stop.setStyleSheet(self._send_btn_style())

    def eventFilter(self, obj, event):
        if obj is self.input_edit:
            et = event.type()
            if et == QEvent.Type.KeyPress:
                if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
                    if not (event.modifiers() & Qt.KeyboardModifier.ShiftModifier):
                        if not self._busy():
                            self._send_message()
                            return True
            elif et == QEvent.Type.FocusIn:
                self.input_capsule.setStyleSheet(CAPSULE_STYLE_FOCUSED)
            elif et == QEvent.Type.FocusOut:
                self.input_capsule.setStyleSheet(CAPSULE_STYLE)
        return super().eventFilter(obj, event)

    def _copy_id(self):
        QApplication.clipboard().setText(DEVICE_ID)
        self.btn_copy_id.setIcon(make_icon("check", "#22C55E", 15))
        QTimer.singleShot(
            1600,
            lambda: self.btn_copy_id.setIcon(make_icon("copy", "#9AA7BD", 15)),
        )

    def _current_workdir(self):
        wd = CFG.get("workdir") or DEFAULT_DIRECTORY
        if not os.path.isdir(wd):
            wd = DEFAULT_DIRECTORY
            CFG["workdir"] = wd
            self._save_config()
        return wd

    def _save_config(self):
        try:
            with open(CONFIG_PATH, "w", encoding="utf-8") as f:
                json.dump(CFG, f, ensure_ascii=False, indent=2)
        except Exception:
            pass

    def _open_settings(self):
        dlg = SettingsDialog(self, clear_history_cb=self._clear_all_history_cb)
        if dlg.exec() == QDialog.DialogCode.Accepted:
            values = dlg.get_values()
            _warn = []
            if not os.path.isdir(values["workdir"]):
                _warn.append("рабочая папка не найдена — заменена на папку приложения")
                values["workdir"] = DEFAULT_DIRECTORY
            if values.get("opencode_exe") and not os.path.isfile(values["opencode_exe"]):
                if os.path.isfile(OPENCODE_EXE):
                    _warn.append("opencode.exe не по указанному пути — подставлен найденный рядом")
                    values["opencode_exe"] = OPENCODE_EXE
                else:
                    _warn.append("opencode.exe не найден — положите его рядом с NeuralDeck.exe")
                    values["opencode_exe"] = OPENCODE_EXE
            _old_device_id = CFG.get("device_id", "")
            CFG.update(values)
            self._save_config()
            _new_device_id = CFG.get("device_id", "")
            if _new_device_id and _new_device_id != DEVICE_ID:
                # Без этого HubWorker (стартует ниже) поллил бы хаб со старым ID до перезапуска,
                # хотя UI уже показывал новый.
                globals()["DEVICE_ID"] = _new_device_id
            if _old_device_id and _new_device_id and _old_device_id != _new_device_id:
                try:
                    self._refresh_id_displays(_old_device_id, _new_device_id)
                except Exception:
                    pass
            try:
                logging.getLogger().setLevel(getattr(logging, CFG.get("log_level", "INFO"), logging.INFO))
            except Exception:
                pass
            self._apply_appearance()
            self._load_models()
            self._start_hub_if_configured()
            self.status_lbl.setText(
                "Предупреждение: " + "; ".join(_warn) if _warn else "Настройки сохранены")

    def _ask_access(self):
        if CFG.get("hub_url") and CFG.get("access_code") and CFG.get("access_password"):
            return
        dlg = AccessDialog(self)
        if dlg.exec() == QDialog.DialogCode.Accepted:
            vals = dlg.get_values()
            CFG.update(vals)
            CFG["hub_skipped"] = not bool(vals.get("hub_url"))
            self._save_config()
            self.status_lbl.setText("Подключение к хабу сохранено")
        else:
            # Закрытие диалога посреди работы — просто отмена, приложение не трогаем.
            # (Раньше здесь стоял QApplication.quit(): крестик в диалоге убивал программу.)
            self.status_lbl.setText("Подключение к хабу не изменено")
            return

    def _refresh_id_displays(self, old_id, new_id):
        try:
            from PyQt6.QtWidgets import QLabel, QLineEdit, QPushButton
            widgets = []
            for cls in (QLabel, QLineEdit, QPushButton):
                widgets.extend(self.findChildren(cls))
            for w in widgets:
                try:
                    t = w.text() or ""
                    if old_id in t:
                        w.setText(t.replace(old_id, new_id))
                except Exception:
                    pass
        except Exception:
            pass

    def _first_run_check(self):
        if CFG.get("hub_url") and CFG.get("access_code") and CFG.get("access_password"):
            return
        exe = self._opencode_exe()
        if not os.path.isfile(exe):
            box = QMessageBox(self)
            box.setWindowTitle("NeuralDeck — первый запуск")
            box.setText(
                "Не найден opencode.exe.\n\n"
                "NeuralDeck использует opencode.exe для работы с локальными моделями. "
                "Укажите путь к нему в настройках или скачайте opencode с официального сайта."
            )
            box.setStandardButtons(QMessageBox.StandardButton.Open | QMessageBox.StandardButton.Cancel)
            box.button(QMessageBox.StandardButton.Open).setText("Открыть настройки")
            if box.exec() == QMessageBox.StandardButton.Open:
                self._open_settings()

    def _load_models(self):
        if self._models_worker is not None and self._models_worker.isRunning():
            return
        exe = self._opencode_exe()
        self.status_lbl.setText("Загрузка списка моделей…")
        self._models_worker = ModelsWorker(
            exe, self._current_workdir(),
            filter_local=bool(CFG.get("filter_local_models", True))
        )
        self._models_worker.loaded.connect(self._on_models_loaded)
        self._models_worker.start()

    def _on_models_loaded(self, models, error):
        global LOADED_MODELS
        if error:
            self.status_lbl.setText("Ошибка OpenCode: " + error)
            return
        prev_data = self.model_combo.currentData() or CFG.get("model")
        self.model_combo.blockSignals(True)
        try:
            self.model_combo.clear()
            LOADED_MODELS = list(models)
            for model in models:
                self.model_combo.addItem(short_model_name(model), model)
            if models:
                if CFG.get("auto_pick_best_model", True) and prev_data not in models:
                    target = pick_best_model(models)
                else:
                    target = prev_data if prev_data in models else pick_best_model(models)
                self.model_combo.setCurrentIndex(models.index(target))
                CFG["model"] = target
                self._save_config()
                self.status_lbl.setText(f"Моделей загружено: {len(models)}")
            else:
                self.status_lbl.setText("Модели не найдены")
        finally:
            self.model_combo.blockSignals(False)

    def _on_model_changed(self, idx):
        if idx < 0:
            return
        full = self.model_combo.itemData(idx)
        if full:
            CFG["model"] = full
            self._save_config()

    def _update_ram(self):
        if not HAS_PSUTIL:
            self.ram_val_lbl.setText("N/A")
            self.ram_bar.setValue(0)
            return
        try:
            mem = psutil.virtual_memory()
            self.ram_bar.setValue(int(mem.percent))
            self.ram_val_lbl.setText(
                f"{mem.used / 1024 ** 3:.1f} / "
                f"{mem.total / 1024 ** 3:.0f} GB ({mem.percent:.0f}%)"
            )
        except Exception:
            self.ram_val_lbl.setText("N/A")

    def _apply_quick_prompt(self, text):
        self.input_edit.setPlainText(text)
        self.input_edit.setFocus()
        cur = self.input_edit.textCursor()
        cur.movePosition(cur.MoveOperation.End)
        self.input_edit.setTextCursor(cur)

    def _pick_files(self):
        paths, _ = QFileDialog.getOpenFileNames(
            self, "Прикрепить файлы", self._current_workdir(), "Все файлы (*.*)"
        )
        if not paths:
            return
        max_chars = max(1000, int(CFG.get("max_attach_chars", 20000)))
        for p in paths:
            try:
                with open(p, "r", encoding="utf-8", errors="replace") as f:
                    content = f.read(max_chars)
                self._attachments.append(
                    {"name": os.path.basename(p), "path": p, "content": content}
                )
            except Exception:
                pass
        self._render_attachments()

    def _render_attachments(self):
        while self.attach_lay.count():
            item = self.attach_lay.takeAt(0)
            w = item.widget()
            if w is not None:
                w.deleteLater()
        if not self._attachments:
            self.attach_row.hide()
            return
        self.attach_row.show()
        for idx, fobj in enumerate(self._attachments):
            chip = QPushButton("  " + fobj["name"] + "  ×")
            chip.setCursor(Qt.CursorShape.PointingHandCursor)
            chip.setIcon(make_icon("attach", "#38BDF8", 13))
            chip.setIconSize(QSize(13, 13))
            chip.setStyleSheet(
                "QPushButton { background: rgba(56,189,248,0.1); color: #7DD3FC; "
                "border: 1px solid rgba(56,189,248,0.25); border-radius: 12px; "
                "padding: 4px 10px; font-size: 11px; font-weight: 600; } "
                "QPushButton:hover { background: rgba(248,113,113,0.15); "
                "color: #FCA5A5; border-color: rgba(248,113,113,0.35); }"
            )
            chip.clicked.connect(
                lambda checked=False, i=idx: self._remove_attachment(i)
            )
            self.attach_lay.addWidget(chip)
        self.attach_lay.addStretch(1)

    def _remove_attachment(self, idx):
        if 0 <= idx < len(self._attachments):
            self._attachments.pop(idx)
            self._render_attachments()

    def _compose_html(self):
        fs = int(CFG.get("font_size", 12))
        show_time = bool(CFG.get("show_time", True))
        show_model = bool(CFG.get("show_model_badge", True))
        parts = []
        for msg in self._current_msgs():
            ts = msg.get("ts")
            if msg["role"] == "user":
                parts.append(build_user_html(msg["text"], ts, show_time, fs))
            else:
                parts.append(
                    build_ai_html(
                        msg["text"],
                        short_model_name(msg.get("model", "")),
                        ts, show_time, show_model, fs
                    )
                )
            parts.append('<p style="margin:0; font-size:6pt;">&nbsp;</p>')
        if self._streaming_model is not None and self._streaming_text.strip():
            parts.append(
                build_ai_html(
                    self._streaming_text,
                    short_model_name(self._streaming_model),
                    time.time(), show_time, show_model, fs
                )
            )
            parts.append('<p style="margin:0; font-size:6pt;">&nbsp;</p>')
        return (
            '<html><body style="background-color:#0B0E14; color:#F0F4F8;">'
            + "".join(parts)
            + "</body></html>"
        )

    def _rebuild_chat_html(self):
        sb = self.chat_view.verticalScrollBar()
        at_bottom = sb.value() >= sb.maximum() - 30
        self.chat_view.setHtml(self._compose_html())
        if at_bottom and CFG.get("autoscroll", True):
            sb = self.chat_view.verticalScrollBar()
            sb.setValue(sb.maximum())

    def _build_history_text(self):
        limit = int(CFG.get("history_messages", 6))
        if CFG.get("fast_mode", False):
            limit = min(limit, 4)
        recent = self._current_msgs()[-max(2, min(30, limit)):]
        lines = []
        for m in recent:
            if m["role"] == "user":
                lines.append("User: " + m["text"])
            else:
                lines.append("Assistant: " + m["text"])
        return "\n".join(lines)

    def _on_send_stop_clicked(self):
        if self._busy():
            self.thinking_card.set_status("Останавливаю генерацию…")
            self.worker.stop()
        else:
            self._send_message()

    def _send_message(self):
        if self._busy():
            return
        text = self.input_edit.toPlainText().strip()
        if not text and not self._attachments:
            return

        attach_paths = [f.get("path", "") for f in self._attachments if f.get("path")]
        _exe_path = self._opencode_exe()
        _exe_ok = bool(_exe_path and os.path.isfile(_exe_path))
        use_hub = bool(
            str(CFG.get("hub_url", "")).strip()
            and str(CFG.get("access_code", "")).strip()
            and str(CFG.get("access_password", "")).strip()
        )
        # Задачи с хаба всегда локальные; иначе сначала локальный ИИ (он видит файлы ПК).
        prefer_local = bool(CFG.get("prefer_local_model", True)) or self._remote_job_id is not None
        use_local = _exe_ok and (prefer_local or not use_hub)

        prompt_for_ai = ""
        if use_local:
            # Файлы уходят через --file + лежат в workdir: не раздуваем argv содержимым.
            prompt_for_ai = text if text else "Проанализируй прикреплённые файлы."
            if attach_paths:
                prompt_for_ai += "\n\nПрикреплённые файлы: " + ", ".join(
                    os.path.basename(p) for p in attach_paths
                )
        else:
            parts = []
            for f in self._attachments:
                parts.append("--- Файл: " + f["name"] + " ---\n" + f.get("content", ""))
            if parts:
                prompt_for_ai += (
                    "Прикреплённые файлы:\n" + "\n\n".join(parts) + "\n\n"
                )
            prompt_for_ai += text if text else "Проанализируй прикреплённые файлы."

        display_text = text if text else "(вложения)"
        if self._attachments:
            display_text += "\n\nВложения: " + ", ".join(
                f["name"] for f in self._attachments
            )

        model = self.model_combo.currentData() or CFG.get("model", DEFAULT_MODEL)

        history = self._build_history_text()
        sys_prompt = CFG.get("system_prompt", "")
        if sys_prompt and not history.strip():
            prompt_for_ai = sys_prompt + "\n\n" + prompt_for_ai

        self.input_edit.clear()
        self._adjust_input_height()
        self._attachments.clear()
        self._render_attachments()

        self._current_msgs().append({
            "role": "user",
            "text": display_text,
            "ts": time.time()
        })
        self._save_sessions()
        self._streaming_text = ""
        self._streaming_model = model
        self._rebuild_chat_html()
        self._update_stack()

        self.thinking_card.set_status(DEFAULT_STATUSES[0])
        self.thinking_card.show()
        self._set_generating(True)
        self.status_lbl.setText("Генерация ответа…")

        if use_local:
            self.worker = OpenCodeWorker(
                prompt_for_ai, model, self._current_workdir(), history,
                exe=_exe_path,
                timeout=int(CFG.get("opencode_timeout", 300)),
                extra_args=str(CFG.get("opencode_extra_args", "")),
                hide_console=bool(CFG.get("hide_console", True)),
                encoding=str(CFG.get("encoding", "utf-8")),
                allow_edits=bool(CFG.get("allow_file_edits", True)),
                attach_files=attach_paths,
            )
        elif use_hub:
            self.worker = RemoteChatWorker(
                CFG["hub_url"], CFG["access_code"], CFG["access_password"],
                prompt_for_ai, model,
                proxy_url=str(CFG.get("proxy_url", "")),
                groq_key=str(CFG.get("groq_api_key", "")),
            )
        else:
            self.worker = RemoteChatWorker(
                "", "", "", prompt_for_ai, model,
                proxy_url=str(CFG.get("proxy_url", "")),
                groq_key=str(CFG.get("groq_api_key", "")),
            )
        self.worker.chunk.connect(self._on_chunk)
        self.worker.status.connect(self._on_status)
        self.worker.done.connect(self._on_done)
        if isinstance(self.worker, OpenCodeWorker):
            self.worker.files_changed.connect(self._on_files_changed)
        self.worker.start()

    def _on_chunk(self, chunk):
        self._streaming_text += chunk
        if not self._flush_scheduled:
            self._flush_scheduled = True
            QTimer.singleShot(120, self._flush_stream)

    def _flush_stream(self):
        self._flush_scheduled = False
        self._rebuild_chat_html()

    def _on_status(self, text):
        self.thinking_card.set_status(text)

    def _on_files_changed(self, report):
        self._pending_file_report = report
        try:
            n = len(report.get("changes", []))
            self.status_lbl.setText(f"ИИ изменил файлов: {n}")
        except Exception:
            pass

    def _show_pending_file_report(self):
        report = self._pending_file_report
        self._pending_file_report = None
        if not report or not report.get("changes"):
            return
        workdir = self._current_workdir()
        labels = {"created": "Создан", "modified": "Изменён", "deleted": "Удалён"}
        lines = [
            f"{labels.get(c.get('action', ''), c.get('action', '?'))}: {c.get('path', '')}"
            for c in report["changes"]
        ]
        dlg = QDialog(self)
        dlg.setWindowTitle("ИИ изменил файлы в рабочей папке")
        dlg.setMinimumSize(720, 520)
        lay = QVBoxLayout(dlg)
        lay.addWidget(QLabel(
            "Локальный ИИ выполнил правки на диске. Проверьте список и diff ниже — "
            "правки можно откатить из резервной копии, сделанной перед запуском."))
        lay.addWidget(QLabel("\n".join(lines)))
        no_backup = report.get("no_backup") or []
        if no_backup:
            lay.addWidget(QLabel(
                "Внимание: резервной копии НЕТ для этих файлов (большой размер) — "
                "откат их не восстановит:\n" + "\n".join(no_backup)))
        diff_view = QTextEdit()
        diff_view.setReadOnly(True)
        diff_view.setPlainText(report.get("diff", "") or "(diff недоступен для бинарных файлов)")
        diff_view.setStyleSheet("font-family: Consolas; font-size: 11px;")
        lay.addWidget(diff_view, 1)
        btn_row = QHBoxLayout()
        btn_open = QPushButton("Открыть папку проекта")
        btn_open.clicked.connect(lambda: _open_folder_quiet(workdir))
        btn_rollback = QPushButton("Откатить правки")
        # Откат созданных файлов не требует бэкапа (их просто удаляем),
        # поэтому кнопка активна и при пустой backup_dir (созданы только новые файлы).
        btn_rollback.setEnabled(
            bool(report.get("backup_dir"))
            or any(c.get("action") == "created" for c in report.get("changes", []))
        )
        btn_keep = QPushButton("Оставить изменения")
        btn_keep.clicked.connect(dlg.accept)
        btn_row.addWidget(btn_open)
        btn_row.addStretch(1)
        btn_row.addWidget(btn_rollback)
        btn_row.addWidget(btn_keep)
        lay.addLayout(btn_row)

        def _rollback():
            confirm = QMessageBox.question(
                self, "Откат правок",
                "Вернуть файлы из резервной копии и удалить созданные ИИ файлы?")
            if confirm != QMessageBox.StandardButton.Yes:
                return
            n = restore_project_backup(workdir, report.get("backup_dir", ""),
                                       report.get("changes", []))
            msg = f"Откачено файлов: {n}"
            _nb = report.get("no_backup") or []
            if _nb:
                msg += (f"\nНе восстановлено (не было резервной копии): "
                        f"{len(_nb)} — проверьте вручную: " + ", ".join(_nb))
            QMessageBox.information(self, "Откат", msg)
            dlg.accept()

        btn_rollback.clicked.connect(_rollback)
        try:
            dlg.exec()
        finally:
            bak = report.get("backup_dir", "")
            if bak and os.path.isdir(bak):
                shutil.rmtree(bak, ignore_errors=True)
            self.status_lbl.setText("Готов к работе")

    def _on_done(self, final, ok, elapsed):
        self.thinking_card.hide()
        self._set_generating(False)
        self.status_lbl.setText("Готов к работе" if ok else "Остановлено")

        text = final.strip() if final else ""
        if not text:
            text = self._streaming_text.strip()
        if not text:
            text = (
                "Генерация остановлена." if not ok
                else "Модель не выдала текст."
            )

        if self._streaming_model:
            self._current_msgs().append({
                "role": "ai",
                "text": text,
                "model": self._streaming_model,
                "ts": time.time()
            })
        self._streaming_text = ""
        self._streaming_model = None
        self._save_sessions()
        self._rebuild_chat_html()
        self._update_stack()

        if self._remote_job_id is not None and self._hub_worker is not None:
            try:
                self._hub_worker.send_result(self._remote_job_id, text)
            except Exception:
                logging.exception("Не удалось вернуть результат в хаб")
            self._remote_job_id = None

        self.worker = None
        self._show_pending_file_report()

    def _clear_chat(self):
        if self.worker is not None:
            try:
                self.worker.blockSignals(True)
                self.worker.stop()
            except Exception:
                pass
            self.worker = None
        self._current_msgs().clear()
        self._save_sessions()
        self._streaming_text = ""
        self._streaming_model = None
        self._pending_file_report = None
        self._attachments.clear()
        self._render_attachments()
        self.chat_view.clear()
        self.thinking_card.hide()
        self._set_generating(False)
        self.status_lbl.setText("История очищена")
        self._update_stack()

    # ============== HUB ==============

    def _start_hub_if_configured(self):
        if self._hub_worker is not None:
            try:
                self._hub_worker.stop()
                self._hub_worker.wait(1000)
            except Exception:
                pass
            self._hub_worker = None
        hub = (CFG.get("hub_url") or "").strip()
        if not hub or not CFG.get("enable_hub", True):
            self.hub_status_lbl.setText("Хаб: не задан" if not hub else "Хаб: отключён")
            return
        self._hub_worker = HubWorker(
            hub, DEVICE_ID,
            device_name=str(CFG.get("device_name", "MyPC")),
            proxy_url=str(CFG.get("proxy_url", "")),
        )
        self._hub_worker.job_received.connect(self._on_hub_job)
        self._hub_worker.hub_status.connect(self._on_hub_status)
        self._hub_worker.start()
        self.hub_status_lbl.setText("Хаб: подключение…")

    def _on_hub_status(self, text, ok):
        self.hub_status_lbl.setText(text)

    def _on_hub_job(self, prompt, model, job_id):
        if self._busy():
            if self._hub_worker is not None:
                self._hub_worker.send_result(job_id, "Устройство занято другим запросом.")
            return
        if CFG.get("confirm_remote_edits", True):
            edits_note = (
                "Локальный ИИ сможет читать и изменять файлы в рабочей папке:\n"
                f"{self._current_workdir()}\n\n"
                if CFG.get("allow_file_edits", True)
                else "Редактирование файлов отключено в настройках.\n\n"
            )
            answer = QMessageBox.question(
                self, "Задача с хаба / Telegram",
                edits_note + f"Выполнить задачу?\n\n{prompt[:500]}",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            )
            if answer != QMessageBox.StandardButton.Yes:
                if self._hub_worker is not None:
                    self._hub_worker.send_result(job_id, "Пользователь отклонил задачу на устройстве.")
                return
        session_name = "Telegram"
        target_idx = None
        for i, s in enumerate(self._sessions):
            if s["name"] == session_name:
                target_idx = i
                break
        if target_idx is None:
            self._sessions.append({"name": session_name, "messages": []})
            target_idx = len(self._sessions) - 1
            self._session_counter = max(self._session_counter, target_idx + 1)
        self._active_session = target_idx
        self._rebuild_tabs()

        if model:
            idx = self.model_combo.findData(model)
            if idx >= 0:
                self.model_combo.setCurrentIndex(idx)

        self._remote_job_id = job_id
        self.input_edit.setPlainText(prompt)
        self._update_stack()
        self._send_message()

    # ============== UPDATES ==============

    def _check_updates(self):
        url = (CFG.get("update_url") or "").strip()
        if not url:
            return
        if self._update_worker is not None and self._update_worker.isRunning():
            return
        self._update_worker = UpdateWorker(
            url, APP_VERSION, proxy_url=str(CFG.get("proxy_url", ""))
        )
        self._update_worker.update_available.connect(self._on_update_available)
        self._update_worker.update_checked.connect(self._on_update_checked)
        self._update_worker.start()

    def _check_updates_manual(self):
        url = (CFG.get("update_url") or "").strip()
        if not url:
            self.status_lbl.setText(
                "Update URL не задан: Настройки → «Сеть, хаб и обновления» → "
                "https://api.github.com/repos/bymerkirill-cyber/NeuralDeck/releases/latest")
            return
        self.status_lbl.setText("Проверка обновлений…")
        self._check_updates()

    def _on_update_checked(self, found, message):
        if not found:
            self.status_lbl.setText(message)

    def _on_update_available(self, info):
        version = info["version"]
        notes = info.get("notes", "")
        text = f"Доступна новая версия NeuralDeck: {version}\n\n{notes}\n\nСкачать и установить сейчас?"
        box = QMessageBox(self)
        box.setWindowTitle("Доступно обновление")
        box.setText(text)
        box.setStandardButtons(QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No)
        if box.exec() != QMessageBox.StandardButton.Yes:
            return
        if not getattr(sys, "frozen", False):
            QMessageBox.information(
                self, "Обновление",
                "Приложение запущено из исходного кода — автоустановка возможна только для собранного .exe.",
            )
            return
        exe_path = get_current_exe()
        if not exe_path:
            return
        new_path = exe_path + ".new"
        self._pending_update_sha = str(info.get("sha256", "") or "").strip().lower()
        self.status_lbl.setText("Скачивание обновления…")
        self._download_worker = DownloadWorker(
            info["url"], new_path, proxy_url=str(CFG.get("proxy_url", "")),
            expected_sha256=self._pending_update_sha,
        )
        self._download_worker.progress.connect(self._on_download_progress)
        self._download_worker.done.connect(self._on_download_done)
        self._download_worker.start()

    def _on_download_progress(self, pct):
        self.status_lbl.setText(f"Скачивание обновления… {pct}%")

    def _on_download_done(self, path, ok, error):
        if not ok:
            self.status_lbl.setText("Ошибка загрузки: " + error)
            return
        self.status_lbl.setText("Установка обновления…")
        exe_path = get_current_exe()
        if not exe_path:
            self.status_lbl.setText("Не найден путь .exe")
            return
        bat_path = os.path.join(os.path.dirname(exe_path), "_neuraldeck_update.bat")
        exe_name = os.path.basename(exe_path)
        bak_path = exe_path + ".bak"
        bak_name = exe_name + ".bak"

        def _q(p):
            # Путь в кавычках; % удваиваем, иначе batch разберёт его как переменную.
            return '"' + str(p).replace("%", "%%") + '"'

        # Старый .exe не удаляется первым, а переименовывается в .bak:
        # если move нового файла не удастся, bat вернёт старый и запустит его,
        # вместо того чтобы оставить пользователя вообще без приложения.
        bat_lines = [
            "@echo off",
            "chcp 65001 >nul",
            "timeout /t 2 /nobreak >nul",
            f"if exist {_q(bak_path)} del /f /q {_q(bak_path)}",
            f"ren {_q(exe_path)} {_q(bak_name)} || goto rename_failed",
            f"move /y {_q(path)} {_q(exe_path)} >nul || goto move_failed",
            f'start "" {_q(exe_path)}',
            "timeout /t 3 /nobreak >nul",
            f"del /f /q {_q(bak_path)}",
            'del /f /q "%~f0"',
            "exit /b 0",
            ":move_failed",
            f"ren {_q(bak_path)} {_q(exe_name)}",
            f'start "" {_q(exe_path)}',
            'del /f /q "%~f0"',
            "exit /b 1",
            ":rename_failed",
            'del /f /q "%~f0"',
            "exit /b 1",
        ]
        try:
            # utf-8-sig + chcp 65001: кириллические пути не ломаются о OEM-кодировку cmd.
            with open(bat_path, "w", encoding="utf-8-sig", newline="") as f:
                f.write("\r\n".join(bat_lines) + "\r\n")
            subprocess.Popen(
                ["cmd", "/c", bat_path],
                creationflags=0x08000000,
                close_fds=True,
            )
            os._exit(0)
        except Exception as e:
            self.status_lbl.setText("Ошибка установки: " + str(e))

    def closeEvent(self, event):
        try:
            if self.worker is not None:
                self.worker.stop()
                self.worker.wait(500)
                self.worker = None
            if self._hub_worker is not None:
                self._hub_worker.stop()
                self._hub_worker.wait(500)
                self._hub_worker = None
            if self._download_worker is not None:
                self._download_worker.stop()
            self._save_sessions()
        except Exception:
            logging.exception("Ошибка при закрытии приложения")
        event.accept()


def main():
    app = QApplication(sys.argv)
    app.setStyle("Fusion")
    # Тёмная палитра — чтобы системные диалоги (QMessageBox, QFileDialog и т.п.)
    # не выбивались светлыми окнами из тёмного интерфейса.
    pal = QPalette()
    pal.setColor(QPalette.ColorRole.Window, QColor("#0A0D13"))
    pal.setColor(QPalette.ColorRole.WindowText, QColor("#EEF2F8"))
    pal.setColor(QPalette.ColorRole.Base, QColor("#0E131D"))
    pal.setColor(QPalette.ColorRole.AlternateBase, QColor("#121826"))
    pal.setColor(QPalette.ColorRole.Text, QColor("#EEF2F8"))
    pal.setColor(QPalette.ColorRole.Button, QColor("#151B29"))
    pal.setColor(QPalette.ColorRole.ButtonText, QColor("#EEF2F8"))
    pal.setColor(QPalette.ColorRole.Highlight, QColor("#0EA5E9"))
    pal.setColor(QPalette.ColorRole.HighlightedText, QColor("#FFFFFF"))
    pal.setColor(QPalette.ColorRole.PlaceholderText, QColor("#7C8AA5"))
    pal.setColor(QPalette.ColorRole.ToolTipBase, QColor("#151B29"))
    pal.setColor(QPalette.ColorRole.ToolTipText, QColor("#EEF2F8"))
    app.setPalette(pal)
    win = NeuralDeckWindow()
    win.show()
    sys.exit(app.exec())


if __name__ == "__main__":
    main()





