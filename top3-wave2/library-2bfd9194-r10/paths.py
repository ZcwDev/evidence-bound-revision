"""POSIX directory-descriptor operations; never open a symlink component."""
from contextlib import ExitStack, contextmanager, nullcontext
import hashlib
import os
from pathlib import Path
import secrets
import stat


def absolute(path):
    path = Path(path).absolute()
    if ".." in path.parts:
        last = max(i for i, name in enumerate(path.parts) if name == "..")
        with directory(Path(*path.parts[:last + 1])):
            pass
        return Path(os.path.normpath(path))
    return path


@contextmanager
def directory(path, create=False):
    path = Path(path).absolute()
    flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
    fd = os.open(path.anchor, flags)
    try:
        for name in path.parts[1:]:
            if create:
                try:
                    os.mkdir(name, dir_fd=fd)
                except FileExistsError:
                    pass
            child = os.open(name, flags, dir_fd=fd)
            os.close(fd)
            fd = child
        yield fd
    finally:
        os.close(fd)


@contextmanager
def reader(path):
    path = absolute(path)
    with directory(path.parent) as parent:
        fd = os.open(path.name, os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW, dir_fd=parent)
        with os.fdopen(fd, "rb") as stream:
            if not stat.S_ISREG(os.fstat(fd).st_mode):
                raise ValueError("expected a regular file")
            yield stream


def digest(path):
    with reader(path) as stream:
        value = hashlib.sha256()
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            value.update(chunk)
        return value.hexdigest()


@contextmanager
def preserve_affected_directory_mtime(path, root):
    """Preserve the touched pre-existing directory in an exclusively controlled root."""
    root = absolute(root)
    parent = path.parent
    if not parent.is_relative_to(root):
        raise ValueError("destination is outside the controlled recovery root")
    if os.utime not in os.supports_fd:
        raise ValueError("this runtime cannot preserve mtime by directory descriptor")
    # A single publication can change only the deepest parent that already exists.
    with ExitStack() as stack:
        while True:
            try:
                fd = stack.enter_context(directory(parent))
                break
            except FileNotFoundError:
                if parent == root:
                    raise
                parent = parent.parent
        before = os.fstat(fd)
        try:
            yield
        finally:
            after = os.fstat(fd)
            if after.st_mtime_ns != before.st_mtime_ns:
                os.utime(fd, ns=(after.st_atime_ns, before.st_mtime_ns))


def publish(path, stream, expected=None, *, preserve_dir_mtime_from=None):
    """Validate a temporary file before exclusively claiming its final name."""
    preserve = nullcontext()
    if preserve_dir_mtime_from is not None:
        path = absolute(path)
        preserve = preserve_affected_directory_mtime(path, preserve_dir_mtime_from)
    with preserve, directory(path.parent, create=True) as parent:
        temp = ".stage-" + secrets.token_hex(16)
        fd = os.open(temp, os.O_RDWR | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600, dir_fd=parent)
        try:
            with os.fdopen(fd, "w+b") as output:
                for chunk in iter(lambda: stream.read(1024 * 1024), b""):
                    output.write(chunk)
                output.flush()
                output.seek(0)
                checksum = hashlib.sha256()
                for chunk in iter(lambda: output.read(1024 * 1024), b""):
                    checksum.update(chunk)
                result = checksum.hexdigest()
                if expected is not None and result != expected:
                    raise ValueError("checksum mismatch")
                os.link(temp, path.name, src_dir_fd=parent, dst_dir_fd=parent, follow_symlinks=False)
                return result
        finally:
            os.unlink(temp, dir_fd=parent)
