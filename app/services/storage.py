"""오디오 파일 저장 — 서버 디스크(/var/mtune/audio). DB에는 경로(URL)만 남는다.

nginx가 /audio/ 를 이 디렉터리에서 직접 서빙한다 (백엔드를 거치지 않는다).
  songs/{song_id}.mp3    Active 생성곡 · 시드 공유곡
  tracks/{track_id}.mp3  Receptive 플레이리스트 트랙 (관리자 업로드)
"""
import subprocess
from pathlib import Path

from app.core.config import settings

SONGS_DIR = "songs"
TRACKS_DIR = "tracks"


def _root() -> Path:
    root = Path(settings.AUDIO_DIR)
    (root / SONGS_DIR).mkdir(parents=True, exist_ok=True)
    (root / TRACKS_DIR).mkdir(parents=True, exist_ok=True)
    return root


def save(sub_dir: str, name: str, content: bytes) -> str:
    """파일을 저장하고 공개 URL 경로(/audio/...)를 돌려준다."""
    path = _root() / sub_dir / name
    path.write_bytes(content)
    return f"/audio/{sub_dir}/{name}"


def save_song(song_id: int, content: bytes) -> str:
    return save(SONGS_DIR, f"{song_id}.mp3", content)


def save_track(track_id: int, content: bytes) -> str:
    return save(TRACKS_DIR, f"{track_id}.mp3", content)


def delete(url: str) -> None:
    """/audio/... URL에 해당하는 파일을 지운다 (없으면 조용히 넘어간다)."""
    if not url.startswith("/audio/"):
        return
    path = Path(settings.AUDIO_DIR) / url.removeprefix("/audio/")
    path.unlink(missing_ok=True)


def probe_duration_sec(content: bytes) -> int | None:
    """mp3 길이(초)를 ffprobe로 읽는다. 실패하면 None (호출부가 수동 입력을 받는다)."""
    try:
        result = subprocess.run(
            [
                "ffprobe", "-v", "error",
                "-show_entries", "format=duration",
                "-of", "default=noprint_wrappers=1:nokey=1",
                "-i", "pipe:0",
            ],
            input=content,
            capture_output=True,
            timeout=30,
        )
        if result.returncode != 0:
            return None
        return int(float(result.stdout.decode().strip()))
    except (subprocess.SubprocessError, ValueError, FileNotFoundError):
        return None
