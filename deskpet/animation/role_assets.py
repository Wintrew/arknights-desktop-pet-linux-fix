"""Catalog, installation and discovery of optional operator asset packs."""

import hashlib
from functools import lru_cache
import json
from pathlib import Path
import stat
import sys
import tempfile
from time import monotonic, sleep
from zlib import error as InvalidCompressedData

from deskpet import ROOT
from deskpet.animation.outfits import outfit_choices, valid_outfit
from deskpet.animation.performances import IDLES, IDLE_SHEET, PERFORMANCES, SHEET
from deskpet.animation.roster import ROSTER
from deskpet.desktop.single_instance import acquire_instance


BUILTIN_ROLES = ("阿米娅", "新约能天使")
PORTRAIT_PREVIEWS = "portrait-previews"
WHEELCHAIR_FILES = ("wheelchair/back.png", "wheelchair/front.png")
FLOWING_SHAPES = {
    "build_char_249_mlyss_boc#8": "effects/flowing_shape/token_10030_mlyss_wtrman_boc_8",
    "build_char_249_mlyss_ambiencesynesthesia#6": "effects/flowing_shape/token_10030_mlyss_wtrman_ambienceSynesthesia_6",
}
SOUL_SHADOWS = {
    "build_char_1035_wisdel_game#9": "effects/soul_shadow/token_10035_wisdel_wward_game_9",
    "build_char_1035_wisdel_sale#14": "effects/soul_shadow/token_10035_wisdel_wward_sale_14",
}
SHARED_FILES = ("rest_bench.png", "logos_stool.png", "effects/sprint_boom.wav", "hang/frames.json", *WHEELCHAIR_FILES,
                *(f"{stem}.{ext}" for stem in (*FLOWING_SHAPES.values(), *SOUL_SHADOWS.values())
                  for ext in ("atlas", "skel", "png")),
                *(f"{PORTRAIT_PREVIEWS}/{profile.asset}.svg" for profile in ROSTER.values()),
                *(f"portraits/{key}.png" for role in ROSTER for key, _ in outfit_choices(role, studio=True) if key))
ASSET_ROOT = ROOT / "assets"
PACK_FORMAT = 1
# Wardrobe ZIPs keep the manifest format but contain files older clients reject.
PACK_CATALOG = 2
PACK_REPOSITORY_PATH = f"role-packs/v{PACK_CATALOG}"
_GITHUB_RAW = "https://raw.githubusercontent.com/tangjiewei0336/arknights-desktop-pet/"
_PINNED_ASSETS = f"{_GITHUB_RAW}c3cbc22b7affa83f13b7de1f90b9ec2de99c04a2/assets/"
_MANIFEST = "manifest.json"
_LIMIT = 64 * 1024 * 1024
_MANIFEST_LIMIT = 32 * 1024
_CHUNK = 128 * 1024
_WHALE_PARTS = ("head", "back", "hair", "tail", "dress", "dress_back", "upper_arm", "sleeve", "hand", "thigh", "sock", "shoe")


class PackError(RuntimeError):
    """资源包无效、不可读取或下载失败。"""


def urlopen(request, *, timeout=None, context=None):
    """惰性导入 urllib，避免启动阶段加载 HTTP 与 TLS 栈。"""
    from urllib.request import urlopen as open_url

    return open_url(request, timeout=timeout, context=context)


def pack_id(role):
    """从稳定的角色资源名推导资源包标识。"""
    return role if role in PERFORMANCES else ROSTER[role].asset


def role_name(role):
    return PERFORMANCES[role].role if role in PERFORMANCES else role


def pack_filename(role):
    return f"{pack_id(role)}.zip"


def _official_pack_url(role):
    return f"{_GITHUB_RAW}refs/heads/main/{PACK_REPOSITORY_PATH}/{pack_filename(role)}"


def download_url(role):
    """返回对应 GitHub 文件的原始 ZIP 地址。"""
    return _official_pack_url(role)


def pack_directory():
    """返回当前用户可读写的角色资源包目录。"""
    from PySide6.QtCore import QStandardPaths

    data = QStandardPaths.writableLocation(QStandardPaths.GenericDataLocation)
    return Path(data) / "ArknightsDesktopPet" / "role-packs"


def _model_files(asset):
    return tuple(f"{asset}.{suffix}" for suffix in ("atlas", "skel", "png"))


def required_role_files(role):
    """列出启动角色所需的基础动画资源。"""
    if role in PERFORMANCES:
        return (SHEET,)
    profile = ROSTER[role]
    rig = profile.motion_asset or profile.asset
    files = _model_files(rig)
    if profile.asset == "dafeiyu":
        files += tuple(f"dafeiyu/{part}.png" for part in _WHALE_PARTS)
    return files


