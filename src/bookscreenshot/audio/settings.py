"""User-adjustable audio options: master volume plus on/off and volume per event."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from .events import SoundEvent


def _percent(value: Any, default: int) -> int:
    try:
        return max(0, min(100, int(round(float(value)))))
    except (TypeError, ValueError):
        return default


@dataclass
class EventSetting:
    enabled: bool = True
    volume: int = 100  # percent
    use_custom: bool = True  # False = always the default sound


@dataclass
class AudioSettings:
    master_volume: int = 100
    events: dict[str, EventSetting] = field(
        default_factory=lambda: {event.value: EventSetting() for event in SoundEvent}
    )

    def event(self, event: SoundEvent) -> EventSetting:
        return self.events.setdefault(event.value, EventSetting())

    def is_enabled(self, event: SoundEvent) -> bool:
        return self.event(event).enabled

    def uses_custom(self, event: SoundEvent) -> bool:
        return self.event(event).use_custom

    def volume_for(self, event: SoundEvent) -> float:
        """Final loudness 0.0 .. 1.0 (event volume scaled by the master volume)."""
        return self.master_volume / 100.0 * self.event(event).volume / 100.0

    def to_dict(self) -> dict[str, Any]:
        return {
            "master_volume": self.master_volume,
            "events": {
                name: {
                    "enabled": item.enabled,
                    "volume": item.volume,
                    "use_custom": item.use_custom,
                }
                for name, item in self.events.items()
            },
        }


def settings_from_dict(data: Any) -> AudioSettings:
    """Forgiving loader: unknown or invalid values fall back to the defaults."""
    settings = AudioSettings()
    if not isinstance(data, dict):
        return settings
    settings.master_volume = _percent(data.get("master_volume"), 100)
    saved = data.get("events")
    if isinstance(saved, dict):
        for event in SoundEvent:
            item = saved.get(event.value)
            if isinstance(item, dict):
                settings.events[event.value] = EventSetting(
                    enabled=bool(item.get("enabled", True)),
                    volume=_percent(item.get("volume"), 100),
                    use_custom=bool(item.get("use_custom", True)),
                )
    return settings
