"""웹캠 프레임 → 얼굴·자세 특징(프레임별) → 답변 단위 집계."""
from __future__ import annotations

import math
import os
from dataclasses import asdict, dataclass, field

import numpy as np

os.environ.setdefault("GLOG_minloglevel", "2")
os.environ.setdefault("TF_CPP_MIN_LOG_LEVEL", "3")

from ..paths import models_dir

# 홍채·눈 랜드마크 (MediaPipe Face Mesh 478점)
L_IRIS, L_IN, L_OUT, L_UP, L_DN = 468, 133, 33, 159, 145
R_IRIS, R_IN, R_OUT, R_UP, R_DN = 473, 362, 263, 386, 374
NOSE = 1


@dataclass
class FrameFeat:
    t: float
    face: bool = False
    yaw: float = 0.0
    pitch: float = 0.0
    roll: float = 0.0
    gaze_x: float = 0.0  # 홍채 가로 위치(0.5=가운데)
    gaze_y: float = 0.0
    blink: float = 0.0
    smile: float = 0.0
    brow_down: float = 0.0
    face_cx: float = 0.5
    face_cy: float = 0.5
    shoulder_tilt: float | None = None
    hand_face: bool = False


def _rot_to_euler(m: np.ndarray) -> tuple[float, float, float]:
    r = m[:3, :3]
    sy = math.sqrt(r[0, 0] ** 2 + r[1, 0] ** 2)
    pitch = math.degrees(math.atan2(r[2, 1], r[2, 2]))
    yaw = math.degrees(math.atan2(-r[2, 0], sy))
    roll = math.degrees(math.atan2(r[1, 0], r[0, 0]))
    return yaw, pitch, roll


def _ratio(p, a, b) -> float:
    d = b - a
    return float((p - a) / d) if abs(d) > 1e-6 else 0.5


class FrameAnalyzer:
    """VIDEO 모드 MediaPipe. 한 스레드에서만 사용."""

    def __init__(self, use_pose: bool = True):
        import mediapipe as mp
        from mediapipe.tasks.python import BaseOptions, vision

        self._mp = mp
        fo = vision.FaceLandmarkerOptions(
            base_options=BaseOptions(model_asset_path=str(models_dir() / "face_landmarker.task")),
            running_mode=vision.RunningMode.VIDEO,
            num_faces=1,
            output_face_blendshapes=True,
            output_facial_transformation_matrixes=True,
        )
        self.face = vision.FaceLandmarker.create_from_options(fo)
        self.pose = None
        if use_pose:
            po = vision.PoseLandmarkerOptions(
                base_options=BaseOptions(model_asset_path=str(models_dir() / "pose_landmarker_lite.task")),
                running_mode=vision.RunningMode.VIDEO,
                num_poses=1,
            )
            self.pose = vision.PoseLandmarker.create_from_options(po)
        self._last_ms = -1
        self._n = 0

    def process(self, rgb: np.ndarray, t: float) -> FrameFeat:
        ms = int(t * 1000)
        if ms <= self._last_ms:
            ms = self._last_ms + 1
        self._last_ms = ms
        img = self._mp.Image(image_format=self._mp.ImageFormat.SRGB, data=np.ascontiguousarray(rgb))
        f = FrameFeat(t=round(t, 3))
        r = self.face.detect_for_video(img, ms)
        nose_xy = None
        if r.face_landmarks:
            lm = r.face_landmarks[0]
            f.face = True
            if r.facial_transformation_matrixes:
                f.yaw, f.pitch, f.roll = (round(v, 2) for v in _rot_to_euler(np.array(r.facial_transformation_matrixes[0])))
            if len(lm) > R_IRIS:
                lx = _ratio(lm[L_IRIS].x, lm[L_OUT].x, lm[L_IN].x)
                rx = _ratio(lm[R_IRIS].x, lm[R_IN].x, lm[R_OUT].x)
                ly = _ratio(lm[L_IRIS].y, lm[L_UP].y, lm[L_DN].y)
                ry = _ratio(lm[R_IRIS].y, lm[R_UP].y, lm[R_DN].y)
                f.gaze_x = round((lx + rx) / 2, 3)
                f.gaze_y = round((ly + ry) / 2, 3)
            xs = [p.x for p in lm]
            ys = [p.y for p in lm]
            f.face_cx = round(float(np.mean(xs)), 3)
            f.face_cy = round(float(np.mean(ys)), 3)
            nose_xy = (lm[NOSE].x, lm[NOSE].y)
            if r.face_blendshapes:
                bs = {c.category_name: c.score for c in r.face_blendshapes[0]}
                f.blink = round((bs.get("eyeBlinkLeft", 0) + bs.get("eyeBlinkRight", 0)) / 2, 3)
                f.smile = round((bs.get("mouthSmileLeft", 0) + bs.get("mouthSmileRight", 0)) / 2, 3)
                f.brow_down = round((bs.get("browDownLeft", 0) + bs.get("browDownRight", 0)) / 2, 3)
        self._n += 1
        if self.pose is not None and self._n % 3 == 0:
            pr = self.pose.detect_for_video(img, ms)
            if pr.pose_landmarks:
                pl = pr.pose_landmarks[0]
                ls, rs = pl[11], pl[12]
                if min(ls.visibility or 1, rs.visibility or 1) > 0.5:
                    f.shoulder_tilt = round(math.degrees(math.atan2(ls.y - rs.y, ls.x - rs.x + 1e-9)), 1)
                    if f.shoulder_tilt > 90:
                        f.shoulder_tilt -= 180
                    elif f.shoulder_tilt < -90:
                        f.shoulder_tilt += 180
                    sw = abs(ls.x - rs.x)
                    ref = nose_xy or (pl[0].x, pl[0].y)
                    for wi in (15, 16, 19, 20):
                        w = pl[wi]
                        if (w.visibility or 0) > 0.5 and math.dist((w.x, w.y), ref) < sw * 0.55:
                            f.hand_face = True
                            break
        return f

    def close(self):
        self.face.close()
        if self.pose is not None:
            self.pose.close()