def _view_files(asset):
    dance = asset.removeprefix("build_")
    return (
        f"portraits/{asset}.png", f"back/{asset}.png", f"hang/{asset}.png",
        f"back-dance/{dance}-step.webp", f"back-dance/{dance}-glance.webp",
    )


def role_files(role):
    """列出角色包所属的服装、动作、头像和特效，旧包只需有默认模型。"""
    if role in PERFORMANCES:
        return (SHEET, IDLE_SHEET) if role in IDLES else (SHEET,)
    asset = pack_id(role)
    files = required_role_files(role)
    files += (f"portraits/{asset}.png",) if ROSTER[role].chair_only else _view_files(asset)
    for outfit, _ in outfit_choices(role, studio=True):
        if outfit:
            files += _model_files(outfit)
            files += _view_files(outfit) if valid_outfit(role, outfit) else (f"portraits/{outfit}.png",)
    if asset == "dafeiyu":
        files += ("dafeiyu/heel.png", "dafeiyu/rear_hair.png")
    if asset == "build_char_4247_oxi":
        files += ("effects/oxi_fire.png", "effects/skill_ready.png")
    return files


def _cached_pack(role):
    return pack_directory() / f".installed-v{PACK_CATALOG}" / pack_id(role)


def _check_manifest(manifest, role):
    if (not isinstance(manifest, dict) or type(manifest.get("format")) is not int
            or manifest["format"] != PACK_FORMAT
            or manifest.get("id") != pack_id(role)):
        raise PackError("资源包版本或干员标识不匹配")
    files = manifest.get("files")
    if not isinstance(files, dict) or (not set(required_role_files(role)) <= files.keys()
                                      or not files.keys() <= set(role_files(role))):
        raise PackError("资源包文件清单不完整或包含未知文件")
    total = 0
    for item in files.values():
        if not isinstance(item, dict):
            raise PackError("资源包文件清单无效")
        size, digest = item.get("size"), item.get("sha256")
        if (type(size) is not int or not 0 < size <= _LIMIT or not isinstance(digest, str)
                or len(digest) != 64 or any(c not in "0123456789abcdef" for c in digest)):
            raise PackError("资源包文件清单无效")
        total += size
    if total > _LIMIT:
        raise PackError("资源包解压后超出大小限制")
    if action := PERFORMANCES.get(role):
        if (manifest.get("slot") != action.slot or manifest.get("source") != action.source
                or manifest.get("clip") != action.clip or files[SHEET]["sha256"] != action.sha256
                or total > 12 * 1024 * 1024):
            raise PackError("角色资源与已核对的演奏动作不匹配")
        if IDLE_SHEET in files and (manifest.get("idleClip") != "Idle"
                                    or files[IDLE_SHEET]["sha256"] != IDLES[role].sha256):
            raise PackError("角色资源与已核对的待机动作不匹配")
    return files


@lru_cache(maxsize=32)
def _matches_action(path, stamp, digest):
    # 曲目切换或调音时不反复读取同一文件。实际解码前还会再校验一次。
    return hashlib.sha256(path.read_bytes()).hexdigest() == digest


def _pack_ready(directory, role, required):
    """快速检查已解压的基础动画文件和清单，避免角色列表逐个散列图集。"""
    try:
        with (directory / _MANIFEST).open("rb") as manifest:
            encoded = manifest.read(_MANIFEST_LIMIT + 1)
        if len(encoded) > _MANIFEST_LIMIT:
            return False
        files = _check_manifest(json.loads(encoded), role)
        if role in PERFORMANCES:
            for name in required:
                if name not in files:
                    return False
                path = directory / name
                stat = path.stat()
                stamp = (stat.st_mtime_ns, stat.st_ctime_ns, stat.st_size)
                if (stat.st_size != files[name]["size"] or not path.is_file()
                        or not _matches_action(path, stamp, files[name]["sha256"])):
                    return False
            return True
        return all(name in files and (directory / name).stat().st_size == files[name]["size"]
                   and (directory / name).is_file() for name in required)
    except (OSError, ValueError, RecursionError, PackError):
        return False


def _valid_selection(role, outfit):
    if isinstance(role, str) and role in PERFORMANCES:
        return outfit == ""
    return valid_outfit(role, outfit, studio=True)


