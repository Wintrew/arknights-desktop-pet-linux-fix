"""Hold the desktop pet's per-user OS lock for the lifetime of the GUI."""
import errno
import os


def acquire_instance(directory):
    directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    # Keep the inode even on normal shutdown. Unlinking it can allow a new
    # process to lock a different file while the old inode is still locked.
    stream = (directory / "desktop-instance.lock").open("a+b")
    try:
        if os.name == "nt":
            import msvcrt
            stream.seek(0)
            msvcrt.locking(stream.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl
            fcntl.flock(stream, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError as error:
        stream.close()
        if error.errno in (errno.EACCES, errno.EAGAIN):
            return None
        raise
    return stream
