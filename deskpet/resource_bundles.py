"""Install offline operator and furniture ZIPs without extracting arbitrary archive paths."""
from dataclasses import asdict, dataclass, field, replace
import errno
import hashlib
from io import BytesIO
import json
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


def inbox_archives(directory=None):
    """Inspect entries individually. A broken link or a concurrent move must not hide other ZIPs."""
    for path in _sources(_directory(directory)):
        try:
            yield Archive.inspect(path)
        except (OSError, ValueError):
            continue


def is_bundle(path):
    return bool(_OPERATORS.fullmatch(path.name) or _ROOMS.fullmatch(path.name))


def _operator_packs():
    # Performance ZIPs sit beside the regular wardrobe in the offline bundle.
    return {roles.pack_filename(r): r for r in (*roles.ROSTER, *roles.PERFORMANCES)}


def has_bundles(directory=None):
    """Fast check for a background import. Do not open any ZIPs on the GUI thread."""
    try:
        operators = _operator_packs()
        sizes = {row["size"] for row in store.catalog().values()}
        return any(is_bundle(a.path) or a.path.name in operators
                   or a.path.stem in store.catalog() or a.size in sizes
                   for a in inbox_archives(directory))
    except _ERRORS:
        return False


def _members(archive, allowed):
    """Accept plain ZIPs and ZIPs inside one optional folder. Never extract by entry path."""
    if archive.size > (len(allowed)+1)*roles._LIMIT:
        raise ValueError("总包超出资源清单的大小限制")
    with ZipFile(archive.path) as source:
        return _member_table(source, allowed)


def _member_table(source, allowed):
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
    if role in roles.PERFORMANCES:
        return roles.role_available(role)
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
                try:
                    os.link(path, target)
                except OSError as error:
                    # The independent installed copy is already published. On
                    # exFAT and some FUSE mounts we can omit this redundant ZIP.
                    if (error.errno in (errno.EOPNOTSUPP, errno.ENOSYS, errno.EPERM, errno.EXDEV)
                            and not os.path.lexists(target)):
                        return None, True
                    raise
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
        operators = _operator_packs()
        rooms = {key+".zip": key for key in store.catalog()}
        sizes = {row["size"] for row in store.catalog().values()}
        archives = (Archive.inspect(root),) if single else inbox_archives(root)
        for archive in archives:
            check()
            path = archive.path
            try:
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
                            if installed and item is not None and not (theme and item.path == store.pack_path(theme)):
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


def _remove_original(item, check):
    _check_download(item.path)
    if not item.sha256:
        raise ValueError("没有核验原文件")
    if item.signed(check) != item:
        raise ValueError("压缩包已更改，已保留")
    check()
    item.path.unlink()


def delete_installed_archives(removable):
    """Call only on explicit confirmation. Never follow links or remove a replacement download."""
    failures = []
    for item in removable:
        try:
            _remove_original(item, lambda: None)
        except _ERRORS as error:
            failures.append(f"{item.path.name}：{error}")
    return failures


_HISTORY = ".external-archives-v1.json"


def _external_archives():
    """Only revisit specific, signed import sources. Never enumerate a download folder."""
    path = _directory(None)/_HISTORY
    if not path.exists():
        return {}
    if Archive.inspect(path).size > 4*1024**2:
        raise ValueError("导入记录过大")
    data = json.loads(path.read_bytes())
    if not isinstance(data, dict) or data.get("version") != 1 or not isinstance(data.get("files"), list):
        raise ValueError("导入记录格式无效")
    records = {}
    for row in data["files"]:
        try:
            item = Archive(**{**row, "path": Path(row["path"])})
            if (not item.path.is_absolute() or not re.fullmatch("[0-9a-f]{64}", item.sha256)
                    or any(type(n) is not int for n in (item.size, item.mtime_ns, item.ctime_ns,
                                                       item.inode, item.device))):
                raise ValueError("导入记录格式无效")
            records[item.path] = item
        except (KeyError, TypeError) as error:
            raise ValueError("导入记录格式无效") from error
    return records


def remember_external_archives(files):
    """Record only successful imports supplied by the installer, never a directory scan."""
    try:
        inbox = _directory(None)
        new = {}
        for item in files:
            if item.path.parent == inbox or not item.sha256:
                continue
            try:
                _check_download(item.path)
                item.check()
                new[item.path] = item
            except _ERRORS:
                continue
        if not new:
            return
        records = _external_archives()
        records.update(new)
        rows = [dict(asdict(item), path=str(item.path)) for item in list(records.values())[-1024:]]
        inbox.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=inbox) as work:
            temp = Path(work)/_HISTORY
            temp.write_text(json.dumps(dict(version=1, files=rows), ensure_ascii=False), encoding="utf-8")
            temp.replace(inbox/_HISTORY)
    except _ERRORS:
        # History is optional. A damaged history file must not be overwritten
        # or turn an already completed installation into a failed one.
        return


