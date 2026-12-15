# -*- coding: utf-8 -*-
"""编码注册表、别名规范化、BOM 探测、语种预期、UTF-16 无 BOM 启发式。"""

from __future__ import annotations

import codecs
import re
from dataclasses import dataclass

from ..config import CANDIDATE_ENCODINGS


def _compact(name: str) -> str:
    return re.sub(r"[^a-z0-9]", "", name.strip().lower())


# 规范编码名 -> 别名列表
_ALIAS_GROUPS: dict[str, list[str]] = {
    "utf-8": ["utf-8", "utf8", "u8", "utf"],
    "utf-8-sig": ["utf-8-sig", "utf8sig", "utf-8sig", "utf8bom"],
    "utf-16": ["utf-16", "utf16", "utf16auto"],
    "utf-16-le": ["utf-16-le", "utf16le", "utf-16le"],
    "utf-16-be": ["utf-16-be", "utf16be", "utf-16be"],
    "utf-32": ["utf-32", "utf32"],
    "utf-32-le": ["utf-32-le", "utf32le"],
    "utf-32-be": ["utf-32-be", "utf32be"],
    "gb18030": ["gb18030", "gb-18030", "cp54936"],
    "gbk": ["gbk", "cp936", "ms936", "windows-936", "936"],
    "gb2312": ["gb2312", "gb-2312", "csgb2312", "iso-ir-58", "chinese", "euc-cn"],
    "big5": ["big5", "big5-tw", "csbig5", "cp950", "ms950"],
    "big5hkscs": ["big5hkscs", "big5-hkscs", "big5_hkscs"],
    "shift_jis": ["shift_jis", "shift-jis", "sjis", "csshiftjis", "ms_kanji", "mskanji"],
    "cp932": ["cp932", "ms932", "windows-31j", "windows31j"],
    "euc-jp": ["euc-jp", "eucjp", "euc_jp", "ujis"],
    "iso2022_jp": ["iso2022_jp", "iso2022jp", "iso-2022-jp"],
    "euc-kr": ["euc-kr", "euckr", "euc_kr", "korean", "ksc5601", "ks_c_5601-1987"],
    "cp949": ["cp949", "ms949", "uhc", "windows-949"],
    "cp1252": ["cp1252", "windows-1252", "windows1252"],
    "latin-1": ["latin-1", "latin1", "iso-8859-1", "iso8859-1", "l1", "cp819"],
    "cp437": ["cp437", "ibm437", "437"],
    "cp1251": ["cp1251", "windows-1251", "windows1251"],
    "koi8-r": ["koi8-r", "koi8r", "koi8_r"],
    "ascii": ["ascii", "us-ascii", "646"],
}

_ALIAS_TO_CANON: dict[str, str] = {}
for _canon, _aliases in _ALIAS_GROUPS.items():
    _ALIAS_TO_CANON[_compact(_canon)] = _canon
    for _alias in _aliases:
        _ALIAS_TO_CANON[_compact(_alias)] = _canon


DISPLAY_NAMES: dict[str, str] = {
    "utf-8": "UTF-8",
    "utf-8-sig": "UTF-8 (BOM)",
    "utf-16": "UTF-16",
    "utf-16-le": "UTF-16 LE",
    "utf-16-be": "UTF-16 BE",
    "utf-32": "UTF-32",
    "utf-32-le": "UTF-32 LE",
    "utf-32-be": "UTF-32 BE",
    "gb18030": "GB18030",
    "gbk": "GBK",
    "gb2312": "GB2312",
    "big5": "Big5",
    "big5hkscs": "Big5-HKSCS",
    "shift_jis": "Shift_JIS",
    "cp932": "CP932",
    "euc-jp": "EUC-JP",
    "iso2022_jp": "ISO-2022-JP",
    "euc-kr": "EUC-KR",
    "cp949": "CP949",
    "cp1252": "Windows-1252",
    "latin-1": "Latin-1",
    "cp437": "CP437",
    "cp1251": "Windows-1251",
    "koi8-r": "KOI8-R",
    "ascii": "ASCII",
}


