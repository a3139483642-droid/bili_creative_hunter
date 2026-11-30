from __future__ import annotations

import json
import os
from dataclasses import dataclass
from pathlib import Path

MIN_VIDEO_DURATION_SECONDS = 10
MAX_VIDEO_DURATION_SECONDS = 45


@dataclass(frozen=True)
class Config:
    project_root: Path
    client_root: Path
    ffmpeg: Path | None = None
    analysis_engine: str = "agent_native_video_recognition"
    min_age_hours: int = 24
    max_age_hours: int = 96
    min_duration: int = MIN_VIDEO_DURATION_SECONDS
    max_duration: int = MAX_VIDEO_DURATION_SECONDS
    min_views_exclusive: int = 100_000

    @classmethod
    def load(cls, project_root: Path) -> "Config":
        appdata = Path(os.environ.get("APPDATA", ""))
        client_root = appdata / "bilibili"
        config_path = project_root / "config.local.json"
        local = json.loads(config_path.read_text(encoding="utf-8-sig")) if config_path.exists() else {}
        if not isinstance(local, dict):
            raise RuntimeError("config.local.json必须为JSON对象")

        def read_int(name: str, default: int) -> int:
            raw = os.environ.get(name)
            if raw is None or raw == "":
                raw = local.get(name, default)
            try:
                return int(raw)
            except (TypeError, ValueError) as exc:
                raise RuntimeError(f"{name}必须为整数") from exc

        min_duration = read_int("BILI_MIN_DURATION", MIN_VIDEO_DURATION_SECONDS)
        max_duration = read_int("BILI_MAX_DURATION", MAX_VIDEO_DURATION_SECONDS)
        if min_duration < MIN_VIDEO_DURATION_SECONDS or max_duration > MAX_VIDEO_DURATION_SECONDS or min_duration > max_duration:
            raise RuntimeError(
                f"视频时长限制必须在 {MIN_VIDEO_DURATION_SECONDS}-{MAX_VIDEO_DURATION_SECONDS} 秒范围内，当前为 {min_duration}-{max_duration}"
            )

        ffmpeg_candidate = client_root / "ffmpeg" / "ffmpeg.exe"
        ffmpeg = ffmpeg_candidate if ffmpeg_candidate.exists() else None
        return cls(
            project_root=project_root,
            client_root=client_root,
            ffmpeg=ffmpeg,
            min_duration=min_duration,
            max_duration=max_duration,
        )
