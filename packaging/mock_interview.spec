# -*- mode: python ; coding: utf-8 -*-
# PyInstaller 설정: onedir 배포본. 빌드는 packaging/build.py가 실행한다.
from pathlib import Path

from PyInstaller.utils.hooks import collect_all, collect_data_files, collect_dynamic_libs

ROOT = Path(SPECPATH).parent
APP = ROOT / "app"

datas = [
    (str(APP / "scoring" / "thresholds.yaml"), "scoring"),
    (str(APP / "report" / "template.html.j2"), "report"),
]
binaries = []
hiddenimports = ["PySide6.QtTextToSpeech", "PySide6.QtMultimedia"]

for pkg in ("mediapipe",):
    d, b, h = collect_all(pkg)
    datas += d
    binaries += b
    hiddenimports += h
for pkg in ("faster_whisper", "imageio_ffmpeg", "docx", "parselmouth"):
    datas += collect_data_files(pkg, include_py_files=False)
for pkg in ("ctranslate2", "imageio_ffmpeg"):
    binaries += collect_dynamic_libs(pkg)

# matplotlib은 mediapipe가 내부에서 import하므로 빼면 안 된다
EXCLUDES = [
    "torch", "tensorflow", "IPython", "jupyter", "pytest", "tkinter",
    "PySide6.QtWebEngineCore", "PySide6.QtWebEngineWidgets", "PySide6.QtWebEngineQuick", "PySide6.QtWebChannel",
    "PySide6.Qt3DCore", "PySide6.Qt3DRender", "PySide6.QtQuick3D", "PySide6.QtCharts", "PySide6.QtDataVisualization",
    "PySide6.QtGraphs", "PySide6.QtPdf", "PySide6.QtPdfWidgets", "PySide6.QtQml", "PySide6.QtQuick",
    "PySide6.QtQuickWidgets", "PySide6.QtDesigner", "PySide6.QtLocation", "PySide6.QtPositioning",
    "PySide6.QtSensors", "PySide6.QtBluetooth", "PySide6.QtNfc", "PySide6.QtSql", "PySide6.QtTest",
]

a = Analysis(
    [str(APP / "main.py")],
    pathex=[str(ROOT)],
    binaries=binaries,
    datas=datas,
    hiddenimports=hiddenimports,
    excludes=EXCLUDES,
    noarchive=False,
)

# CUDA(nvidia-*) DLL은 기본 배포본에서 빼고 GPU 추가 파일로 따로 배포한다
def _keep(entry):
    dest = entry[0].replace("\\", "/").lower()
    return not (dest.startswith("nvidia/") or "/nvidia/" in dest or "webengine" in dest)

a.binaries = [b for b in a.binaries if _keep(b)]
a.datas = [d for d in a.datas if _keep(d)]

pyz = PYZ(a.pure)
exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="MockInterview",
    console=False,
    icon=None,
    version=None,
)
coll = COLLECT(exe, a.binaries, a.datas, name="MockInterview")
