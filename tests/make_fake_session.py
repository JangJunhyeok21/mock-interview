"""녹화 없이 분석 파이프라인을 돌려 보기 위한 가짜 세션."""
import json
import shutil
import sys
from dataclasses import asdict
from pathlib import Path

import random

from app.analysis.face import FrameFeat
from app.storage.sessions import AnswerRecord, Session

out = Path(sys.argv[1])
out.mkdir(parents=True, exist_ok=True)
wav = Path(sys.argv[2]) if len(sys.argv) > 2 else Path("tests/fixtures/sample.wav")
s = Session(dir=str(out), title="테스트 세션", created="2026-12-11 18:00", settings={},
            baseline={"yaw": 0, "pitch": 0, "gaze_x": 0.5, "gaze_y": 0.5, "calibrated": True})
random.seed(1)
for i in range(2):
    shutil.copy(wav, out / f"answer_{i+1:02d}.wav")
    frames = []
    for k in range(25 * 15):
        t = k / 15
        away = 8 < t < 11 if i == 0 else False
        frames.append(asdict(FrameFeat(t=t, face=True, yaw=random.gauss(0, 2), pitch=(18 if away else random.gauss(0, 2)),
                                       gaze_x=0.5, gaze_y=0.5, blink=0.8 if k % 50 == 0 else 0.05,
                                       smile=0.5 if t < 2 or t > 23 else 0.1, shoulder_tilt=1.0)))
    (out / f"answer_{i+1:02d}_frames.json").write_text(json.dumps(frames), encoding="utf-8")
    s.answers.append(AnswerRecord(idx=i, qid=f"q{i}", text=["1분 자기소개", "실패 경험에 대해 말씀해 주세요"][i],
                                  spoken="", keywords=["문제 해결", "현장 대응", "센서 교체", "3년"] if i == 0 else [],
                                  script="2023년 측정 오차 30% 개선 PLC" if i else "", limit=60, answer_dur=25.5,
                                  audio=f"answer_{i+1:02d}.wav", frames=f"answer_{i+1:02d}_frames.json"))
s.status = "recorded"
s.save()
print(out)
