"""Desktop band preferences and audience reactions. RHINE owns all audio analysis."""
from pathlib import Path
from time import monotonic

from PySide6.QtCore import QSignalBlocker
from PySide6.QtWidgets import QFileDialog, QMessageBox, QPushButton

from deskpet.animation.music import Rhythm
from deskpet.animation.role_assets import PackError, import_role_pack
from deskpet.ensemble import SLOTS, number, packs
from deskpet.ensemble.audience import BandAudience
from deskpet.ensemble.stage import Ensemble, role_for
from deskpet.network.file_widgets import label
from deskpet.rehearsal.server import RehearsalServer


class Rehearsal:
    def __init__(self, desk):
        self.server = RehearsalServer(desk.settings, desk.home)
        self.band = Ensemble(desk, self.server)
        self.audience = BandAudience(desk, self.band)
        self.cheering = desk.settings.value("rehearsal/cheering", True, type=bool)
        self.rhythm = None
        self.job = ""
        self.server.mixChanged.connect(self._mix)
        self.server.playbackSync.connect(self._sync)
        self.server.start()

    def set_cheering(self, enabled):
        self.cheering = enabled
        if not enabled:
            self.audience.clear()
        self.server.settings.setValue("rehearsal/cheering", enabled)

    def _mix(self, message):
        self.rhythm = None
        if message.get("job") != self.job:
            self.audience.clear()
        self.job = message.get("job", "") if message.get("enabled") else ""

    def _sync(self, message):
        if not self.job or message.get("job") != self.job:
            return
        self.rhythm = None
        now = monotonic()
        if not message.get("playing") or message.get("muted") or now >= self.band.cheer_until:
            self.audience.clear()
            return
        rate = min(4., max(.1, number(message.get("rate"), 1.)))
        bpm = number(message.get("bpm"))
        period = 60./bpm if 30 <= bpm <= 300 else .55
        elapsed = (number(message.get("positionMs"))-number(message.get("beat0Ms")))/1000
        self.rhythm = Rhythm(audible=now, origin=now-elapsed/rate, period=period/rate,
                             locked=30 <= bpm <= 300, energy=.65)

    def cheer_for(self, role, now):
        if (not self.cheering or not self.band.enabled or self.rhythm is None
                or now-self.rhythm.audible >= .85 or now >= self.band.cheer_until or not self.band.players):
            return None
        if any(player.role == role for player in self.band.players.values()):
            return None
        return self.rhythm

    def close(self):
        self.server.close()
        self.band.release()


def add_page(dialog):
    """Use the same controls, portraits and sizing as the rest of the pet settings."""
    from .settings import Switch, choice, row, section

    rehearsal = dialog.desk.rehearsal
    server, band = rehearsal.server, rehearsal.band
    dialog.band_tab = dialog.tabs.count()
    layout = dialog.page("音乐与乐队")
    section(layout, "播放器联动")
    status = label("", dialog, 12)
    status.setWordWrap(True)
    row(layout, "连接 RHINE 播放器", Switch(server.enabled, server.set_enabled), status)
    dialog.band_switch = Switch(band.enabled, band.set_enabled)
    row(layout, "桌面乐队", dialog.band_switch,
        label("拖动成员调整站位。休止 1 秒后待机。", dialog, 12))
    dialog.auto_band_switch = Switch(server.auto_band, server.set_auto_band)
    dialog.auto_band_switch.setObjectName("everySongBand")
    row(layout, "每首歌自动加载乐队", dialog.auto_band_switch,
        label("普通播放和连续分轨也显示成员", dialog, 12))
    dialog.cheer_switch = Switch(rehearsal.cheering, rehearsal.set_cheering)
    row(layout, "其他干员应援", dialog.cheer_switch,
        label("其他干员会先走到空位，再跟着起舞", dialog, 12))
    section(layout, "乐队成员")
    import_button = QPushButton("导入角色资源")
    row(layout, "角色资源", import_button, label("与「切换干员」共用资源，可多选 ZIP 文件", dialog, 12))
    detail = label("", dialog, 12)
    detail.setWordWrap(True)
    detail.setObjectName("muted")
    layout.addWidget(detail)
    selectors = {}
    for slot, title in SLOTS.items():
        if slot == "other":
            continue
        box = choice([], "", lambda name, key=slot: band.set_role(key, name))
        row(layout, title, box)
        selectors[slot] = box
    layout.addStretch()

    def refresh_roles(*, imported=False):
        missing = []
        for slot, box in selectors.items():
            roles = packs.candidates(slot)
            if not roles and slot not in ("choir", "strings"):
                missing.append(SLOTS[slot])
            current = role_for(server.settings, slot)
            with QSignalBlocker(box):
                box.clear()
                box.addItem("不显示", "")
                for role in roles:
                    box.addItem(role, role)
                box.setCurrentIndex(box.findData(current))
                box.setEnabled(bool(roles))
        message = "只列出有对应动作的干员，同一干员只登台一次。"
        if getattr(dialog.desk, "desktop_pet_limit", 10) < 6:
            message += "同时显示五位成员和常驻桌宠，请调高「桌面人数上限」。"
        if missing:
            message += "缺少" + "、".join(missing) + "的演奏动作。可导入角色资源，或到「切换干员」一键下载全部。"
        detail.setText(message)
        if imported:
            band.reload_roles()
        else:
            band.rebuild()

    def import_packs():
        paths, _ = QFileDialog.getOpenFileNames(dialog, "导入角色资源", "", "角色资源包 (*.zip)")
        errors = []
        for path in paths:
            try:
                import_role_pack(path)
            except (OSError, PackError) as error:
                errors.append(f"{Path(path).name} · {error}")
        if paths:
            refresh_roles(imported=True)
            import_button.setToolTip(f"已导入 {len(paths)-len(errors)} 个角色资源包")
        if errors:
            QMessageBox.warning(dialog, "部分角色资源未导入", "\n".join(errors))

    import_button.clicked.connect(import_packs)
    dialog.tabs.currentChanged.connect(lambda index: refresh_roles() if index == dialog.band_tab else None)
    refresh_roles()

    def refresh():
        status.setText(server.connection_status)
        dialog.band_switch.setChecked(band.enabled)
        dialog.band_switch.setEnabled(server.enabled)
        dialog.auto_band_switch.setChecked(server.auto_band)
        dialog.auto_band_switch.setEnabled(server.enabled and band.enabled)
        dialog.cheer_switch.setEnabled(server.enabled and band.enabled)

    dialog.refresh_rehearsal = refresh
    refresh()
