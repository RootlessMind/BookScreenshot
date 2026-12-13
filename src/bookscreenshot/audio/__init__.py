"""Optional audio notifications (WAV built in; MP3/FLAC/OGG through optional miniaudio)."""

from .events import SoundEvent
from .service import AudioService

__all__ = ["AudioService", "SoundEvent"]
