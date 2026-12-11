"""필요한 모델을 models/ 폴더에 내려받는다. (최초 1회, 약 2GB)

    uv run python scripts/download_models.py          # 전부
    uv run python scripts/download_models.py --small  # GPU 없는 PC: whisper-small만
"""
from __future__ import annotations

import argparse
import sys
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
MODELS = ROOT / "models"
MP = {
    "face_landmarker.task": "https://storage.googleapis.com/mediapipe-models/face_landmarker/face_landmarker/float16/latest/face_landmarker.task",
    "pose_landmarker_lite.task": "https://storage.googleapis.com/mediapipe-models/pose_landmarker/pose_landmarker_lite/float16/latest/pose_landmarker_lite.task",
}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--small", action="store_true", help="large-v3-turbo를 건너뛰고 whisper-small만 받기")
    args = ap.parse_args()
    MODELS.mkdir(exist_ok=True)
    for name, url in MP.items():
        dst = MODELS / name
        if dst.exists():
            print(f"[있음] {name}")
            continue
        print(f"[받는 중] {name}")
        urllib.request.urlretrieve(url, dst)
    from faster_whisper import download_model

    names = ["small"] if args.small else ["large-v3-turbo", "small"]
    for n in names:
        dst = MODELS / f"whisper-{n}"
        if (dst / "model.bin").exists():
            print(f"[있음] whisper-{n}")
            continue
        print(f"[받는 중] whisper-{n} (용량이 커서 몇 분 걸릴 수 있습니다)")
        download_model(n, output_dir=str(dst))
    print("완료:", MODELS)
    return 0


if __name__ == "__main__":
    sys.exit(main())