def role_asset_root(role, outfit=""):
    """按服装查找完整模型，允许预装的默认服装与用户安装的时装共存。"""
    if not _valid_selection(role, outfit):
        return None
    required = _model_files(outfit) if outfit else required_role_files(role)
    if role not in PERFORMANCES and all((ASSET_ROOT / name).is_file() for name in required):
        return ASSET_ROOT
    cached = _cached_pack(role)
    if _pack_ready(cached, role, required):
        return cached
    # Use older offline installations without overwriting their cache on upgrade.
    legacy = pack_directory() / ".installed-v1" / pack_id(role)
    if _pack_ready(legacy, role, required):
        return legacy
    manual = pack_directory() / pack_id(role)
    return manual if _pack_ready(manual, role, required) else None


def role_available(role):
    return role_asset_root(role) is not None


def installed_roles():
    """按角色列表顺序返回可以直接使用的角色。"""
    return tuple(role for role in ROSTER if role_available(role))


def asset_path(role, relative, *, outfit=""):
    """在该角色的根目录查找资源，返回可检查的路径。"""
    return (role_asset_root(role, outfit) or ASSET_ROOT) / relative


def copied_archive(role):
    archive = pack_directory() / pack_filename(role)
    return archive if archive.is_file() else None


def prepare_role(role, *, cancelled=None, outfit=""):
    """优先使用现有目录，也可安装用户复制进资源目录的 ZIP。"""
    if not _valid_selection(role, outfit):
        return False
    if role_asset_root(role, outfit) is not None:
        return True
    archive = copied_archive(role)
    if archive is None:
        return False
    install_role_pack(role, archive, cancelled=cancelled)
    return role_asset_root(role, outfit) is not None


def _check_cancelled(cancelled):
    if cancelled is not None and cancelled():
        raise PackError("已取消资源包操作")


def _archive_files(source, role):
    entries = source.infolist()
    by_name = {entry.filename: entry for entry in entries}
    if (len(entries) != len(by_name) or _MANIFEST not in by_name
            or not by_name.keys() <= set(role_files(role)) | {_MANIFEST}):
        raise PackError("资源包包含重复、未知或不安全的文件路径")
    for entry in entries:
        kind = stat.S_IFMT(entry.external_attr >> 16)
        if (entry.orig_filename != entry.filename or entry.is_dir() or entry.flag_bits & 1
                or kind not in (0, stat.S_IFREG)):
            raise PackError("资源包包含链接、目录、加密文件或其他不支持的条目")
    if by_name[_MANIFEST].file_size > _MANIFEST_LIMIT:
        raise PackError("资源包清单过大")
    manifest = source.read(_MANIFEST)
    files = _check_manifest(json.loads(manifest), role)
    if by_name.keys() != files.keys() | {_MANIFEST}:
        raise PackError("资源包内容与清单不一致")
    if any(by_name[name].file_size != item["size"] for name, item in files.items()):
        raise PackError("资源包文件大小与清单不一致")
    return files, manifest


def read_action_archive(path, role, sheet=SHEET):
    """旧版已安装 ZIP 和开发目录中的资源也要通过相同的清单与内容校验。"""
    if role not in PERFORMANCES or sheet not in role_files(role):
        raise PackError("未知演奏动作")
    try:
        if path.stat().st_size > _LIMIT:
            raise PackError("资源包过大")
        with ZipFile(path) as source:
            files, _ = _archive_files(source, role)
            if sheet not in files:
                raise PackError("角色资源包缺少此动作")
            data = source.read(sheet)
            if hashlib.sha256(data).hexdigest() != files[sheet]["sha256"]:
                raise PackError("角色资源校验失败")
            return data
    except (OSError, ValueError, BadZipFile, InvalidCompressedData, NotImplementedError, RecursionError,
            EOFError) as error:
        raise PackError(f"无法读取角色资源包：{error}") from error


@lru_cache(maxsize=32)
def _verified_archive(path, asset, stamp, sheet):
    try:
        read_action_archive(path, asset, sheet)
        return True
    except PackError:
        return False


def action_source(asset, sheet=SHEET):
    """按优先级查找校验通过的动作。旧安装和源码目录只读，不重复安装。"""
    if asset not in PERFORMANCES or sheet not in role_files(asset):
        return None
    directory = role_asset_root(asset)
    # A legacy performance can use the idle from a newer bundled ZIP
    # without replacing or rewriting the user's installed pack.
    if directory and (sheet == SHEET or _pack_ready(directory, asset, (sheet,))):
        return directory / sheet
    name = pack_filename(asset)
    # The same verified catalogue works for copied archives, older imports and
    # test packages that ship a local role-packs/v2 directory.
    paths = [pack_directory() / name, pack_directory() / "ensemble-v1" / name,
             ROOT / PACK_REPOSITORY_PATH / name]
    for path in paths:
        try:
            info = path.stat()
        except OSError:
            continue
        if _verified_archive(path, asset, (info.st_mtime_ns, info.st_ctime_ns, info.st_size), sheet):
            return path
    return None


