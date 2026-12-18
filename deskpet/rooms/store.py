"""Catalog-pinned room ZIPs and per-user arrangements for the desktop pet."""
from functools import lru_cache
import hashlib
from http.client import HTTPException
import json
import os
from pathlib import Path
import re
import sys
import tempfile
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from deskpet import ROOT
from deskpet.animation import role_assets
from deskpet.animation.role_assets import _tls_context


_REPOSITORY = "https://raw.githubusercontent.com/tangjiewei0336/arknights-desktop-pet/refs/heads/main/room-packs/v1/"
_ID = re.compile(r"[a-zA-Z0-9_-]+")
_CHUNK = 128 * 1024


class RoomError(RuntimeError):
    """房间资源包或布置数据不可用。"""


def data_directory():
    from PySide6.QtCore import QStandardPaths

    data = QStandardPaths.writableLocation(QStandardPaths.GenericDataLocation)
    return Path(data) / "ArknightsDesktopPet" / "rooms"


@lru_cache(maxsize=1)
def catalog():
    """随程序提供缩略图和可信清单，无需联网浏览。"""
    try:
        data = json.loads((ROOT / "assets/rooms/catalog.json").read_bytes())
        if not isinstance(data, dict) or data.get("version") != 1 or not isinstance(data.get("themes"), list):
            raise RoomError("不支持的家具清单版本")
        result = {}
        for row in data["themes"]:
            key = row["id"]
            if (not _ID.fullmatch(key) or key in result or not isinstance(row["name"], str)
                    or not re.fullmatch(r"[0-9a-f]{64}", row["sha256"])
                    or any(type(row[k]) is not int or row[k] <= 0 for k in ("size", "width", "depth", "count"))):
                raise RoomError("家具清单条目无效")
            result[key] = row
        return result
    except (OSError, ValueError, KeyError, TypeError, RecursionError) as error:
        raise RoomError(f"无法读取家具清单：{error}") from error


def _theme(theme_id):
    if not isinstance(theme_id, str) or theme_id not in catalog():
        raise RoomError("未收录的家具主题")
    return catalog()[theme_id]


def preview_path(theme_id):
    return ROOT / "assets/rooms" / (_theme(theme_id)["id"] + ".jpg")


def pack_path(theme_id):
    return data_directory() / "v1" / (_theme(theme_id)["id"] + ".zip")


@lru_cache(maxsize=256)
def _digest(path, size, mtime_ns, ctime_ns, inode):
    # Cache only until the file changes or is atomically replaced. Opening the
    # picker should not read every installed theme pack on every repaint.
    digest = hashlib.sha256()
    with path.open("rb") as source:
        while chunk := source.read(_CHUNK):
            digest.update(chunk)
    return digest.hexdigest()


def identify(source):
    """按内容识别本地包，允许用户重命名下载的 ZIP。"""
    path = Path(source)
    try:
        stat = path.stat()
        matches = [row for row in catalog().values() if row["size"] == stat.st_size]
        if matches and path.is_file():
            digest = _digest(path, stat.st_size, stat.st_mtime_ns, stat.st_ctime_ns, stat.st_ino)
            for row in matches:
                if row["sha256"] == digest:
                    return row["id"]
    except OSError as error:
        raise RoomError(f"无法读取家具包：{error}") from error
    raise RoomError("家具包与当前清单不匹配，请检查版本或重新下载")


def installed(theme_id):
    try:
        return identify(pack_path(theme_id)) == theme_id
    except RoomError:
        return False


def _open_source(filename, source):
    if source is not None:
        return Path(source).open("rb")
    local = role_assets.pack_directory() / filename
    if local.is_file():
        return local.open("rb")
    override = os.environ.get("ARKNIGHTS_ROOM_PACKS")
    if override:
        directories = [Path(override), Path(override) / "v1"]
    else:
        base = Path(sys.executable).parent if getattr(sys, "frozen", False) else ROOT
        directories = [base / "room-packs/v1"]
    for directory in directories:
        archive = directory / filename
        if archive.is_file():
            return archive.open("rb")
    request = Request(_REPOSITORY + filename, headers={"User-Agent": "ArknightsDesktopPet/RoomPacks-v1"})
    response = urlopen(request, timeout=15, context=_tls_context())
    if not response.geturl().startswith("https://"):
        response.close()
        raise RoomError("家具包下载连接不安全")
    return response


