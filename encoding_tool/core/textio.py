# -*- coding: utf-8 -*-
"""文本文件 I/O：分块读取、换行/BOM 处理、备份 + 原子写、长路径支持。"""

from __future__ import annotations

import codecs
import os
import shutil
import tempfile
import time
from dataclasses import dataclass
from pathlib import Path

from ..config import DEFAULT_READ_LIMIT
from .encodings import detect_bom, normalize
from .log import get_logger
from .probe import binary_check

_log = get_logger("textio")


def to_long_path(path: str | os.PathLike) -> str:
    """Windows 长路径封装：需要时为绝对路径添加 \\\\?\\ 前缀。"""
    text = os.fspath(path)
    if os.name != "nt":
        return text
    absolute = os.path.abspath(text)
    if absolute.startswith("\\\\?\\"):
        return absolute
    if len(absolute) < 240:
        return text
    if absolute.startswith("\\\\"):
        return "\\\\?\\UNC\\" + absolute[2:]
    return "\\\\?\\" + absolute


def replace_with_retry(
    src: str | os.PathLike,
    dst: str | os.PathLike,
    *,
    retries: int = 3,
    delays: tuple[float, ...] = (0.05, 0.1, 0.2),
) -> None:
    """``os.replace`` 短退避重试：Windows 上目标文件被任何读者打开时，
    替换会报 ``PermissionError``（WinError 5）。默认重试 3 次
    （约 50/100/200ms 退避），仍失败则抛出原异常。"""
    tries = max(0, int(retries))
    delay_list = tuple(delays) or (0.05, 0.1, 0.2)
    for attempt in range(tries + 1):
        try:
            os.replace(src, dst)
            return
        except OSError:
            if attempt >= tries:
                raise
            time.sleep(delay_list[min(attempt, len(delay_list) - 1)])


def read_head(path: str | os.PathLike, limit: int = DEFAULT_READ_LIMIT) -> bytes:
    """只读取文件头部 limit 字节，避免大文件卡死。"""
    with open(to_long_path(path), "rb") as fh:
        return fh.read(limit)


def read_all(path: str | os.PathLike) -> bytes:
    with open(to_long_path(path), "rb") as fh:
        return fh.read()


def is_binary(data: bytes) -> bool:
    return binary_check(data)


def detect_newline(data: bytes | str) -> str:
    """识别换行风格：返回 'CRLF' / 'LF' / 'CR' / 'NONE'。"""
    if isinstance(data, bytes):
        crlf = data.count(b"\r\n")
        lf = data.count(b"\n") - crlf
        cr = data.count(b"\r") - crlf
    else:
        crlf = data.count("\r\n")
        lf = data.count("\n") - crlf
        cr = data.count("\r") - crlf
    if crlf == 0 and lf == 0 and cr == 0:
        return "NONE"
    if crlf >= lf and crlf >= cr:
        return "CRLF"
    if cr > lf:
        return "CR"
    return "LF"


def normalize_newlines(text: str, mode: str = "keep") -> str:
    """newline 策略：keep / LF / CRLF。"""
    if mode in ("keep", "保持", "保持原样", "", None):
        return text
    mode_lower = str(mode).lower()
    if mode_lower in ("lf", "\n"):
        return text.replace("\r\n", "\n").replace("\r", "\n")
    if mode_lower in ("crlf", "\r\n"):
        return text.replace("\r\n", "\n").replace("\r", "\n").replace("\n", "\r\n")
    return text


def encode_text(text: str, encoding: str = "utf-8", *, write_bom: bool = False) -> bytes:
    """将文本编码为目标字节，并按需控制 BOM。"""
    codec = normalize(encoding)
    if codec == "utf-8-sig":
        return text.encode("utf-8-sig") if write_bom else text.encode("utf-8")
    if codec == "utf-8":
        data = text.encode("utf-8")
        return codecs.BOM_UTF8 + data if write_bom else data
    if codec == "utf-16":
        return text.encode("utf-16") if write_bom else text.encode("utf-16-le")
    if codec == "utf-16-le":
        data = text.encode("utf-16-le")
        return codecs.BOM_UTF16_LE + data if write_bom else data
    if codec == "utf-16-be":
        data = text.encode("utf-16-be")
        return codecs.BOM_UTF16_BE + data if write_bom else data
    if codec == "utf-32":
        return text.encode("utf-32") if write_bom else text.encode("utf-32-le")
    return text.encode(codec)


