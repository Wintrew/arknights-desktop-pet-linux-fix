"""Per-operator preferences for offline visits, shared by both menus."""
from PySide6.QtCore import QObject, Signal

from deskpet.animation.role_assets import pack_id


class LocalVisitBlocks(QObject):
    changed = Signal(str, bool)

    def __init__(self, settings):
        super().__init__()
        self.settings = settings

    def is_blocked(self, role):
        # All outfits of one operator share the same stable resource ID.
        return self.settings.value(f"localVisitBlocks/{pack_id(role)}", False, type=bool)

    def set_blocked(self, role, blocked):
        if self.is_blocked(role) == blocked:
            return
        key = f"localVisitBlocks/{pack_id(role)}"
        if blocked:
            self.settings.setValue(key, True)
        else:
            self.settings.remove(key)
        self.changed.emit(role, blocked)

    def action_text(self, role):
        return "解除单机串门屏蔽" if self.is_blocked(role) else "屏蔽单机串门"

    def toggle(self, role):
        self.set_blocked(role, not self.is_blocked(role))