def _unpack(source, files, destination, cancelled):
    for name, item in files.items():
        _check_cancelled(cancelled)
        target = destination / name
        target.parent.mkdir(parents=True, exist_ok=True)
        digest = hashlib.sha256()
        total = 0
        with source.open(name) as packed, target.open("xb") as unpacked:
            while chunk := packed.read(_CHUNK):
                _check_cancelled(cancelled)
                total += len(chunk)
                if total > item["size"]:
                    raise PackError(f"资源包文件超出清单长度：{name}")
                unpacked.write(chunk)
                digest.update(chunk)
        if total != item["size"] or digest.hexdigest() != item["sha256"]:
            raise PackError(f"资源包文件校验失败：{name}")


def _publish_pack(role, staged, cached, files, cancelled):
    lock_dir = cached.parent / ".locks" / cached.name
    deadline = monotonic() + 10
    while True:
        _check_cancelled(cancelled)
        lock = acquire_instance(lock_dir)
        if lock is not None:
            break
        if monotonic() >= deadline:
            raise PackError("另一个进程正在安装该资源包，请稍后重试")
        sleep(.05)
    with lock:
        # A default-only installation must not suppress a wardrobe upgrade.
        # Conversely, importing a legacy ZIP must not discard installed skins.
        if _pack_ready(cached, role, files):
            return
        previous = staged.parent / "previous"
        if cached.exists():
            cached.rename(previous)
        try:
            staged.rename(cached)
        except OSError:
            if previous.exists():
                previous.rename(cached)
            raise


def install_role_pack(role, archive, *, cancelled=None, only_missing=False):
    """校验并安装 ZIP，只在完整解包后发布目录。"""
    from zipfile import BadZipFile, ZipFile

    archive = Path(archive)
    cached = _cached_pack(role)
    _check_cancelled(cancelled)
    try:
        if archive.stat().st_size > _LIMIT:
            raise PackError("资源包超出下载大小限制")
        cached.parent.mkdir(parents=True, exist_ok=True)
        with ZipFile(archive) as source, tempfile.TemporaryDirectory(dir=cached.parent) as work:
            files, manifest = _archive_files(source, role)
            if only_missing and role_available(role):
                if role in PERFORMANCES or not any(
                        outfit and files.keys() >= set(_model_files(outfit)) and role_asset_root(role, outfit) is None
                        for outfit, _ in outfit_choices(role, studio=True)):
                    return None
            staged = Path(work) / "complete"
            staged.mkdir()
            _unpack(source, files, staged, cancelled)
            (staged / _MANIFEST).write_bytes(manifest)
            _publish_pack(role, staged, cached, files, cancelled)
    except (OSError, ValueError, BadZipFile, InvalidCompressedData, NotImplementedError, RecursionError) as error:
        raise PackError(f"无法安装资源包：{error}") from error
    return cached


def import_role_pack(archive):
    """由清单确定角色，允许一次选入不同服装和动作文件。安装时复验整个包。"""
    try:
        if Path(archive).stat().st_size > _LIMIT:
            raise PackError("资源包过大")
        with ZipFile(archive) as source:
            if source.getinfo(_MANIFEST).file_size > _MANIFEST_LIMIT:
                raise PackError("资源包清单过大")
            manifest = json.loads(source.read(_MANIFEST))
        if not isinstance(manifest, dict):
            raise PackError("资源包清单无效")
        for role in (*ROSTER, *PERFORMANCES):
            if pack_id(role) == manifest.get("id"):
                install_role_pack(role, archive)
                return role_name(role)
        raise PackError("未知角色资源")
    except (OSError, KeyError, ValueError, BadZipFile, InvalidCompressedData, RuntimeError, RecursionError,
            EOFError) as error:
        if isinstance(error, PackError):
            raise
        raise PackError(f"无法导入角色资源包：{error}") from error


def _tls_context():
    import ssl

    context = ssl.create_default_context()
    if sys.platform == "darwin":
        # The Python.org interpreter in a frozen app may not have its optional
        # certificate installer configured. Qt can read macOS system roots.
        from PySide6.QtNetwork import QSslConfiguration

        roots = b"".join(bytes(cert.toPem()) for cert in QSslConfiguration.systemCaCertificates())
        if roots:
            context.load_verify_locations(cadata=roots.decode("ascii"))
    return context