def decode_text(data: bytes, encoding: str = "utf-8", errors: str = "replace") -> str:
    codec = normalize(encoding)
    if codec == "utf-16":
        bom = detect_bom(data)
        if bom is not None and bom.codec == "utf-16":
            return data.decode("utf-16", errors=errors)
        from .encodings import guess_utf16_endian
        endian = guess_utf16_endian(data) or "utf-16-le"
        return data.decode(endian, errors=errors)
    if codec == "utf-32":
        bom = detect_bom(data)
        if bom is not None and bom.codec == "utf-32":
            return data.decode("utf-32", errors=errors)
        return data.decode("utf-32-le", errors=errors)
    try:
        return data.decode(codec, errors=errors)
    except LookupError:
        return data.decode("latin-1", errors="replace")


def backup_path_for(path: str | os.PathLike) -> str:
    """生成备份路径：原名.bak，已存在则追加时间戳/序号。"""
    base = os.fspath(path) + ".bak"
    if not os.path.lexists(to_long_path(base)):
        return base
    stamp = time.strftime("%Y%m%d-%H%M%S")
    candidate = f"{os.fspath(path)}.bak.{stamp}"
    counter = 1
    while os.path.lexists(to_long_path(candidate)):
        candidate = f"{os.fspath(path)}.bak.{stamp}-{counter}"
        counter += 1
    return candidate


@dataclass
class SaveResult:
    saved_path: str
    backup_path: str | None
    bytes_written: int
    encoding: str
    newline: str


def atomic_write_bytes(dest_path: str | os.PathLike, data: bytes, *,
                       backup: bool = False) -> str | None:
    """原子写文件（临时文件 → os.replace），可按需先备份。返回备份路径。"""
    dest = os.fspath(dest_path)
    backup_path: str | None = None
    dest_long = to_long_path(dest)
    if backup and os.path.lexists(dest_long):
        backup_path = backup_path_for(dest)
        shutil.copy2(dest_long, to_long_path(backup_path))
        _log.info("已备份 %s -> %s", dest, backup_path)

    parent = os.path.dirname(os.path.abspath(dest)) or "."
    parent_long = to_long_path(parent)
    if not os.path.isdir(parent_long):
        raise FileNotFoundError(f"目标目录不存在: {parent}")
    fd, tmp_path = tempfile.mkstemp(
        prefix=".encoding_tool_", suffix=".tmp", dir=parent_long
    )
    try:
        with os.fdopen(fd, "wb") as fh:
            fh.write(data)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(to_long_path(tmp_path), dest_long)
    except Exception:
        try:
            os.unlink(to_long_path(tmp_path))
        except OSError:
            pass
        raise
    return backup_path


def save_text(
    text: str,
    dest_path: str | os.PathLike,
    encoding: str = "utf-8",
    *,
    write_bom: bool = False,
    newline: str = "keep",
    backup: bool = True,
) -> SaveResult:
    """转码保存文本：备份 + 原子写。返回保存结果。"""
    codec = normalize(encoding)
    normalized_text = normalize_newlines(text, newline)
    data = encode_text(normalized_text, codec, write_bom=write_bom)
    backup_path = atomic_write_bytes(dest_path, data, backup=backup)
    dest = os.fspath(dest_path)
    _log.info("已保存 %s（编码=%s，BOM=%s，换行=%s，%d 字节）",
              dest, codec, write_bom, newline, len(data))
    return SaveResult(
        saved_path=dest,
        backup_path=backup_path,
        bytes_written=len(data),
        encoding=codec,
        newline=newline,
    )


def transcode_file(
    src_path: str | os.PathLike,
    dest_path: str | os.PathLike,
    source_encoding: str,
    target_encoding: str,
    *,
    write_bom: bool = False,
    newline: str = "keep",
    backup: bool = True,
    errors: str = "strict",
) -> SaveResult:
    """读取源文件按源编码解码，再按目标编码保存（含备份与原子写）。"""
    data = read_all(src_path)
    text = decode_text(data, source_encoding, errors=errors)
    return save_text(
        text,
        dest_path,
        target_encoding,
        write_bom=write_bom,
        newline=newline,
        backup=backup,
    )


def read_full_text(path: str | os.PathLike, encoding: str,
                   errors: str = "replace") -> str:
    return decode_text(read_all(path), encoding, errors=errors)


def human_size(size: int) -> str:
    if size < 1024:
        return f"{size} B"
    if size < 1024 * 1024:
        return f"{size / 1024:.1f} KB"
    if size < 1024 * 1024 * 1024:
        return f"{size / (1024 * 1024):.1f} MB"
    return f"{size / (1024 * 1024 * 1024):.2f} GB"
