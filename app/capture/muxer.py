"""ffmpeg로 영상(MJPG avi) + 음성(wav) → H.264/AAC mp4."""
from __future__ import annotations

import subprocess
from pathlib import Path

import imageio_ffmpeg

CREATE_NO_WINDOW = 0x08000000


def ffmpeg_exe() -> str:
    return imageio_ffmpeg.get_ffmpeg_exe()


def mux(video: str | Path, audio: str | Path, out: str | Path, delete_video: bool = True) -> bool:
    cmd = [
        ffmpeg_exe(), "-y", "-loglevel", "error",
        "-i", str(video), "-i", str(audio),
        "-c:v", "libx264", "-preset", "veryfast", "-crf", "26", "-pix_fmt", "yuv420p",
        "-c:a", "aac", "-b:a", "128k", "-movflags", "+faststart", "-shortest", str(out),
    ]
    r = subprocess.run(cmd, capture_output=True, text=True, creationflags=CREATE_NO_WINDOW)
    ok = r.returncode == 0 and Path(out).exists()
    if ok and delete_video:
        try:
            Path(video).unlink()
        except OSError:
            pass
    return ok


def concat(mp4s: list[Path], out: Path) -> bool:
    if not mp4s:
        return False
    lst = out.with_suffix(".txt")
    lst.write_text("".join(f"file '{p.name}'\n" for p in mp4s), encoding="utf-8")
    cmd = [ffmpeg_exe(), "-y", "-loglevel", "error", "-f", "concat", "-safe", "0", "-i", str(lst), "-c", "copy", str(out)]
    r = subprocess.run(cmd, capture_output=True, text=True, cwd=str(out.parent), creationflags=CREATE_NO_WINDOW)
    lst.unlink(missing_ok=True)
    return r.returncode == 0