def _download(url, target, context, limit, progress, cancelled):
    from urllib.request import Request

    _check_cancelled(cancelled)
    request = Request(url, headers={"User-Agent": "ArknightsDesktopPet/AssetPacks-v1"})
    with urlopen(request, timeout=15, context=context) as response:
        if not response.geturl().startswith("https://"):
            raise PackError("资源包的下载连接不安全")
        length = response.headers.get("Content-Length", "")
        total = int(length) if length.isdecimal() else 0
        if total > limit:
            raise PackError("资源包超出下载大小限制")
        received = 0
        target.parent.mkdir(parents=True, exist_ok=True)
        with target.open("xb") as output:
            while chunk := response.read(_CHUNK):
                _check_cancelled(cancelled)
                received += len(chunk)
                if received > limit:
                    raise PackError("资源包超出下载大小限制")
                output.write(chunk)
                if progress is not None:
                    progress(received, total)
        if total and received != total:
            raise PackError("资源包下载不完整，请重试")
        return received


def _download_release_assets(role, work, context, progress, cancelled):
    from urllib.error import HTTPError
    from urllib.parse import quote

    assets = work / "assets"
    required = set(required_role_files(role))
    received = 0

    def report(current, _total):
        if progress is not None:
            progress(received + current, 0)

    for name in role_files(role):
        try:
            received += _download(_PINNED_ASSETS + quote(name), assets / name, context,
                                  _LIMIT - received, report if progress is not None else None, cancelled)
        except HTTPError as error:
            if error.code != 404 or name in required:
                raise
            error.close()
    _check_cancelled(cancelled)
    return build_role_pack(role, work, assets=assets)


def download_role_pack(role, progress=None, cancelled=None):
    """优先从 GitHub 下载 ZIP，缺包时从官方固定提交取回文件后安装。"""
    from http.client import HTTPException
    from urllib.error import HTTPError, URLError

    directory = pack_directory()
    url = download_url(role)
    _check_cancelled(cancelled)
    try:
        directory.mkdir(parents=True, exist_ok=True)
        context = _tls_context()
        with tempfile.TemporaryDirectory(dir=directory) as working:
            work = Path(working)
            archive = work / pack_filename(role)
            try:
                _download(url, archive, context, _LIMIT, progress, cancelled)
            except HTTPError as error:
                if error.code != 404 or role in PERFORMANCES or url != _official_pack_url(role):
                    raise
                error.close()
                archive = _download_release_assets(role, work, context, progress, cancelled)
            return install_role_pack(role, archive, cancelled=cancelled)
    except HTTPError as error:
        error.close()
        detail = "GitHub 上尚未发布该资源包" if error.code == 404 else f"GitHub 返回了 HTTP {error.code}"
        raise PackError(detail) from error
    except (URLError, HTTPException, OSError, ValueError) as error:
        raise PackError(f"无法下载资源包：{error}") from error


def build_role_pack(role, output, *, assets=ASSET_ROOT):
    """以确定的文件顺序和 ZIP 元数据打包一个角色。"""
    from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

    assets, output = Path(assets), Path(output)
    missing = [name for name in required_role_files(role) if not (assets / name).is_file()]
    if missing:
        raise PackError(f"{role}缺少基础资源：{', '.join(missing)}")
    output.mkdir(parents=True, exist_ok=True)
    destination = output / pack_filename(role)
    manifest = {"format": PACK_FORMAT, "id": pack_id(role), "files": {}}
    if action := PERFORMANCES.get(role):
        manifest.update(slot=action.slot, source=action.source, clip=action.clip)
    entries = sorted(name for name in role_files(role) if (assets / name).is_file())
    if IDLE_SHEET in entries:
        manifest["idleClip"] = "Idle"

    def add(pack, name, contents):
        info = ZipInfo(name)
        info.create_system = 3
        info.external_attr = (stat.S_IFREG | 0o644) << 16
        pack.writestr(info, contents, compress_type=ZIP_DEFLATED, compresslevel=6)

    with tempfile.TemporaryDirectory(dir=output) as work:
        staged = Path(work) / destination.name
        with ZipFile(staged, "w") as pack:
            for name in entries:
                contents = (assets / name).read_bytes()
                manifest["files"][name] = {"size": len(contents), "sha256": hashlib.sha256(contents).hexdigest()}
                add(pack, name, contents)
            _check_manifest(manifest, role)
            add(pack, _MANIFEST, json.dumps(manifest, sort_keys=True, separators=(",", ":")).encode("utf-8"))
        staged.replace(destination)
    return destination