def install(theme_id, source=None, *, progress=None, cancelled=None):
    """只发布与内置清单逐字节匹配的 ZIP，失败时保留原安装。"""
    row = _theme(theme_id)
    target = pack_path(theme_id)

    def check_cancelled():
        if cancelled is not None and cancelled():
            raise RoomError("已取消安装家具包")

    check_cancelled()
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=target.parent) as work:
            staged = Path(work) / target.name
            total = 0
            digest = hashlib.sha256()
            with _open_source(target.name, source) as stream, staged.open("xb") as output:
                while chunk := stream.read(_CHUNK):
                    check_cancelled()
                    total += len(chunk)
                    if total > row["size"]:
                        raise RoomError("家具包超出清单大小")
                    output.write(chunk)
                    digest.update(chunk)
                    if progress is not None:
                        progress(total, row["size"])
            check_cancelled()
            if total != row["size"] or digest.hexdigest() != row["sha256"]:
                raise RoomError("家具包校验失败，请确认选择的主题或重新下载")
            staged.replace(target)
        return target
    except HTTPError as error:
        error.close()
        if error.code == 404:
            raise RoomError("该主题尚未发布，可以导入本地家具包") from error
        raise RoomError(f"家具包下载失败，HTTP {error.code}") from error
    except (OSError, HTTPException, ValueError) as error:
        raise RoomError(f"无法安装家具包：{error}") from error


def _validate(layout):
    if not isinstance(layout, dict) or not isinstance(layout.get("items"), list):
        raise RoomError("布置格式无效")
    _theme(layout.get("theme"))
    if len(layout["items"]) > 128:
        raise RoomError("每个布置最多可放 128 件家具")
    for item in layout["items"]:
        if (not isinstance(item, dict) or not isinstance(item.get("id"), str)
                or not _ID.fullmatch(item["id"])
                or any(type(item.get(k)) is not int or not 0 <= item[k] <= 64 for k in ("x", "y"))
                or type(item.get("dir")) is not int or not 0 <= item["dir"] <= 3):
            raise RoomError("家具位置或朝向无效")
        _theme(item.get("pack"))


def _read(filename, default):
    try:
        return json.loads((data_directory() / filename).read_bytes())
    except FileNotFoundError:
        return default
    except (OSError, ValueError, RecursionError) as error:
        raise RoomError(f"无法读取房间设定：{error}") from error


def _write(filename, data):
    directory = data_directory()
    try:
        directory.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=directory) as work:
            staged = Path(work) / filename
            staged.write_text(json.dumps(data, ensure_ascii=False, allow_nan=False), encoding="utf-8")
            staged.replace(directory / filename)
    except (OSError, TypeError, ValueError, RecursionError) as error:
        raise RoomError(f"无法保存房间设定：{error}") from error


def _saved():
    data = _read("layouts.json", {})
    if not isinstance(data, dict):
        raise RoomError("自定义布置存档格式无效")
    return data


def layouts():
    """忽略损坏或当前版本不支持的单条布置，仍在存档中保留原值。"""
    try:
        saved = _saved()
    except RoomError:
        return {}
    result = {}
    for name, layout in saved.items():
        try:
            _validate(layout)
        except RoomError:
            continue
        result[name] = layout
    return result


def save_layout(name, layout):
    if not isinstance(name, str) or not 1 <= len(name.strip()) <= 64:
        raise RoomError("布置名称长度应为 1 到 64 个字符")
    _validate(layout)
    saved = _saved()
    saved[name.strip()] = layout
    _write("layouts.json", saved)


def delete_layout(name):
    saved = _saved()
    if name in saved:
        del saved[name]
        _write("layouts.json", saved)


def selected():
    """已应用的房间是独立快照，删除命名存档不影响当前画面。"""
    try:
        layout = _read("selected.json", None)
        if layout is not None:
            _validate(layout)
        return layout
    except RoomError:
        return None


def select(layout_or_None):
    if layout_or_None is not None:
        _validate(layout_or_None)
    _write("selected.json", layout_or_None)
