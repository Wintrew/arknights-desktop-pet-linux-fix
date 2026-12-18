"""Exercise the production Qt import queue on X11 using disposable copies of both ZIPs."""
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


def check(root):
    # Set XDG locations before creating any Qt object. The test confirms deletion
    # only for archives created by the builder inside this temporary directory.
    os.environ.update(XDG_CONFIG_HOME=str(root / "设置"), XDG_DATA_HOME=str(root / "本地数据"),
                      QT_QPA_PLATFORM="xcb")
    from PySide6.QtCore import QTimer
    from PySide6.QtWidgets import QApplication, QMessageBox
    from deskpet.animation import role_assets as roles
    from deskpet.desktop.resource_import import imports
    from deskpet.rooms import scene, store
    from deskpet.rooms.dialog import RoomDialog
    from pet import Amiya

    app = QApplication([])
    app.setQuitOnLastWindowClosed(False)

    def wait_for(test, seconds=90):
        deadline = time.monotonic() + seconds
        while not test():
            if time.monotonic() > deadline:
                raise TimeoutError(f"Timed out waiting for {test} on {app.platformName()}")
            app.processEvents()
            time.sleep(.01)

    # Use the actual packaged assets, rather than the full development checkout.
    roles.ASSET_ROOT = ROOT / "dist/ArknightsDesktopPet/_internal/assets"
    assert roles.installed_roles() == roles.BUILTIN_ROLES
    inbox = roles.pack_directory()
    if not all(p.resolve().is_relative_to(root) for p in (inbox, store.data_directory())):
        raise RuntimeError("The test must not access a real user profile")
    downloads = root / "下载 副本"
    subprocess.run([sys.executable, str(ROOT / "packaging/build-resource-bundles.py"),
                    "--output", str(downloads)], check=True)
    queue = imports()
    results = []
    queue.finished.connect(results.append)
    queue.start_watching()
    app.processEvents()
    unrelated = inbox / "私人资料.zip"
    unrelated.write_bytes(b"not a resource")
    dangling = inbox / "000-broken.zip"
    dangling.symlink_to(inbox / "missing")
    bundles = list(downloads.glob("*.zip"))
    assert len(bundles) == 2
    for archive in bundles:
        archive.rename(inbox / archive.name)
    wait_for(lambda: results)
    result, = results
    assert not result.failures and not result.cancelled, result.failures
    assert result.rooms == len(store.catalog()) == 142
    assert result.operators == len(roles.ROSTER) - len(roles.BUILTIN_ROLES)
    assert queue.prompt is not None and queue.prompt.defaultButton().text() == "保留压缩包"
    queue.prompt.defaultButton().click()
    wait_for(lambda: not queue.debounce.isActive())
    assert len(results) == 1 and not queue.prompt
    print(f"X11 watcher installed {result.operators} operator packs and {result.rooms} rooms", flush=True)

    pet = Amiya()
    pet.timer.stop()
    pet.show()
    theme = "furni_set_s1_01"
    layout = scene.default_layout(theme)
    store.save_layout("留存方案", layout)
    store.select(layout)
    settings = pet.show_settings()
    settings.cleanup.click()
    dialog = settings.archive_dialog
    wait_for(lambda: not dialog.working)
    files = dialog.selected()
    assert not dialog.failures, dialog.failures
    assert len(files) == result.extracted + 2
    assert {f.path for f in files} == {f.path for f in result.removable}
    if not all(f.path.resolve().parent == inbox.resolve() and f.path != unrelated for f in files):
        raise RuntimeError("Unexpected cleanup target")

    def confirm():
        box = app.activeModalWidget()
        if isinstance(box, QMessageBox) and box.windowTitle() == "确认清理":
            box.button(QMessageBox.Yes).click()

    QTimer.singleShot(0, confirm)
    dialog.remove.click()
    wait_for(lambda: not dialog.working)
    assert not dialog.failures and not any(f.path.exists() for f in files), dialog.failures
    assert unrelated.read_bytes() == b"not a resource" and dangling.is_symlink()
    dialog.close_button.click()
    settings.close()
    assert not queue.cleaning and not queue.busy
    assert len(roles.installed_roles()) == len(roles.ROSTER) == 50
    assert all(roles.role_asset_root(role, key) is not None for role in roles.ROSTER
               for key, _ in roles.outfit_choices(role, studio=True))
    assert all(store.installed(key) for key in store.catalog())
    assert store.selected() == store.layouts()["留存方案"] == layout
    print(f"Removed {len(files)} redundant ZIPs. All operators, outfits and rooms remain installed.", flush=True)

    room = RoomDialog(pet)
    room.show()
    wait_for(lambda: room.windowHandle().isExposed())
    assert room.draft == layout and room.view.frame is not None
    room.pick(7)
    width = room.view.image.width()
    room.drag(-66 * width / 840, 0, False)
    good = room.draft
    room.drag(60 * width / 840, 30 * width / 840, False)
    assert room.view.frame.blocked_index == 7
    room.drag(60 * width / 840, 30 * width / 840, True)
    assert room.draft == good and good != layout
    room.undo_button.click()
    assert room.draft == layout
    room.redo_button.click()
    assert room.draft == good
    room.undo_button.click()
    room.reject()
    for role in ("凛御银灰", "圣聆初雪", "逻各斯", "水灯心"):
        pet.switch_role(role)
        pet.repaint()
        app.processEvents()
        assert pet.windowTitle() == role and not pet.body_region.isEmpty() and not pet.grab().isNull()
    print("X11 rendered four downloaded characters and verified room drag, collision, undo and redo.", flush=True)
    pet.close()
    pet.rig.close()


if __name__ == "__main__":
    with tempfile.TemporaryDirectory(prefix="桌宠 Linux ") as tmp:
        check(Path(tmp).resolve())
