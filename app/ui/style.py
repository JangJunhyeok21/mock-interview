"""화면 테마.

방향: 면접 화면은 밝게(화면 빛이 얼굴을 비춰 웹캠 화질과 표정 분석에 유리), 질문 문장만 명조로 크게.
나머지는 조용한 고딕 + 강조색 하나(소나무 녹색). 빨강은 녹화 중 표시에만 쓴다.
"""
from __future__ import annotations

from PySide6.QtGui import QColor, QFont, QFontDatabase, QPalette

# ---- 색
PAPER = "#F2F4F3"      # 바탕
SURFACE = "#FFFFFF"    # 패널·입력칸
INK = "#18232E"        # 본문 글자
MUTED = "#5E6A74"      # 보조 글자
LINE = "#D9DFE2"       # 테두리
PINE = "#2D6A57"       # 강조(주요 버튼, 응시 OK, 진행)
PINE_DARK = "#235545"
PINE_TINT = "#E2EEE9"  # 선택 배경
RECORD = "#C93C3C"     # 녹화 중
AMBER = "#B7791F"      # 경고 글자

SANS_CANDIDATES = ["Noto Sans KR", "Malgun Gothic", "맑은 고딕"]
SERIF_CANDIDATES = ["Noto Serif KR", "HANBatang", "Batang", "바탕"]


def _pick(cands: list[str]) -> str:
    fams = set(QFontDatabase.families())
    return next((c for c in cands if c in fams), cands[-1])


def fonts() -> tuple[str, str]:
    return _pick(SANS_CANDIDATES), _pick(SERIF_CANDIDATES)