def normalize(name: str) -> str:
    """把编码别名统一成规范 codec 名；未知名称返回小写去空白结果。"""
    if not name:
        return ""
    if not isinstance(name, str):
        name = str(name)
    key = _compact(name)
    if key in _ALIAS_TO_CANON:
        return _ALIAS_TO_CANON[key]
    try:
        info = codecs.lookup(name)
    except LookupError:
        return name.strip().lower()
    key2 = _compact(info.name)
    if key2 in _ALIAS_TO_CANON:
        return _ALIAS_TO_CANON[key2]
    return info.name


def display_name(codec: str) -> str:
    codec = normalize(codec)
    return DISPLAY_NAMES.get(codec, codec.upper())


@dataclass(frozen=True)
class BOMInfo:
    """探测到的 BOM 信息。"""

    codec: str
    label: str
    length: int
    raw: bytes
    endian: str = ""

    def hex_string(self) -> str:
        return " ".join(f"{b:02X}" for b in self.raw)


_BOMS: list[tuple[bytes, str, str, str]] = [
    (codecs.BOM_UTF32_LE, "utf-32", "UTF-32 LE", "le"),
    (codecs.BOM_UTF32_BE, "utf-32", "UTF-32 BE", "be"),
    (codecs.BOM_UTF8, "utf-8-sig", "UTF-8", ""),
    (codecs.BOM_UTF16_LE, "utf-16", "UTF-16 LE", "le"),
    (codecs.BOM_UTF16_BE, "utf-16", "UTF-16 BE", "be"),
]


def detect_bom(data: bytes) -> BOMInfo | None:
    """检测数据开头的 BOM（UTF-32 优先于 UTF-16，因前缀重叠）。"""
    if not data:
        return None
    for raw, codec, label, endian in _BOMS:
        if data.startswith(raw):
            return BOMInfo(codec=codec, label=label, length=len(raw), raw=raw, endian=endian)
    return None


_SCRIPT_MAP: dict[str, tuple[str, ...]] = {
    "gb18030": ("han",),
    "gbk": ("han",),
    "gb2312": ("han",),
    "big5": ("han",),
    "big5hkscs": ("han",),
    "shift_jis": ("kana", "han"),
    "cp932": ("kana", "han"),
    "euc-jp": ("kana", "han"),
    "iso2022_jp": ("kana", "han"),
    "euc-kr": ("hangul",),
    "cp949": ("hangul",),
    "cp1252": ("latin",),
    "latin-1": ("latin",),
    "cp437": ("latin",),
    # KOI8-R / CP1251 是西里尔编码，不是拉丁编码。
    # 早期把它们映射成 latin 会让正确的俄文编码被扣 15 分，并输给 cp1252 误读。
    "cp1251": ("cyrillic",),
    "koi8-r": ("cyrillic",),
    "ascii": ("latin",),
}


def expected_scripts(codec: str) -> set[str]:
    """该编码的预期文字种类；Unicode 系返回空集（不奖励也不惩罚）。"""
    codec = normalize(codec)
    return set(_SCRIPT_MAP.get(codec, ()))


def guess_utf16_endian(data: bytes) -> str | None:
    """无 BOM 的 UTF-16 字节序启发式：统计奇数位/偶数位 0x00 比例。

    ASCII 为主的 UTF-16-LE 文本高位字节在奇数位为 0；BE 则相反。
    返回 'utf-16-le' / 'utf-16-be' / None。
    """
    if len(data) < 4:
        return None
    sample = data[:8192]
    if len(sample) % 2:
        sample = sample[:-1]
    even = sample[0::2]
    odd = sample[1::2]
    if not even or not odd:
        return None
    even_zero = even.count(0) / len(even)
    odd_zero = odd.count(0) / len(odd)
    if odd_zero >= 0.6 and even_zero < 0.05 and (odd_zero - even_zero) >= 0.4:
        return "utf-16-le"
    if even_zero >= 0.6 and odd_zero < 0.05 and (even_zero - odd_zero) >= 0.4:
        return "utf-16-be"
    return None


def is_candidate(codec: str) -> bool:
    return normalize(codec) in CANDIDATE_ENCODINGS