def _manual_path(path):
    _check_download(path)
    if (_redirected(path.parent.lstat()) or path.lstat().st_nlink != 1
            or path.resolve().is_relative_to(roles.ASSET_ROOT.resolve())):
        raise ValueError("保留链接和程序资源")


def _plain_zip(source, size):
    """Do not offer to delete archives carrying unrelated metadata, prefixes or trailing data."""
    offset, directory_size = 0, 0
    for entry in sorted(source.infolist(), key=lambda e: e.header_offset):
        if (entry.header_offset != offset or entry.comment or entry.extra or entry.flag_bits & 9
                or entry.orig_filename != entry.filename or entry.external_attr & stat.FILE_ATTRIBUTE_REPARSE_POINT
                or entry.compress_type not in (ZIP_STORED, ZIP_DEFLATED)):
            raise ValueError("压缩包含有额外或不支持的数据")
        length = len(entry.filename.encode("utf-8" if entry.flag_bits & 0x800 else "cp437"))
        offset += 30+length+entry.compress_size
        directory_size += 46+length
    if source.comment or source.start_dir != offset or offset+directory_size+22 != size:
        raise ValueError("压缩包含有额外数据")


def _unique_keys(pairs):
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ValueError("清单含重复字段")
    return result


class _Installed:
    """One pass over archives and independent runtime copies. No install or download calls."""

    def __init__(self, cancelled):
        self.cancelled = cancelled
        self.operators = _operator_packs()
        self.rooms = {tid+".zip": tid for tid in store.catalog()}
        self.digests = {}

    def check(self):
        if self.cancelled and self.cancelled():
            raise _Cancelled

    def matches(self, path, spec):
        self.check()
        try:
            item = Archive.inspect(path)
            if _redirected(path.parent.lstat()):
                return False
            if item.size != spec["size"]:
                # Git ships LF atlases, while some original packs were built on
                # Windows with CRLF. Reconstruct only the built-in text variant.
                # The archive and every extracted file still need exact digests.
                if (path.parent != roles.ASSET_ROOT or path.suffix != ".atlas"
                        or item.size > min(roles._LIMIT, 2 * spec["size"])):
                    return False
                with path.open("rb") as stream:
                    data = stream.read(item.size + 1)
                item.check()
                if len(data) != item.size:
                    return False
                if item.size < spec["size"] and b"\r" not in data:
                    data = data.replace(b"\n", b"\r\n")
                elif item.size > spec["size"] and data.count(b"\n") == data.count(b"\r\n"):
                    data = data.replace(b"\r\n", b"\n")
                return len(data) == spec["size"] and hashlib.sha256(data).hexdigest() == spec["sha256"]
            if item not in self.digests:
                self.digests[item] = item.signed(self.check).sha256
            return self.digests[item] == spec["sha256"]
        except (OSError, ValueError):
            return False

    def room(self, tid):
        if not self.matches(store.pack_path(tid), store.catalog()[tid]):
            raise ValueError("宿舍尚未完整安装或安装内容已变更")

    def operator(self, source, expected=None):
        if source.getinfo("manifest.json").file_size > roles._MANIFEST_LIMIT:
            raise ValueError("干员清单过大")
        manifest = json.loads(source.read("manifest.json"), object_pairs_hook=_unique_keys)
        if not isinstance(manifest, dict) or not isinstance(manifest.get("id"), str):
            raise ValueError("干员清单无效")
        role = self.operators.get(f'{manifest["id"]}.zip')
        if role is None or (expected and role != expected):
            raise ValueError("未收录或不匹配的干员")
        files, _ = roles._archive_files(source, role)
        fields = {"id", "format", "files"}
        if role in roles.PERFORMANCES:
            # _archive_files verifies these values against the action catalog.
            fields.update(("clip", "slot", "source"))
            if roles.IDLE_SHEET in files:
                fields.add("idleClip")
        if set(manifest) != fields:
            raise ValueError("干员清单包含未知字段")
        for name, spec in files.items():
            self.check()
            if set(spec) != {"size", "sha256"}:
                raise ValueError("干员文件信息包含未知字段")
            with source.open(name) as entry:
                if _copy(entry, spec["size"], self.check) != spec["sha256"]:
                    raise ValueError("干员源文件损坏")
        # Do not rely on role_available alone. A basic model may work while
        # the only copy of an outfit or a preview is still in the downloaded ZIP.
        folder = roles.pack_directory()
        key = roles.pack_id(role)
        for root in (roles.ASSET_ROOT, roles._cached_pack(role), folder/".installed-v1"/key, folder/key):
            if not root.is_dir() or _redirected(root.lstat()) or _redirected(root.parent.lstat()):
                continue
            if root != roles.ASSET_ROOT:
                if not roles._pack_ready(root, role, files):
                    continue
                manifest_file = root/roles._MANIFEST
                if _redirected(manifest_file.lstat()):
                    continue
                cached = roles._check_manifest(json.loads(manifest_file.read_bytes()), role)
                if any(cached.get(name) != spec for name, spec in files.items()):
                    continue
            if all(self.matches(root/name, spec) for name, spec in files.items()):
                return
        raise ValueError(f"{role} 的已安装素材不完整或内容不一致")

    def bundle(self, source):
        files = [entry for entry in source.infolist() if not entry.is_dir()]
        folders = {e.filename.rpartition("/")[0]+"/" for e in files}
        if not files or any(e.is_dir() and e.filename not in folders for e in source.infolist()):
            raise ValueError("未识别的压缩包内容")
        first = files[0].filename.rpartition("/")[2]
        allowed = self.operators if first in self.operators else self.rooms
        for name, entry in _member_table(source, allowed).items():
            self.check()
            if not 0 < entry.file_size <= roles._LIMIT:
                raise ValueError("小包大小超出限制")
            with source.open(entry) as member:
                if name in self.rooms:
                    tid = self.rooms[name]
                    spec = store.catalog()[tid]
                    if _copy(member, spec["size"], self.check) != spec["sha256"]:
                        raise ValueError("宿舍小包校验失败")
                    self.room(tid)
                else:
                    with BytesIO() as buf:
                        _copy(member, entry.file_size, self.check, buf)
                        with ZipFile(buf) as inner:
                            _plain_zip(inner, entry.file_size)
                            if roles._MANIFEST not in inner.namelist():
                                raise ValueError("干员小包缺少清单")
                            self.operator(inner, self.operators[name])

    def verify(self, path, previous=None):
        self.check()
        _manual_path(path)
        item = Archive.inspect(path)
        if previous and replace(previous, sha256="") != item:
            raise ValueError("来源文件已被替换")
        if not 0 < item.size <= (len(self.operators)+1)*roles._LIMIT:
            raise ValueError("文件大小不符合已知资源包")
        rooms = [tid for tid, row in store.catalog().items() if row["size"] == item.size]
        signed = item.signed(self.check) if rooms else None
        tid = next((tid for tid in rooms if store.catalog()[tid]["sha256"] == signed.sha256), None)
        if tid:
            self.room(tid)
        else:
            with ZipFile(path) as source:
                _plain_zip(source, item.size)
                if roles._MANIFEST in source.namelist():
                    if item.size > roles._LIMIT:
                        raise ValueError("干员包过大")
                    self.operator(source)
                else:
                    self.bundle(source)
        signed = signed or item.signed(self.check)
        if previous and previous != signed:
            raise ValueError("来源文件内容已变化")
        signed.check()
        return signed


