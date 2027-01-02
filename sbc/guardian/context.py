"""Wadah semua komponen yang sedang berjalan, dibagikan ke API."""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from .config import deep_merge


@dataclass
class AppContext:
    cfg: Any
    state: Any
    bus: Any
    db: Any
    snapshots: Any
    reader: Any = None
    pipeline: Any = None
    preprocessor: Any = None
    camera: Any = None
    engine: Any = None
    rules: Any = None
    telegram: Any = None
    webpush: Any = None
    speaker: Any = None
    recorder: Any = None
    power: Any = None
    sounds: Any = None
    automation: Any = None
    talk: Any = None
    audio: Any = None      # AudioStore
    clips: Any = None      # ClipStore
    mic: Any = None
    listen: Any = None
    child: Any = None
    emergency: Any = None  # panggilan darurat
    band: Any = None       # BandClient
    assist: Any = None     # PhoneAssist
    fight: Any = None      # FightMonitor
    devices: Any = None    # HP yang memantau (login)
    speedtest: Any = None
    extra: dict = field(default_factory=dict)

    async def save_overrides(self, clean: dict) -> None:
        """Terapkan pengaturan yang sudah disaring `cfg.validate_overrides`, dan simpan untuk start berikutnya."""
        self.cfg.merge(clean)
        overrides = await self.db.get_setting("config_overrides", {}) or {}
        await self.db.set_setting("config_overrides", deep_merge(overrides, clean))
