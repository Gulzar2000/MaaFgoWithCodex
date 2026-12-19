"""Single-carry BBC profiles re-exported from bbc_shared.bbc_profile."""
import _shared

_shared.ensure()
from bbc_shared.bbc_profile import (
    EQUIPMENT_MODES,
    SOLO_CHOICES as CHOICES,
    carry_slot,
    equipment_page,
    solo_page,
    validate_solo,
)

__all__ = [
    "CHOICES",
    "EQUIPMENT_MODES",
    "carry_slot",
    "validate_solo",
    "solo_page",
    "equipment_page",
]