def find_installed_archives(directory=None, *, progress=None, cancelled=None):
    """Return verified redundant downloads. Only the default scan includes remembered imports."""
    result = BundleResult()
    try:
        installed = _Installed(cancelled)
        installed.check()
        root = _directory(directory)
        paths = dict.fromkeys(_sources(root))
        try:
            for path, previous in _external_archives().items():
                if path in paths or (directory is None and os.path.lexists(path)):
                    paths[path] = previous
        except _ERRORS as error:
            result.failures.append(f"无法读取导入记录：{error}")
        if progress:
            progress(0, len(paths))
        for n, (path, previous) in enumerate(paths.items(), 1):
            try:
                result.removable.append(installed.verify(path, previous))
            except _ERRORS as error:
                result.skipped += 1
                if (previous or root == path or is_bundle(path) or path.name in installed.operators
                        or path.name in installed.rooms):
                    result.failures.append(f"{path.name}：{error}")
            if progress:
                progress(n, len(paths))
        installed.check()
    except _Cancelled:
        result.cancelled = True
        result.removable.clear()
    except _ERRORS as error:
        result.failures.append(str(error))
    return result


def delete_verified_archives(files, *, cancelled=None):
    """After confirmation re-check both the ZIP identity and every installed counterpart."""
    failures = []
    try:
        installed = _Installed(cancelled)
        for item in dict.fromkeys(files):
            try:
                installed.verify(item.path, item)
                installed.check()
                _remove_original(item, installed.check)
            except _ERRORS as error:
                failures.append(f"{item.path.name}：{error}")
    except _Cancelled:
        failures.append("已取消清理，剩余压缩包已保留")
    except _ERRORS as error:
        failures.append(str(error))
    return failures
