# -*- coding: utf-8 -*-
"""测试样本生成器：全部用代码生成，不提交二进制。"""

from __future__ import annotations

import random

from ..config import DEFAULT_READ_LIMIT


def utf8_cn() -> bytes:
    return "中文测试 hello".encode("utf-8")


def utf8_bom() -> bytes:
    return b"\xef\xbb\xbf" + "中文测试 hello".encode("utf-8")


def utf16le() -> bytes:
    return "hello".encode("utf-16-le")


def utf16be_bom() -> bytes:
    return b"\xfe\xff" + "hello".encode("utf-16-be")


def gbk_cn() -> bytes:
    return "中文测试".encode("gbk")


def sjis_jp() -> bytes:
    return "日本語テスト".encode("shift_jis")


def eucjp_jp() -> bytes:
    return "日本語テスト".encode("euc-jp")


def big5_tw() -> bytes:
    return "繁體中文測試".encode("big5")


def euckr_kr() -> bytes:
    return "한국어 테스트".encode("euc-kr")


def broken_utf8() -> bytes:
    # 截断在"测"字多字节中间
    return "中文测试".encode("utf-8")[:-1]


def gbk_as_utf8() -> bytes:
    return "中文测试".encode("gbk")


def utf8_as_latin1() -> bytes:
    # 将 UTF-8 字节按 latin-1 解释得到乱码文本，再以 UTF-8 保存
    mojibake_text = "café".encode("utf-8").decode("latin-1")
    return mojibake_text.encode("utf-8")


def utf8_as_latin1_text() -> str:
    return "café".encode("utf-8").decode("latin-1")


def mojibake_kunjinkao() -> bytes:
    return "锟斤拷".encode("utf-8")


def russian_koi8r() -> bytes:
    return (
        "Привет мир, это тестовый файл.\n"
        "Сегодня хорошая погода, мы гуляем в парке.\n"
        "Москва - столица России.\n"
    ).encode("koi8-r")


def binary_blob() -> bytes:
    rng = random.Random(20261215)
    return rng.randbytes(4096) + b"\x00" * 1024


def empty() -> bytes:
    return b""


def crlf() -> bytes:
    return b"line1\r\nline2\r\n"


def lf() -> bytes:
    return b"line1\nline2\n"


def cr() -> bytes:
    return b"line1\rline2\r"


def long_path() -> str:
    return "C:\\" + "\\".join(["a_very_long_directory_name"] * 14) + "\\file.txt"


SAMPLES = {
    "utf8_cn": utf8_cn,
    "utf8_bom": utf8_bom,
    "utf16le": utf16le,
    "gbk_cn": gbk_cn,
    "sjis_jp": sjis_jp,
    "eucjp_jp": eucjp_jp,
    "big5_tw": big5_tw,
    "euckr_kr": euckr_kr,
    "broken_utf8": broken_utf8,
    "gbk_as_utf8": gbk_as_utf8,
    "utf8_as_latin1": utf8_as_latin1,
    "mojibake_kunjinkao": mojibake_kunjinkao,
    "russian_koi8r": russian_koi8r,
    "binary_blob": binary_blob,
    "empty": empty,
}

__all__ = [
    "DEFAULT_READ_LIMIT",
    "SAMPLES",
    "big5_tw",
    "binary_blob",
    "broken_utf8",
    "cr",
    "crlf",
    "empty",
    "euckr_kr",
    "eucjp_jp",
    "gbk_as_utf8",
    "gbk_cn",
    "lf",
    "long_path",
    "mojibake_kunjinkao",
    "russian_koi8r",
    "sjis_jp",
    "utf16be_bom",
    "utf16le",
    "utf8_as_latin1",
    "utf8_as_latin1_text",
    "utf8_bom",
    "utf8_cn",
]
