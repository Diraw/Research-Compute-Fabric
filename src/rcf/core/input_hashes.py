"""Standalone strict input scanner shared by local and remote Python 3.6+."""

import fnmatch
import hashlib
import json
import os
import stat
import sys


def _identity(info, *, cross_api=False):
    # On Windows 3.12+, lstat can report creation time as ctime while
    # fstat reports change time. Compare birth times between APIs, and
    # retain each API's own ctime across the read.
    stamp = info.st_ctime_ns
    if cross_api and os.name == "nt":
        stamp = getattr(info, "st_birthtime_ns", stamp)
    return (info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, stamp)


def _check(info):
    if stat.S_ISLNK(info.st_mode) or getattr(info, "st_file_attributes", 0) & 0x400:
        raise ValueError("links and reparse points cannot be strict inputs")


def _digest(path, before):
    digest = hashlib.sha256()
    with open(path, "rb") as stream:
        opened = os.fstat(stream.fileno())
        if _identity(before, cross_api=True) != _identity(opened, cross_api=True):
            raise ValueError("input replaced before hashing")
        while True:
            chunk = stream.read(1024 * 1024)
            if not chunk:
                break
            digest.update(chunk)
        if (_identity(opened) != _identity(os.fstat(stream.fileno()))
                or _identity(before) != _identity(os.lstat(path))):
            raise ValueError("input changed while hashing")
    return digest.hexdigest()


def _matches(directory, parts, relative, found):
    before = os.lstat(directory)
    _check(before)
    recursive = parts[0] == "**"
    if recursive and len(parts) > 1:
        _matches(directory, parts[1:], relative, found)
    with os.scandir(directory) as items:
        for item in items:
            if not recursive and not fnmatch.fnmatchcase(item.name, parts[0]):
                continue
            info = os.lstat(item.path)  # Windows DirEntry.stat may omit inode/device
            _check(info)
            path = relative + item.name
            if stat.S_ISDIR(info.st_mode):
                if recursive or len(parts) > 1:
                    _matches(item.path, parts if recursive else parts[1:], path + "/", found)
            elif len(parts) == 1:
                if not stat.S_ISREG(info.st_mode):
                    raise ValueError("strict inputs must be regular files")
                found[path] = (path, info.st_size, _digest(item.path, info))
    if _identity(before) != _identity(os.lstat(directory)):
        raise ValueError("input directory changed during scan")


def scan(root, patterns):
    entries = {}
    for pattern in patterns:
        parts = pattern.split("/")
        if any(part in ("", ".", "..") for part in parts) or "\\" in pattern or ":" in pattern:
            raise ValueError("strict input patterns must be relative POSIX globs")
        found = {}
        _matches(root, parts, "", found)
        entries[pattern] = sorted(found.values())
    return entries


if __name__ == "__main__":
    print(json.dumps(scan(".", json.loads(sys.argv[1]))))