@dataclass
class Baseline:
    yaw: float = 0.0
    pitch: float = 0.0
    gaze_x: float = 0.5
    gaze_y: float = 0.5
    calibrated: bool = False

    def to_dict(self):
        return asdict(self)


def make_baseline(frames: list[FrameFeat]) -> Baseline:
    fs = [f for f in frames if f.face and f.blink < 0.4]
    if len(fs) < 5:
        return Baseline()
    return Baseline(
        yaw=float(np.median([f.yaw for f in fs])),
        pitch=float(np.median([f.pitch for f in fs])),
        gaze_x=float(np.median([f.gaze_x for f in fs])),
        gaze_y=float(np.median([f.gaze_y for f in fs])),
        calibrated=True,
    )


def gaze_offset(f: FrameFeat, b: Baseline, cfg: dict) -> tuple[float, float, float, float]:
    """보정 기준 대비 (시선 x, 시선 y, 머리 x, 머리 y) 편차(도). 원본 영상 기준: x+ = 화면 오른쪽, y+ = 아래."""
    dyaw = f.yaw - b.yaw
    dpitch = f.pitch - b.pitch
    gx = f.gaze_x - b.gaze_x
    gy = f.gaze_y - b.gaze_y
    # 머리 회전 + 눈동자 이동을 합친 대략적 시선 편차
    eff_x = dyaw + gx * cfg.get("gaze_x_deg_per_unit", 60)
    eff_y = dpitch + gy * cfg.get("gaze_y_deg_per_unit", 45)
    return eff_x, eff_y, dyaw, dpitch


def is_looking(f: FrameFeat, b: Baseline, cfg: dict) -> bool:
    if not f.face:
        return False
    head_tol = cfg.get("head_tol_deg", 12)
    eff_x, eff_y, _, _ = gaze_offset(f, b, cfg)
    if f.blink > 0.5:
        return True  # 깜빡임은 시선 이탈로 보지 않음
    return abs(eff_x) < head_tol and abs(eff_y) < head_tol * 1.1


