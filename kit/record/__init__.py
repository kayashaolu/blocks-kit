"""What is saved about work, and what reads it back. A design writes "from kit.record import Recorder, about, flush"."""
from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from kit.record.recorder import Recorder, about, flush, trace_for

__all__ = ["Recorder", "about", "flush", "trace_for"]


def __getattr__(name: str) -> object:
    """Read when it is asked for: "python -m kit.record.standing" would else find itself loaded already, and warn."""
    if name in __all__:
        from kit.record import recorder
        return getattr(recorder, name)
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
