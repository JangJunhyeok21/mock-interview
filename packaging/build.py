"""exe 배포본 만들기.

    uv run python packaging/build.py            # 빌드 + 압축 (release/)
    uv run python packaging/build.py --no-zip   # 빌드만 (dist/MockInterview/)

결과물
    MockInterview-v<버전>-win64.zip       기본 배포본. 어느 PC에서나 CPU로 동작(음성 인식 small 모델 포함)
    MockInterview-v<버전>-gpu-cuda.zip    NVIDIA 그래픽카드용 CUDA 라이브러리 (cuda\\)
    MockInterview-v<버전>-gpu-model.zip   큰 음성 인식 모델 large-v3-turbo (models\\)
GPU 추가 파일 두 개는 기본 배포본 폴더에 그대로 풀면 된다(같은 MockInterview\\ 폴더 구조).
"""
from __future__ import annotations

import argparse
import hashlib
import json
import shutil
import subprocess
import sys
import tomllib
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DIST = ROOT / "dist" / "MockInterview"
RELEASE = ROOT / "release"
MODELS = ROOT / "models"
SITE = ROOT / ".venv" / "Lib" / "site-packages"
LIMIT = 2 * 1024**3 - 50 * 1024**2  # GitHub 릴리스 파일 하나 2GiB 제한(여유 50MB)

CUDA_DLLS = ["cublas64_12.dll", "cublasLt64_12.dll", "nvrtc64_120_0.dll", "nvrtc-builtins64_129.dll"]
CUDA_GLOBS = ["cudnn*64_9.dll"]

START_TXT = """모의면접 연습 v{ver}

실행: MockInterview.exe 를 더블클릭하세요.
처음 실행하면 Windows SmartScreen 경고가 뜰 수 있습니다(서명하지 않은 프로그램).
  "추가 정보" → "실행"을 누르면 됩니다.

질문지 양식: examples 폴더의 question_template.md / question_template.txt
사용법 전체: README.md

NVIDIA 그래픽카드가 있다면 (선택)
  첫 화면 오른쪽 위 "GPU 가속 받기"를 누르면 추가 파일(약 2.8GB)을 받아 자동으로 설치합니다.
  다시 시작하면 음성 인식이 그래픽카드로 더 빠르고 정확하게 동작합니다. CUDA를 따로 설치할 필요는 없습니다.
  (NVIDIA 드라이버는 필요합니다. 버튼이 안 보이면 그래픽카드나 드라이버를 찾지 못한 것입니다.)
  인터넷 없이 하려면 릴리스의 gpu-cuda, gpu-model zip을 받아 이 폴더 위치에 그대로 풀어도 됩니다.
  GPU가 없어도 모든 기능이 CPU로 동작합니다(답변 1분당 분석 20~40초).

기록 위치
  녹화·리포트: 문서\\MockInterview\\sessions
  설정·로그:   %LOCALAPPDATA%\\MockInterview (문제가 생기면 app.log, hang.log를 보내 주세요)
"""


def version() -> str:
    v = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))["project"]["version"]
    app_v = {}
    exec((ROOT / "app" / "version.py").read_text(encoding="utf-8"), app_v)
    if app_v["VERSION"] != v:
        raise SystemExit(f"버전 불일치: pyproject {v} / app/version.py {app_v['VERSION']}")
    return v


def sha256(p: Path) -> str:
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def build():
    for d in (ROOT / "dist", ROOT / "build" / "pyi"):
        shutil.rmtree(d, ignore_errors=True)
    subprocess.run([sys.executable, "-m", "PyInstaller", "--noconfirm", "--clean",
                    "--distpath", str(ROOT / "dist"), "--workpath", str(ROOT / "build" / "pyi"),
                    str(ROOT / "packaging" / "mock_interview.spec")], check=True, cwd=ROOT)
    # 기본 모델(MediaPipe + whisper small)
    m = DIST / "models"
    m.mkdir(exist_ok=True)
    for f in ("face_landmarker.task", "pose_landmarker_lite.task"):
        shutil.copy2(MODELS / f, m / f)
    shutil.copytree(MODELS / "whisper-small", m / "whisper-small", dirs_exist_ok=True)
    shutil.copytree(ROOT / "examples", DIST / "examples", dirs_exist_ok=True)
    shutil.copy2(ROOT / "README.md", DIST / "README.md")
    (DIST / "시작하기.txt").write_text(START_TXT.format(ver=version()), encoding="utf-8-sig")


def cuda_files() -> list[Path]:
    out = []
    bins = list(SITE.glob("nvidia/*/bin"))
    for b in bins:
        for name in CUDA_DLLS:
            if (b / name).exists():
                out.append(b / name)
        for g in CUDA_GLOBS:
            out += sorted(b.glob(g))
    return out


def zip_dir(zpath: Path, items: list[tuple[Path, str]], store: bool = False):
    method = zipfile.ZIP_STORED if store else zipfile.ZIP_DEFLATED
    with zipfile.ZipFile(zpath, "w", method, compresslevel=None if store else 6, allowZip64=True) as z:
        for src, arc in items:
            z.write(src, arc)
    size = zpath.stat().st_size
    print(f"  {zpath.name}: {size / 1024**2:,.0f} MB")
    if size > LIMIT:
        raise SystemExit(f"{zpath.name}이 GitHub 릴리스 제한(2GB)을 넘습니다")


def package():
    ver = version()
    RELEASE.mkdir(exist_ok=True)
    for old in RELEASE.glob("MockInterview-*.zip"):
        old.unlink()
    # 1) GPU 추가 파일 먼저 만들고, 2) 그 크기·SHA-256을 기본 배포본 안 gpu_addons.json에 기록한다
    cuda = [(p, f"MockInterview/cuda/{p.name}") for p in cuda_files()]
    if not cuda:
        raise SystemExit("CUDA DLL을 찾지 못했습니다 (uv sync로 nvidia-cublas-cu12, nvidia-cudnn-cu12 설치 필요)")
    gpu_zips = [RELEASE / f"MockInterview-v{ver}-gpu-cuda.zip", RELEASE / f"MockInterview-v{ver}-gpu-model.zip"]
    zip_dir(gpu_zips[0], cuda)
    turbo = MODELS / "whisper-large-v3-turbo"
    model = [(p, "MockInterview/models/whisper-large-v3-turbo/" + p.relative_to(turbo).as_posix())
             for p in sorted(turbo.rglob("*")) if p.is_file()]
    zip_dir(gpu_zips[1], model, store=True)
    (DIST / "gpu_addons.json").write_text(json.dumps({
        "version": ver,
        "files": [{"name": z.name, "size": z.stat().st_size, "sha256": sha256(z)} for z in gpu_zips],
    }, ensure_ascii=False, indent=2), encoding="utf-8")
    base = [(p, "MockInterview/" + p.relative_to(DIST).as_posix()) for p in sorted(DIST.rglob("*")) if p.is_file()]
    zip_dir(RELEASE / f"MockInterview-v{ver}-win64.zip", base)
    sums = [f"{sha256(z)}  {z.name}" for z in sorted(RELEASE.glob("MockInterview-*.zip"))]
    (RELEASE / "SHA256SUMS.txt").write_text("\n".join(sums) + "\n", encoding="utf-8")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--no-zip", action="store_true")
    ap.add_argument("--zip-only", action="store_true")
    a = ap.parse_args()
    if not a.zip_only:
        build()
    if not a.no_zip:
        package()


if __name__ == "__main__":
    main()
