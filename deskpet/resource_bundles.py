"""Install offline operator and furniture ZIPs without extracting arbitrary archive paths."""
from dataclasses import dataclass, field, replace
import hashlib
import os
from pathlib import Path
import re
import shutil
import stat
import tempfile
from zipfile import BadZipFile, ZIP_DEFLATED, ZIP_STORED, ZipFile
from zlib import error as CompressionError

from deskpet.animation import role_assets as roles
from deskpet.rooms import store


_OPERATORS = re.compile(r"Arknights-(?:Operators.*|Desktop-Pet-.*-Role-Packs)\.zip", re.I)
_ROOMS = re.compile(r"Arknights-Rooms.*\.zip", re.I)
_ERRORS = (OSError, ValueError, BadZipFile, EOFError, CompressionError, RuntimeError)
_CHUNK = 256 * 1024


@dataclass(frozen=True)
class Archive:
    path: Path
    size: int
    mtime_ns: int
    ctime_ns: int
    inode: int
    device: int
    sha256: str = ""

    @classmethod
    def capture(cls, path):
        """Record the exact input before a separate manual import."""
        path = Path(path).absolute()
        _check_download(path)
        return cls.inspect(path).signed(lambda: None)

    @classmethod
    def inspect(cls, path):
        s = path.lstat()
        if not stat.S_ISREG(s.st_mode) or _redirected(s):
            raise ValueError("拒绝读取链接或非普通文件")
        return cls(path, s.st_size, s.st_mtime_ns, s.st_ctime_ns, s.st_ino, s.st_dev)

    def check(self):
        if Archive.inspect(self.path) != replace(self, sha256=""):
            raise ValueError("文件已变更，请重新检查")

    def signed(self, check):
        self.check()
        with self.path.open("rb") as source:
            digest = _copy(source, self.size, check)
        self.check()
        return replace(self, sha256=digest)


@dataclass
class BundleResult:
    operators: int = 0
    rooms: int = 0
    skipped: int = 0
    extracted: int = 0
    failures: list[str] = field(default_factory=list)
    removable: list[Archive] = field(default_factory=list)
    cancelled: bool = False

    @property
    def installed(self):
        return self.operators + self.rooms


class _Cancelled(Exception):
    pass