@dataclass
class FaceMetrics:
    frames: int = 0
    face_ratio: float = 0.0
    look_ratio: float = 0.0
    away_spans: list[tuple[float, float, str]] = field(default_factory=list)  # (시작, 끝, 방향)
    blinks_per_min: float = 0.0
    smile_ratio: float = 0.0
    smile_start: bool = False
    smile_end: bool = False
    frown_ratio: float = 0.0
    head_yaw_std: float = 0.0
    head_pitch_std: float = 0.0
    head_roll_mean: float = 0.0
    shoulder_tilt_mean: float | None = None
    hand_face_count: int = 0
    off_center_ratio: float = 0.0
    look_track: list[tuple[float, int]] = field(default_factory=list)
    baseline_calibrated: bool = False

    def to_dict(self):
        return asdict(self)


def _direction(f: FrameFeat, b: Baseline) -> str:
    if not f.face:
        return "화면 밖"
    dx = (f.yaw - b.yaw) + (f.gaze_x - b.gaze_x) * 60
    dy = (f.pitch - b.pitch) + (f.gaze_y - b.gaze_y) * 45
    if abs(dy) >= abs(dx):
        return "아래" if dy > 0 else "위"
    return "옆"


def aggregate_face(frames: list[FrameFeat], baseline: Baseline, cfg: dict | None = None) -> FaceMetrics:
    cfg = cfg or {}
    m = FaceMetrics(frames=len(frames), baseline_calibrated=baseline.calibrated)
    if not frames:
        return m
    t0, t1 = frames[0].t, frames[-1].t
    dur = max(t1 - t0, 1e-3)
    face = [f for f in frames if f.face]
    m.face_ratio = round(len(face) / len(frames), 3)
    look = [is_looking(f, baseline, cfg) for f in frames]
    m.look_ratio = round(float(np.mean(look)), 3)
    # 시선 이탈 구간 (min_away 이상)
    min_away = cfg.get("min_away_sec", 1.5)
    start = None
    for f, ok in zip(frames, look):
        if not ok and start is None:
            start = f
        elif ok and start is not None:
            if f.t - start.t >= min_away:
                m.away_spans.append((round(start.t - t0, 1), round(f.t - t0, 1), _direction(start, baseline)))
            start = None
    if start is not None and t1 - start.t >= min_away:
        m.away_spans.append((round(start.t - t0, 1), round(t1 - t0, 1), _direction(start, baseline)))
    # 그래프용 (1초 단위 응시 여부)
    sec = {}
    for f, ok in zip(frames, look):
        sec.setdefault(int(f.t - t0), []).append(ok)
    m.look_track = [(k, int(round(100 * np.mean(v)))) for k, v in sorted(sec.items())]

    if face:
        # 깜빡임: 0.5 넘었다가 내려오는 횟수
        blinks = 0
        closed = False
        for f in face:
            if f.blink > 0.5 and not closed:
                closed = True
            elif f.blink < 0.35 and closed:
                closed = False
                blinks += 1
        m.blinks_per_min = round(blinks / (dur / 60), 1)
        smile_thr = cfg.get("smile_thr", 0.35)
        m.smile_ratio = round(float(np.mean([f.smile > smile_thr for f in face])), 3)
        m.smile_start = any(f.smile > smile_thr for f in face if f.t - t0 <= 4)
        m.smile_end = any(f.smile > smile_thr for f in face if t1 - f.t <= 4)
        m.frown_ratio = round(float(np.mean([f.brow_down > 0.4 for f in face])), 3)
        m.head_yaw_std = round(float(np.std([f.yaw for f in face])), 2)
        m.head_pitch_std = round(float(np.std([f.pitch for f in face])), 2)
        m.head_roll_mean = round(float(np.mean([f.roll for f in face])), 2)
        m.off_center_ratio = round(float(np.mean([abs(f.face_cx - 0.5) > 0.18 or abs(f.face_cy - 0.45) > 0.22 for f in face])), 3)
    tilts = [f.shoulder_tilt for f in frames if f.shoulder_tilt is not None]
    if tilts:
        m.shoulder_tilt_mean = round(float(np.mean(tilts)), 1)
    hf = 0
    prev = False
    for f in frames:
        if f.hand_face and not prev:
            hf += 1
        prev = f.hand_face if f.shoulder_tilt is not None else prev
    m.hand_face_count = hf
    return m
