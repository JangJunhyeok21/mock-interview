"""면접 화면 위 실시간 시선 표시기: 시선이 실제로 추적되는지 눈으로 확인하는 용도."""
from __future__ import annotations

import collections

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QFont, QPainter, QPen
from PySide6.QtWidgets import QWidget

from .style import AMBER, INK, LINE, MUTED, PINE, SURFACE

GOOD = QColor(PINE)
BAD = QColor(AMBER)
IDLE = QColor(MUTED)


class GazeIndicator(QWidget):
    """가운데 십자 = 카메라 렌즈, 초록 사각형 = 응시로 인정하는 범위.
    점 = 머리+눈동자를 합친 시선, 빈 원 = 머리 방향만. 화면(거울 모드)에서 보이는 방향대로 움직인다."""

    W, H = 176, 198

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFixedSize(self.W, self.H)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self.tol = 12.0
        self.mirror = True
        self.face = False
        self.looking = False
        self.calibrated = False
        self.stale = False
        self.gaze = (0.0, 0.0)
        self.head = (0.0, 0.0)
        self.trail: collections.deque = collections.deque(maxlen=14)
        self.ratio: float | None = None
        self._n = 0
        self._hit = 0

    # -------------------------------------------------- 상태 갱신
    def reset_ratio(self, active: bool):
        self._n = self._hit = 0
        self.ratio = 0.0 if active else None

    def update_state(self, *, face: bool, looking: bool, eff_x=0.0, eff_y=0.0, head_x=0.0, head_y=0.0,
                     stale=False, count=False):
        sx = -1.0 if self.mirror else 1.0  # 거울 화면에서는 좌우를 뒤집어 보이는 방향과 맞춘다
        self.face, self.looking, self.stale = face, looking, stale
        if face:
            self.gaze = (sx * eff_x, eff_y)
            self.head = (sx * head_x, head_y)
            self.trail.append(self.gaze)
        if count:
            self._n += 1
            self._hit += int(face and looking)
            self.ratio = self._hit / self._n
        self.update()

    # -------------------------------------------------- 그리기
    def _label(self) -> tuple[str, QColor]:
        if self.stale:
            return "분석 대기 중…", IDLE
        if not self.face:
            return "얼굴을 찾지 못함", BAD
        if self.looking:
            return "렌즈 응시 중", GOOD
        x, y = self.gaze
        tol = self.tol
        parts = []
        if y < -tol * 1.1:
            parts.append("위")
        elif y > tol * 1.1:
            parts.append("아래")
        if x < -tol:
            parts.append("왼쪽")
        elif x > tol:
            parts.append("오른쪽")
        return ("·".join(parts) or "벗어남") + " 보는 중", BAD

    def paintEvent(self, _e):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setPen(QPen(QColor(LINE), 1))
        p.setBrush(QColor(SURFACE))
        p.drawRoundedRect(QRectF(0.5, 0.5, self.W - 1, self.H - 1), 10, 10)

        f = QFont(self.font())
        f.setPixelSize(12)
        p.setFont(f)
        p.setPen(QColor(MUTED))
        p.drawText(QRectF(12, 6, self.W - 24, 18), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
                   "시선" + ("" if self.calibrated else " (보정 전)"))

        # 플롯 영역: ±3×허용각
        side = self.H - 26 - 46
        box = QRectF((self.W - side) / 2, 26, side, side)
        cx, cy = box.center().x(), box.center().y()
        rng = self.tol * 3.0
        sc = (box.width() / 2) / rng

        def pt(x, y):
            x = max(-rng, min(rng, x))
            y = max(-rng, min(rng, y))
            return QPointF(cx + x * sc, cy + y * sc)

        p.setPen(QPen(QColor("#E6EAEC"), 1))
        p.setBrush(QColor("#F7F9F8"))
        p.drawRoundedRect(box, 6, 6)
        p.drawLine(QPointF(box.left(), cy), QPointF(box.right(), cy))
        p.drawLine(QPointF(cx, box.top()), QPointF(cx, box.bottom()))
        # 응시 인정 범위
        tw, th = self.tol * sc, self.tol * 1.1 * sc
        p.setPen(QPen(GOOD, 1.2, Qt.PenStyle.DashLine))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawRoundedRect(QRectF(cx - tw, cy - th, 2 * tw, 2 * th), 4, 4)
        p.setPen(QPen(QColor(MUTED), 1))
        p.drawEllipse(QPointF(cx, cy), 2.5, 2.5)

        if self.face and not self.stale:
            col = GOOD if self.looking else BAD
            n = len(self.trail)
            p.setPen(Qt.PenStyle.NoPen)
            for i, (x, y) in enumerate(self.trail):
                c = QColor(col)
                c.setAlpha(int(20 + 80 * (i + 1) / max(1, n)))
                p.setBrush(c)
                p.drawEllipse(pt(x, y), 2.2, 2.2)
            # 머리 방향(빈 원)
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.setPen(QPen(QColor(INK), 1.3))
            p.drawEllipse(pt(*self.head), 6.5, 6.5)
            # 시선(점)
            p.setPen(QPen(QColor(SURFACE), 2))
            p.setBrush(col)
            p.drawEllipse(pt(*self.gaze), 5.5, 5.5)

        text, col = self._label()
        f.setPixelSize(13)
        f.setBold(True)
        p.setFont(f)
        p.setPen(col)
        y0 = box.bottom() + 6
        p.drawText(QRectF(12, y0, self.W - 24, 18), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, text)
        f.setBold(False)
        f.setPixelSize(11)
        p.setFont(f)
        p.setPen(QColor(MUTED))
        sub = "점 시선   ○ 머리   G 숨기기"
        if self.ratio is not None:
            sub = f"이번 답변 응시 {self.ratio * 100:.0f}%"
        p.drawText(QRectF(12, y0 + 18, self.W - 24, 16), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, sub)
        p.end()