def _redirected(s):
    return stat.S_ISLNK(s.st_mode) or getattr(s, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT


def _directory(path):
    return Path(path if path is not None else roles.pack_directory()).absolute()


def _check_download(path):
    real = path.resolve()
    if (path.suffix.lower() != ".zip"
            or any(part.lower().startswith(".installed-") for part in real.parts)
            or real.is_relative_to((store.data_directory()/"v1").resolve())):
        raise ValueError("保留已安装资源和非下载文件")


def _sources(root):
    if root.is_file():
        yield root
    elif root.is_dir():
        yield from sorted((p for p in root.iterdir() if p.suffix.lower() == ".zip"),
                          key=lambda p: p.name.casefold())


def is_bundle(path):
    return bool(_OPERATORS.fullmatch(path.name) or _ROOMS.fullmatch(path.name))


def has_bundles(directory=None):
    """Fast check for a background import. Do not open any ZIPs on the GUI thread."""
    try:
        operators = {roles.pack_filename(r) for r in roles.ROSTER}
        sizes = {row["size"] for row in store.catalog().values()}
        return any(is_bundle(p)
                   or p.name in operators or p.stem in store.catalog() or p.stat().st_size in sizes
                   for p in _sources(_directory(directory)))
    except _ERRORS:
        return False


def _members(archive, allowed):
    """Accept plain ZIPs and ZIPs inside one optional folder. Never extract by entry path."""
    if archive.size > (len(allowed)+1)*roles._LIMIT:
        raise ValueError("总包超出资源清单的大小限制")
    with ZipFile(archive.path) as source:
        entries = source.infolist()
        if len(entries) > 2*len(allowed)+1:
            raise ValueError("压缩包条目过多")
        members = {}
        for entry in entries:
            name = entry.filename
            parts = name.removesuffix("/").split("/")
            kind = stat.S_IFMT(entry.external_attr >> 16)
            if (entry.orig_filename != name or "\\" in name or ":" in name or len(parts) > 2
                    or any(p in ("", ".", "..") for p in parts)
                    or entry.flag_bits & 1 or entry.compress_type not in (ZIP_STORED, ZIP_DEFLATED)
                    or entry.external_attr & stat.FILE_ATTRIBUTE_REPARSE_POINT
                    or kind not in (0, stat.S_IFDIR if entry.is_dir() else stat.S_IFREG)):
                raise ValueError("总包包含不安全的路径、链接或不支持的条目")
            if entry.is_dir():
                if len(parts) != 1 or entry.file_size:
                    raise ValueError("仅允许一层资源目录")
                continue
            filename = parts[-1]
            if filename not in allowed or filename in members:
                raise ValueError(f"总包包含未知或重复的小包 {filename}")
            members[filename] = entry
        if not members:
            raise ValueError("总包中未找到可安装的资源包")
        return members


def _copy(source, size, check, output=None):
    digest = hashlib.sha256()
    count = 0
    while chunk := source.read(_CHUNK):
        check()
        count += len(chunk)
        if count > size:
            raise ValueError("文件超出清单长度")
        digest.update(chunk)
        if output is not None:
            output.write(chunk)
    if count != size:
        raise ValueError("文件长度与清单不符")
    return digest.hexdigest()


def _space(path, needed):
    while not path.exists() and path != path.parent:
        path = path.parent
    if shutil.disk_usage(path).free < needed:
        raise ValueError(f"磁盘空间不足，本次写入需要 {needed/1024**2:.1f} MB")


def _ready(role, theme):
    if theme is not None:
        return store.installed(theme)
    return all(roles.role_asset_root(role, key) is not None
               for key, _ in roles.outfit_choices(role, studio=True))


def _verify_role(path, role, check):
    with ZipFile(path) as source:
        files, _ = roles._archive_files(source, role)
        for name, item in files.items():
            with source.open(name) as member:
                if _copy(member, item["size"], check) != item["sha256"]:
                    raise ValueError(f"干员包文件校验失败 {name}")


def _install(path, role, theme, check, *, staged):
    if theme is not None:
        if store.identify(path) != theme:
            raise ValueError("家具包标识与清单不一致")
        if store.installed(theme):
            return False
        target = store.pack_path(theme)
        if os.path.lexists(target):
            raise ValueError("安装位置已存在未通过校验的文件，请移走后重试")
        _space(target.parent, store.catalog()[theme]["size"])
        store.install(theme, source=path, cancelled=check)
        return True
    if path.stat().st_size > roles._LIMIT:
        raise ValueError("干员包超出大小限制")
    cache = roles._cached_pack(role)
    if any(os.path.lexists(d) and _redirected(d.lstat()) for d in (cache.parent, cache)):
        raise ValueError("干员缓存目录不能是链接")
    if cache.exists():
        known = set(roles.role_files(role)) | {"manifest.json"}
        if not cache.is_dir() or any(
                _redirected(p.lstat()) or (not p.is_dir() and p.relative_to(cache).as_posix() not in known)
                for p in cache.rglob("*")):
            raise ValueError("缓存位置包含未知文件，已保留")
    if not roles.role_available(role):
        with ZipFile(path) as source:
            files, manifest = roles._archive_files(source, role)
        _space(cache.parent, sum(f["size"] for f in files.values())+len(manifest))
    if roles.install_role_pack(role, path, cancelled=check, only_missing=True):
        return True
    if staged:
        # only_missing skips decompression for an available operator. Verify
        # the payload before exposing even those nested ZIPs in the inbox.
        _verify_role(path, role, check)
    return False


def _nested(outer, entry, target, role, theme, result, check):
    expected = store.catalog()[theme]["size"] if theme else None
    if (expected is not None and entry.file_size != expected) or not 0 < entry.file_size <= roles._LIMIT:
        raise ValueError("小包大小与资源清单不符")
    target.parent.mkdir(parents=True, exist_ok=True)
    if os.path.lexists(target):
        # A manually copied file always wins. Do not clobber it on a retry.
        existing = Archive.inspect(target)
        if existing.size != entry.file_size:
            raise ValueError("已存在同名文件且大小不同，请移走后重试")
        existing = existing.signed(check)
        with outer.open(entry) as member:
            if existing.sha256 != _copy(member, entry.file_size, check):
                raise ValueError("同名小包内容不同，已保留现有文件")
        return existing, _install(target, role, theme, check, staged=True)
    _space(target.parent, entry.file_size)
    with tempfile.TemporaryDirectory(dir=target.parent) as work:
        path = Path(work)/target.name
        with outer.open(entry) as source, path.open("xb") as output:
            digest = _copy(source, entry.file_size, check, output)
        check()
        installed = _install(path, role, theme, check, staged=True)
        if not installed:
            return None, False
        if not theme or target != store.pack_path(theme):
            # Both operations fail atomically if another process created the file.
            if os.name == "nt":
                path.rename(target)
            else:
                os.link(path, target)
                path.unlink()
        result.extracted += 1
        return replace(Archive.inspect(target), sha256=digest), installed


def install_bundles(directory=None, *, progress=None, cancelled=None):
    """Scan an inbox or import one file. Report completed/total small ZIPs. Never remove originals."""
    result = BundleResult()

    def check():
        if cancelled is not None and cancelled():
            raise _Cancelled
        return False

    pending = []
    done = 0
    try:
        check()
        root = _directory(directory)
        single = root.is_file()
        destination = _directory(None) if single else root
        operators = {roles.pack_filename(r): r for r in roles.ROSTER}
        rooms = {key+".zip": key for key in store.catalog()}
        sizes = {row["size"] for row in store.catalog().values()}
        for path in _sources(root):
            check()
            try:
                archive = Archive.inspect(path)
                if is_bundle(path):
                    allowed = operators if _OPERATORS.fullmatch(path.name) else rooms
                    members = _members(archive, allowed)
                    pending.append((archive, members))
                elif path.name in operators or path.name in rooms:
                    pending.append((archive, {path.name: None}))
                elif single or archive.size in sizes:
                    try:
                        theme = store.identify(path)
                    except store.RoomError:
                        if single:
                            raise
                        continue
                    pending.append((archive, {theme+".zip": None}))
            except _ERRORS as error:
                result.failures.append(f"{operators.get(path.name, path.name)}：{error}")
        total = sum(len(members) for _, members in pending)
        if total and progress is not None:
            progress(0, total)
        for archive, members in pending:
            check()
            nested = next(iter(members.values())) is not None
            before, errors = result.installed, len(result.failures)
            skipped = []
            try:
                archive.check()
                with ZipFile(archive.path) as source:
                    for filename, entry in members.items():
                        check()
                        role, theme = operators.get(filename), rooms.get(filename)
                        try:
                            if _ready(role, theme):
                                # A kept bundle is a source, not an instruction
                                # to recreate deleted ZIPs on every launch.
                                if entry is not None:
                                    skipped.append((entry, role, theme))
                                item, installed = None, False
                            elif entry is not None:
                                item, installed = _nested(source, entry, destination/filename,
                                                          role, theme, result, check)
                            else:
                                item = archive
                                installed = _install(item.path, role, theme, check, staged=False)
                            if installed:
                                if role is not None:
                                    result.operators += 1
                                else:
                                    result.rooms += 1
                            else:
                                result.skipped += 1
                            if installed and not (theme and item.path == store.pack_path(theme)):
                                _check_download(item.path)
                                result.removable.append(item if item.sha256 else item.signed(check))
                        except _ERRORS as error:
                            result.failures.append(f"{archive.path.name} / {role or filename}：{error}")
                        done += 1
                        if progress is not None:
                            progress(done, total)
                    if nested and result.installed > before and len(result.failures) == errors:
                        # Before offering to remove an outer archive, verify even
                        # members skipped because their assets already existed.
                        for entry, role, theme in skipped:
                            if not 0 < entry.file_size <= roles._LIMIT:
                                raise ValueError("小包大小超出限制")
                            with source.open(entry) as member:
                                if theme:
                                    row = store.catalog()[theme]
                                    if _copy(member, row["size"], check) != row["sha256"]:
                                        raise ValueError("已安装主题在总包内的副本未通过校验")
                                else:
                                    with tempfile.SpooledTemporaryFile(max_size=roles._LIMIT) as buf:
                                        _copy(member, entry.file_size, check, buf)
                                        _verify_role(buf, role, check)
                        _check_download(archive.path)
                        result.removable.append(archive.signed(check))
            except _ERRORS as error:
                result.failures.append(f"{operators.get(archive.path.name, archive.path.name)}：{error}")
        check()
    except _Cancelled:
        result.cancelled = True
        result.removable.clear()
    except _ERRORS as error:
        result.failures.append(str(error))
    return result


def delete_installed_archives(removable):
    """Call only on explicit confirmation. Never follow links or remove a replacement download."""
    failures = []
    for item in removable:
        try:
            path = item.path
            _check_download(path)
            if not item.sha256:
                raise ValueError("没有核验原文件")
            if item.signed(lambda: None) != item:
                raise ValueError("压缩包已更改，已保留")
            path.unlink()
        except _ERRORS as error:
            failures.append(f"{item.path.name}：{error}")
    return failures
