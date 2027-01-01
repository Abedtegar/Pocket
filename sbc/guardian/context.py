"""Wadah semua komponen yang sedang berjalan, dibagikan ke API."""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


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
    mic: Any = None
    listen: Any = None
    child: Any = None
    devices: Any = None    # HP yang memantau (login)
    speedtest: Any = None
    extra: dict = field(default_factory=dict)