def build_qss(sans: str, serif: str) -> str:
    return f"""
* {{ font-family: "{sans}"; font-size: 14px; color: {INK}; }}
QMainWindow, QWidget#page, QWidget#interview {{ background: {PAPER}; }}
QToolTip {{ background: {INK}; color: {SURFACE}; border: none; padding: 4px 8px; }}

QLabel#h1 {{ font-size: 28px; font-weight: 700; }}
QLabel#h2 {{ font-size: 16px; font-weight: 700; }}
QLabel#muted, QLabel#hint {{ color: {MUTED}; }}
QLabel#hint {{ font-size: 13px; }}
QLabel#score {{ font-size: 44px; font-weight: 700; color: {PINE}; }}

QFrame#drop {{ background: {SURFACE}; border: 1.5px dashed #AEB9BF; border-radius: 14px; }}
QFrame#drop[hover="true"] {{ background: {PINE_TINT}; border: 1.5px solid {PINE}; }}
QLabel#dropTitle {{ font-size: 22px; font-weight: 700; }}
QLabel#dropTitleSmall {{ font-size: 15px; font-weight: 700; }}

QPushButton {{ background: {SURFACE}; border: 1px solid {LINE}; border-radius: 8px; padding: 7px 14px; }}
QPushButton:hover {{ border-color: #B6C0C5; background: #F7F9F8; }}
QPushButton:pressed {{ background: {PINE_TINT}; }}
QPushButton:focus {{ border: 1.5px solid {PINE}; }}
QPushButton:disabled {{ color: #A3ACB2; }}
QPushButton#primary {{ background: {PINE}; color: {SURFACE}; border: none; font-weight: 700; padding: 11px 22px; font-size: 15px; }}
QPushButton#primary:hover {{ background: {PINE_DARK}; }}
QPushButton#primary:focus {{ border: 2px solid {INK}; }}
QPushButton#primary:disabled {{ background: #A9BDB6; }}
QPushButton#ghost {{ background: transparent; border: none; color: {MUTED}; padding: 6px 8px; }}
QPushButton#ghost:hover {{ color: {INK}; }}

QLineEdit, QPlainTextEdit, QTableWidget, QListWidget {{
  background: {SURFACE}; border: 1px solid {LINE}; border-radius: 8px; padding: 5px;
  selection-background-color: {PINE_TINT}; selection-color: {INK}; }}
QLineEdit:focus, QPlainTextEdit:focus {{ border: 1.5px solid {PINE}; }}
QSpinBox, QComboBox {{ min-height: 28px; }}
QTableWidget {{ gridline-color: #EDF0F1; padding: 0; }}
QTableWidget::item {{ padding: 0 6px; }}
QTableWidget::item:selected {{ background: {PINE_TINT}; color: {INK}; }}
QListWidget::item {{ padding: 9px 6px; border-bottom: 1px solid #EDF0F1; }}
QListWidget::item:selected {{ background: {PINE_TINT}; color: {INK}; }}
QHeaderView::section {{ background: {SURFACE}; color: {MUTED}; border: none; border-bottom: 1px solid {LINE};
  padding: 7px 6px; font-weight: 600; font-size: 13px; }}

QGroupBox {{ background: {SURFACE}; border: 1px solid {LINE}; border-radius: 12px; margin-top: 24px;
  padding: 10px 12px 10px 12px; font-weight: 700; }}
QGroupBox::title {{ subcontrol-origin: margin; left: 2px; top: 2px; padding: 0; color: {INK}; }}
QGroupBox QLabel, QGroupBox QCheckBox {{ font-weight: 400; }}
QSlider::groove:horizontal {{ height: 4px; background: {LINE}; border-radius: 2px; }}
QSlider::sub-page:horizontal {{ background: {PINE}; border-radius: 2px; }}
QSlider::handle:horizontal {{ background: {SURFACE}; border: 1.5px solid {PINE}; width: 14px; height: 14px;
  margin: -6px 0; border-radius: 8px; }}
QProgressBar {{ background: #E3E8EA; border: none; border-radius: 3px; max-height: 6px; min-height: 6px; }}
QProgressBar::chunk {{ background: {PINE}; border-radius: 3px; }}
QProgressBar#recording::chunk {{ background: {RECORD}; }}
QProgressBar#mic {{ max-height: 4px; min-height: 4px; border-radius: 2px; }}
QSplitter::handle {{ background: transparent; width: 14px; }}
QScrollBar:vertical {{ background: transparent; width: 8px; margin: 2px; }}
QScrollBar::handle:vertical {{ background: #C3CCD1; border-radius: 3px; min-height: 30px; }}
QScrollBar::handle:vertical:hover {{ background: #9FAAB0; }}
QScrollBar:horizontal {{ background: transparent; height: 8px; margin: 2px; }}
QScrollBar::handle:horizontal {{ background: #C3CCD1; border-radius: 3px; min-width: 30px; }}
QScrollBar::add-line, QScrollBar::sub-line {{ width: 0; height: 0; }}
QScrollBar::add-page, QScrollBar::sub-page {{ background: transparent; }}
QScrollArea {{ background: transparent; }}

/* 면접 화면 */
QLabel#question {{ font-family: "{serif}"; font-size: 38px; font-weight: 600; color: {INK}; }}
QLabel#progress {{ font-size: 15px; font-weight: 700; }}
QLabel#category {{ font-size: 15px; color: {MUTED}; }}
QLabel#status {{ font-size: 17px; color: {MUTED}; }}
QLabel#status[rec="true"] {{ color: {RECORD}; font-weight: 700; }}
QLabel#warn {{ font-size: 16px; font-weight: 700; color: {AMBER}; }}
QLabel#selfview {{ background: #DCE2E4; border-radius: 10px; color: {MUTED}; }}
QLabel#preview {{ font-family: "{serif}"; font-size: 19px; font-weight: 600; }}
"""


def apply_theme(app) -> None:
    app.setStyle("Fusion")
    sans, serif = fonts()
    f = QFont(sans)
    f.setPixelSize(14)
    app.setFont(f)
    pal = QPalette()
    for role, col in (
        (QPalette.ColorRole.Window, PAPER), (QPalette.ColorRole.Base, SURFACE),
        (QPalette.ColorRole.AlternateBase, "#F7F9F8"), (QPalette.ColorRole.Button, SURFACE),
        (QPalette.ColorRole.Text, INK), (QPalette.ColorRole.WindowText, INK), (QPalette.ColorRole.ButtonText, INK),
        (QPalette.ColorRole.Highlight, PINE), (QPalette.ColorRole.HighlightedText, SURFACE),
        (QPalette.ColorRole.PlaceholderText, "#8C979F"), (QPalette.ColorRole.Mid, LINE),
    ):
        pal.setColor(role, QColor(col))
    app.setPalette(pal)
    app.setStyleSheet(build_qss(sans, serif))
