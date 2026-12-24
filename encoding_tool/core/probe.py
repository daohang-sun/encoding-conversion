# -*- coding: utf-8 -*-
"""多编码解码探测、异常扫描、评分排序。纯逻辑，不依赖 tkinter。"""

from __future__ import annotations

import os
import re
import unicodedata
from dataclasses import dataclass, field

from ..config import CANDIDATE_ENCODINGS, PROBE_TEXT_LIMIT
from .encodings import (
    detect_bom,
    display_name,
    expected_scripts,
    guess_utf16_endian,
    normalize,
)


@dataclass(frozen=True)
class Anomaly:
    start: int          # 字符索引（含）
    end: int            # 字符索引（不含）
    line: int           # 1-based 行号
    kind: str           # replacement | control | c1 | pua | unassigned | mojibake | invisible | surrogate
    severity: int       # 1=提示 2=警告 3=严重
    sample: str         # 片段，最长 40 字符


@dataclass
class ProbeResult:
    codec: str
    display_name: str
    strict_ok: bool
    error_offset: int | None
    error_reason: str | None
    text: str
    decoded_ratio: float
    anomalies: list[Anomaly]
    counts: dict[str, int] = field(default_factory=dict)
    script_ratio: dict[str, float] = field(default_factory=dict)
    mojibake_hits: list[str] = field(default_factory=list)
    score: float = 0.0
    plausibility: float = 0.0
    head_preview: str = ""
    text_truncated: bool = False


MOJIBAKE_PATTERNS: tuple[str, ...] = (
    "锟斤拷",
    "锘",
    "烫烫烫",
    "屯屯屯",
    "Ã©",
    "Ã¨",
    "Ã¢",
    "â€™",
    "â€œ",
    "â€",
    "ï¿½",
    "???",
    "Â ",
)

_QUESTION_RUN_RE = re.compile(r"\?{3,}")
# 通用 UTF-8 被按 latin-1/cp1252 误读的序列：前导字节映射 + 续字节映射
_UTF8_AS_LATIN1_RE = re.compile(r"[\u00c2-\u00f4][\u0080-\u00bf]")

_SUSPICIOUS_RE = re.compile(
    "[\x00-\x08\x0b\x0c\x0e-\x1f\x7f-\x9f"
    "\ud800-\udfff\ue000-\uf8ff\ufffd\ufeff"
    "\u200b-\u200f\u202a-\u202e\u2060-\u2064\u00ad]"
)

_INVISIBLE_CODEPOINTS = {
    0x00AD, 0x200B, 0x200C, 0x200D, 0x200E, 0x200F,
    0x202A, 0x202B, 0x202C, 0x202D, 0x202E,
    0x2060, 0x2061, 0x2062, 0x2063, 0x2064,
    0xFEFF,
}

_COUNT_KEYS = (
    "replacement", "surrogate", "control", "c1", "pua",
    "unassigned", "invisible", "mojibake",
)

_COUNT_LIMITS = {
    "replacement": 40.0,
    "control": 30.0,
    "c1": 20.0,
    "pua": 30.0,
    "unassigned": 20.0,
    "invisible": 15.0,
}

# 常见汉字集合：仅用于同分数时的语种合理性排序（不影响评分公式）
# 大文件仅对前 32K 字符做异常扫描/语种统计/评分特征提取，保证 1 MiB 探测在 2 秒内完成
ANALYSIS_SAMPLE_CHARS = 32768

_COMMON_HAN = set(
    "的一是不了在人有我他这中大来上国个到说们为子和你地出道也时年得就那要下以生会"
    "自着去之过家学对可她里后小么心多天而能好都然没日于起还发成事只作当想看文无开"
    "手十用主行方又如前所本见经头面公同三已老从动两长知民样现分将外但身些与高意进"
    "把法此实回二理美点月明其种声全工己话儿者向情部正名定女问力机给等几很业最间新"
    "什打便位因重被走电四第门相次东政海口使教西再平真听世气信北少关并内加化由却代"
    "军产入先山五太水万市眼体别处总才场师书比住员九笑性通目华报立马命张活难神数件"
    "安表原车白应路期叫死常提感金何更反合放做系计或司利受光王果亲界及今京务制解各"
    "任至清物台象记边共风战干接它许八特觉望直服毛林题建南度统色字请交爱让认算论百"
    "吃义科怎元社术结六功指思非流每青管夫连远资队跟带花快条院变联言权往展该领传近"
    "留红治决周保达办运武半候七必城父强步完革深区即求品士转量空甚众技轻程告江语英"
    "基派满式李息写呢识极令黄德收脸钱党倒未持取设始版双历越史商千片容研像找友孩站"
    "广改议形委早房音火际则首单据导影失拿网香似斯专石若兵弟谁校读志飞观争究包组造"
    "落视济喜离虽坏兴切团繁體測試日本語漢字"
)


_COMMON_HANGUL = set(
    "한국어테스트가나다라마바사아자차카타파하고너도로모보소오조초코토포호"
    "구누두루무부수우주추쿠투푸후그느드르므브스으즈츠크트프흐기니디리미비시이지치키티피히"
    "안녕하세요감사합니다사람시간일년오늘내일어디누구무엇왜어떻게좋다많다작다크다"
    "한국어 테스트"
)

# 俄语常用字母（含大小写与 ё）。仅在编码的预期文字种类包含 cyrillic 时参与
# 合理性统计，否则 GBK/Shift_JIS 字节被 KOI8-R 误读出的"伪西里尔"会被高估。
_COMMON_CYRILLIC = set(
    "абвгдеёжзийклмнопрстуфхцчшщъыьэюя"
    "АБВГДЕЁЖЗИЙКЛМНОПРСТУФХЦЧШЩЪЫЬЭЮЯ"
)


def _build_common_regex(extra: str = ""):
    chars = "".join(sorted(_COMMON_HAN | _COMMON_HANGUL))
    escaped = "".join("\\" + c if c in "\\]^-[" else c for c in chars)
    pattern = (
        "[A-Za-z0-9_{}\\[\\]();=<>+\\-*/.,:'\"#!]"
        "|[\u3040-\u309f\u30a0-\u30ff]"
        f"|[{escaped}]"
    )
    if extra:
        extra_escaped = "".join("\\" + c if c in "\\]^-[" else c for c in extra)
        pattern += f"|[{extra_escaped}]"
    return re.compile(pattern)


_COMMON_CHAR_RE = _build_common_regex()
_COMMON_CHAR_CYR_RE = _build_common_regex("".join(sorted(_COMMON_CYRILLIC)))

# 拉丁编码的非 ASCII 字符（重音字母）全量视为常见：法/德/西文里 ä ö ü é 之类
# 本身就是正常字符，不能因为不在 ASCII 常见集里就算"不合理"。
_LATIN_BROAD_RE = re.compile("[A-Za-z\u00c0-\u024f\u1e00-\u1eff]")


def find_mojibake(text: str) -> list[str]:
    """返回命中的乱码特征串（每个特征串最多记一次）。"""
    hits: list[str] = []
    for pattern in MOJIBAKE_PATTERNS:
        if pattern == "???":
            if _QUESTION_RUN_RE.search(text):
                hits.append(pattern)
        elif pattern in text:
            hits.append(pattern)
    if _UTF8_AS_LATIN1_RE.search(text):
        hits.append("utf8-as-latin1")
    return hits


def _char_kind(ch: str) -> str | None:
    o = ord(ch)
    if o == 0xFFFD:
        return "replacement"
    if 0xD800 <= o <= 0xDFFF:
        return "surrogate"
    if o < 0x20 and ch not in "\t\n\r":
        return "control"
    if o == 0x7F:
        return "control"
    if 0x80 <= o <= 0x9F:
        return "c1"
    if 0xE000 <= o <= 0xF8FF:
        return "pua"
    if o in _INVISIBLE_CODEPOINTS:
        return "invisible"
    if unicodedata.category(ch) == "Cn":
        return "unassigned"
    return None


_SEVERITY = {
    "replacement": 3,
    "surrogate": 3,
    "control": 3,
    "c1": 2,
    "pua": 2,
    "unassigned": 2,
    "invisible": 1,
    "mojibake": 3,
}

# 字符 -> 类别缓存。scan() 会对同一段文本的每个候选编码重复分类，缓存后
# 只需要按"去重后的字符集合"分类一次，同时保证大/小文本走同一套判定。
_KIND_CACHE: dict[str, str | None] = {}


def _classify(ch: str) -> str | None:
    """带缓存的 _char_kind。"""
    try:
        return _KIND_CACHE[ch]
    except KeyError:
        kind = _char_kind(ch)
        _KIND_CACHE[ch] = kind
        return kind


def _unassigned_chars(text: str) -> set[str]:
    """文本中出现的未分配码位（_SUSPICIOUS_RE 未覆盖，需要单独一遍）。"""
    found = {ch for ch in set(text) if _classify(ch) == "unassigned"}
    return found


def _mojibake_spans(text: str) -> list[tuple[int, int, str]]:
    spans: list[tuple[int, int, str]] = []
    for pattern in MOJIBAKE_PATTERNS:
        if pattern == "???":
            for m in _QUESTION_RUN_RE.finditer(text):
                spans.append((m.start(), m.end(), pattern))
        else:
            start = 0
            while True:
                idx = text.find(pattern, start)
                if idx < 0:
                    break
                spans.append((idx, idx + len(pattern), pattern))
                start = idx + len(pattern)
    spans.sort(key=lambda item: (item[0], item[1]))
    return spans


def _fill_lines(text: str, spans: list[tuple[int, int]]) -> list[int]:
    """给按 start 升序的 spans 计算 1-based 行号（增量计数）。"""
    lines: list[int] = []
    line = 1
    cursor = 0
    for start, _end in spans:
        line += text.count("\n", cursor, start)
        lines.append(line)
        cursor = start
    return lines


def scan(text: str) -> list[Anomaly]:
    """扫描文本中的异常字符与乱码特征串，按位置排序返回。

    小文本与大文本走同一条路径：先用正则定位常规可疑字符，再补一遍未分配码位。
    早期实现按文本长度分两条分支，大文本分支漏检未分配码位，导致同一文件在
    20000 字符阈值两侧得到不同的异常统计。
    """
    if not text:
        return []

    raw: list[tuple[int, int, str]] = []
    for m in _SUSPICIOUS_RE.finditer(text):
        kind = _classify(m.group(0))
        if kind is not None:
            raw.append((m.start(), m.start() + 1, kind))

    unassigned = _unassigned_chars(text)
    if unassigned:
        pattern = "[" + "".join(re.escape(ch) for ch in sorted(unassigned)) + "]"
        try:
            cn_re = re.compile(pattern)
        except re.error:  # pragma: no cover - 极端字符组合兜底
            cn_re = None
        if cn_re is not None:
            for m in cn_re.finditer(text):
                raw.append((m.start(), m.start() + 1, "unassigned"))

    raw.sort()

    # 合并相邻同类片段（不会跨越换行：换行符本身不可疑，天然断开相邻关系）
    merged: list[tuple[int, int, str]] = []
    for start, end, kind in raw:
        if merged and merged[-1][1] == start and merged[-1][2] == kind:
            merged[-1] = (merged[-1][0], end, kind)
        else:
            merged.append((start, end, kind))

    anomalies: list[Anomaly] = []
    if merged:
        lines = _fill_lines(text, [(s, e) for s, e, _k in merged])
        for (start, end, kind), line in zip(merged, lines):
            anomalies.append(Anomaly(
                start=start,
                end=end,
                line=line,
                kind=kind,
                severity=_SEVERITY[kind],
                sample=text[start:min(end, start + 40)],
            ))

    # 乱码特征串
    spans = _mojibake_spans(text)
    if spans:
        lines = _fill_lines(text, [(s, e) for s, e, _p in spans])
        for (start, end, _pattern), line in zip(spans, lines):
            anomalies.append(Anomaly(
                start=start,
                end=end,
                line=line,
                kind="mojibake",
                severity=3,
                sample=text[start:min(end, start + 40)],
            ))

    anomalies.sort(key=lambda a: (a.start, a.end))
    return anomalies


def anomaly_counts(anomalies: list[Anomaly]) -> dict[str, int]:
    counts = {key: 0 for key in _COUNT_KEYS}
    for anomaly in anomalies:
        counts[anomaly.kind] = counts.get(anomaly.kind, 0) + (
            1 if anomaly.kind == "mojibake" else (anomaly.end - anomaly.start)
        )
    return counts


# ── 文字种类统计 ────────────────────────────────────────────────
_HAN_RE = re.compile(
    "[\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff"
    "\U00020000-\U0002ebef]"
)
_KANA_RE = re.compile(
    "[\u3040-\u30ff\u31f0-\u31ff\uff66-\uff9f]"
)
# 常见假名不含半角片假名：整篇半角片假名通常是 Shift_JIS 误读字节流
_COMMON_KANA_RE = re.compile(r"[\u3040-\u309f\u30a0-\u30ff]")
_HANGUL_RE = re.compile(
    "[\u1100-\u11ff\u3130-\u318f\uac00-\ud7af]"
)
_CYRILLIC_RE = re.compile(
    "[\u0400-\u04ff\u0500-\u052f\u2de0-\u2dff]"
)
_LATIN_RE = re.compile(
    "[A-Za-z\u00c0-\u024f\u1e00-\u1eff]"
)
_ASCII_RE = re.compile(r"[\x00-\x7f]")
_NON_WS_RE = re.compile(r"\S")

SCRIPT_KEYS = ("han", "kana", "hangul", "cyrillic", "latin", "ascii", "other")


def compute_script_ratio(text: str) -> dict[str, float]:
    keys = SCRIPT_KEYS
    if not text:
        return {key: 0.0 for key in keys}
    total_non_ws = len(_NON_WS_RE.findall(text))
    if total_non_ws == 0:
        return {key: 0.0 for key in keys}
    han = len(_HAN_RE.findall(text))
    kana = len(_KANA_RE.findall(text))
    hangul = len(_HANGUL_RE.findall(text))
    cyrillic = len(_CYRILLIC_RE.findall(text))
    latin = len(_LATIN_RE.findall(text))
    ascii_count = len(_ASCII_RE.findall(text))
    other = max(0, total_non_ws - han - kana - hangul - cyrillic - latin)
    denom = max(1, total_non_ws)
    return {
        "han": han / denom,
        "kana": kana / denom,
        "hangul": hangul / denom,
        "cyrillic": cyrillic / denom,
        "latin": latin / denom,
        "ascii": min(1.0, ascii_count / denom),
        "other": other / denom,
    }


def common_char_ratio(text: str, codec: str | None = None) -> float:
    """常见字符占比：用于同分排序（区分正确解码与偶发合法乱码解码）。

    传入 codec 时按该编码的预期文字种类选择字符集：西里尔编码额外计入俄语
    常用字母，避免真俄文因"常见字符集里没有西里尔"而被判为不合理。
    """
    if not text:
        return 0.0
    total = len(_NON_WS_RE.findall(text))
    if not total:
        return 0.0
    pattern = _COMMON_CHAR_RE
    if codec is not None and "cyrillic" in expected_scripts(codec):
        pattern = _COMMON_CHAR_CYR_RE
    common = len(pattern.findall(text))
    return min(1.0, common / total)


_NON_ASCII_RE = re.compile(r"[^\x00-\x7f]")


def non_ascii_plausibility(text: str, codec: str | None = None) -> float:
    """非 ASCII 子集上的常见字符占比。

    ``common_char_ratio`` 统计全部字符，而 ASCII 部分（逗号、数字、空格）在任何
    单字节编码下解码结果完全相同，属于共享噪声——一份 GBK 导出的 CSV 无论用
    GBK 还是 KOI8-R 解码，ASCII 占比都一样高，区分度被抹平。只看非 ASCII 子集
    才能反映"解码出的非 ASCII 字符像不像该编码预期的文字"。

    返回值范围 0.0–1.0；纯 ASCII 文本返回 1.0（不提供任何负面信号）。
    """
    if not text:
        return 1.0
    non_ascii = "".join(_NON_ASCII_RE.findall(text))
    if not non_ascii:
        return 1.0
    scripts = expected_scripts(codec) if codec is not None else ()
    if "cyrillic" in scripts:
        pattern = _COMMON_CHAR_CYR_RE
    elif "latin" in scripts:
        pattern = _LATIN_BROAD_RE
    else:
        pattern = _COMMON_CHAR_RE
    return min(1.0, len(pattern.findall(non_ascii)) / len(non_ascii))


def cyrillic_purity(text: str) -> float:
    """非 ASCII 子集中落在俄语常用字母集内的占比。

    真俄文的非 ASCII 字符几乎全是常用西里尔字母（≈1.0）；而 GBK / Shift_JIS
    字节被 KOI8-R、CP1251 误读出的"伪西里尔"会混入大量制表符、框线与罕见字母
    （实测 0.47–0.60）。这是区分两者的可靠信号。
    """
    if not text:
        return 1.0
    non_ascii = "".join(_NON_ASCII_RE.findall(text))
    if not non_ascii:
        return 1.0
    return min(1.0, len(_COMMON_CHAR_CYR_RE.findall(non_ascii)) / len(non_ascii))


# ── 二进制判定 ──────────────────────────────────────────────────
def binary_check(data: bytes) -> bool:
    """返回 True 表示看起来是二进制数据而非文本。"""
    if not data:
        return False
    if detect_bom(data) is not None:
        return False
    if guess_utf16_endian(data) is not None:
        return False
    sample = data[:65536]
    length = len(sample)
    nul_ratio = sample.count(0) / length
    if nul_ratio > 0.01:
        return True
    controls = sum(1 for b in sample if b < 32 and b not in (9, 10, 13))
    if controls / length > 0.30:
        return True
    try:
        text = data.decode("utf-8")
        head = text[:4096]
        if any(ord(ch) < 32 and ch not in "\t\n\r" for ch in head):
            return True
        return False
    except UnicodeDecodeError:
        pass
    return controls / length > 0.05


# ── 源码文件识别与 ASCII 结构占比 ───────────────────────────────
_SOURCE_EXTENSIONS = {
    ".py", ".pyw", ".c", ".h", ".cpp", ".hpp", ".cc", ".js", ".ts",
    ".jsx", ".tsx", ".java", ".go", ".rs", ".cs", ".php", ".rb", ".sh",
    ".bash", ".bat", ".cmd", ".ps1", ".json", ".xml", ".html", ".htm",
    ".css", ".scss", ".ini", ".cfg", ".toml", ".yaml", ".yml", ".sql",
    ".md", ".mk", ".cmake", ".lua",
}


def is_source_file(filename: str, text_head: str = "") -> bool:
    ext = os.path.splitext(filename or "")[1].lower()
    if ext in _SOURCE_EXTENSIONS:
        return True
    head = (text_head or "").lstrip("\ufeff \t\r\n")[:200]
    markers = (
        "#!", "def ", "import ", "from ", "class ", "#include",
        "<?php", "function ", "package ", "using ", "public ",
    )
    return head.startswith(markers)


def ascii_struct_ratio(text: str) -> float:
    """ASCII 结构占比：ASCII 字符在文本中的比例。"""
    if not text:
        return 0.0
    non_ascii = len(_NON_ASCII_RE.findall(text))
    return max(0.0, (len(text) - non_ascii) / len(text))


_WORD_STRUCT_RE = re.compile(r"[ ,.\-!?;:()]")


def word_struct_ratio(text: str) -> float:
    """ASCII 空格与常见标点占比：自然语言散文（尤其俄文）的强特征。"""
    if not text:
        return 0.0
    return len(_WORD_STRUCT_RE.findall(text)) / len(text)


# ── 评分 ────────────────────────────────────────────────────────
def compute_score(
    codec: str,
    *,
    strict_ok: bool,
    counts: dict[str, int],
    text_len: int,
    script_ratio: dict[str, float],
    mojibake_hits: list[str],
    is_source: bool = False,
    ascii_ratio: float = 0.0,
    has_bom: bool = False,
    decoded_ratio: float = 0.0,
    error_at_tail: bool = True,
    word_struct_ratio: float = 0.0,
    plausibility: float = 1.0,
    non_ascii_plausibility: float = 1.0,
    cyrillic_purity: float = 1.0,
) -> float:
    """按方案 §3.6 公式计算 0–100 置信度（含少量调参修正）。

    error_at_tail 表示 strict 解码失败位置是否落在数据末尾（真截断）。
    默认为 True 以保持既有调用方行为；decode_one 会按实际错误偏移设置。

    word_struct_ratio 是 ASCII 空格与常见标点占比，用于识别西里尔编码的误读：
    真正的俄文散文必然带空格与标点，而 GBK / Shift_JIS 字节被 KOI8-R、CP1251
    解码出的"伪西里尔"一个空格都没有。

    plausibility 是全量常见字符占比；non_ascii_plausibility 只统计非 ASCII 子集。
    实测正确编码的全量占比均 >= 0.66，误读多在 0.23–0.42，因此低于 0.5 时按差距
    扣分，避免多种误读编码与正确编码并列满分。

    cyrillic_purity 是非 ASCII 子集中俄语常用字母的占比，仅对西里尔编码生效：
    真俄文 ≈ 1.0，GBK / Shift_JIS 字节被误读出的"伪西里尔"实测 0.47–0.60。
    """
    codec = normalize(codec)
    denom = max(1, text_len)
    score = 100.0
    if not strict_ok:
        score -= 40.0
        # 截断/末尾损坏的 UTF-8：仅当解码错误落在数据尾部（真截断）时才给足额补偿；
        # 错误出现在中段说明该编码根本不匹配，补偿必须受限，否则会与正确编码并列满分。
        if codec in ("utf-8", "utf-8-sig"):
            ratio = max(0.0, min(1.0, decoded_ratio))
            if error_at_tail:
                score += min(55.0, 70.0 * ratio)
            else:
                score += min(15.0, 25.0 * ratio)
    score -= min(_COUNT_LIMITS["replacement"], 100.0 * counts.get("replacement", 0) / denom)
    score -= min(_COUNT_LIMITS["control"], 100.0 * counts.get("control", 0) / denom)
    score -= min(_COUNT_LIMITS["c1"], 100.0 * counts.get("c1", 0) / denom)
    score -= min(_COUNT_LIMITS["pua"], 100.0 * counts.get("pua", 0) / denom)
    score -= min(_COUNT_LIMITS["unassigned"], 100.0 * counts.get("unassigned", 0) / denom)
    score -= min(25.0, 15.0 * len(mojibake_hits))
    score -= min(_COUNT_LIMITS["invisible"], 10.0 * counts.get("invisible", 0))

    exp = expected_scripts(codec)
    if exp:
        hit = sum(script_ratio.get(s, 0.0) for s in exp)
        score += 10.0 if hit >= 0.05 else -15.0
        # 西里尔编码的词结构校验：真俄文有空格/标点，误读的 CJK 字节流没有
        if "cyrillic" in exp:
            if word_struct_ratio < 0.01:
                score -= 35.0
            elif word_struct_ratio < 0.05:
                score -= 15.0
            # 伪西里尔识别：非 ASCII 子集里混了大量制表符/框线/罕见字母。
            # 真俄文 ≈ 1.0，GBK/Shift_JIS 字节误读实测 0.47–0.60。
            if cyrillic_purity < 0.75:
                score -= min(35.0, 100.0 * (0.75 - cyrillic_purity))

    if codec in ("latin-1", "cp437"):
        score -= 20.0

    # 常见字符占比过低说明解码结果不像自然语言（典型误读），按差距扣分
    if plausibility < 0.5:
        score -= min(20.0, 60.0 * (0.5 - plausibility))
    # 非 ASCII 子集完全不像该编码预期的文字（如 GBK 字节被 Big5 读成乱码汉字）：
    # 全量占比被共享的 ASCII 部分稀释，这里只看非 ASCII 才拉得开。
    # 阈值取 0.2 而非 0.5，避免误伤生僻字与繁体中文（实测 0.09–0.41）。
    if non_ascii_plausibility < 0.2:
        score -= min(20.0, 100.0 * (0.2 - non_ascii_plausibility))

    if is_source and ascii_ratio >= 0.3:
        score += 10.0

    # 无 BOM 时 utf-8-sig 不应与 utf-8 平分
    if codec == "utf-8-sig" and not has_bom:
        score -= 15.0
    # 自动 utf-16 在无 BOM 时依赖启发式，略让位于显式字节序
    if codec == "utf-16" and not has_bom:
        score -= 2.0
    # 通用 UTF-8→latin-1 误读序列单独加重惩罚（公式中的 mojibake_hits 上限为 25）
    if "utf8-as-latin1" in mojibake_hits:
        score -= 30.0

    return max(0.0, min(100.0, score))


class _DecodeFailure(Exception):
    def __init__(self, offset: int, reason: str):
        super().__init__(reason)
        self.offset = offset
        self.reason = reason


def _decode_strict(data: bytes, codec: str, bom_codec: str | None) -> str:
    if not data:
        return ""
    if codec == "utf-16":
        if bom_codec == "utf-16":
            return data.decode("utf-16")
        endian = guess_utf16_endian(data)
        if endian is None:
            raise _DecodeFailure(0, "缺少 BOM 或无法判定 UTF-16 字节序")
        return data.decode(endian)
    if codec == "utf-32":
        if bom_codec == "utf-32":
            return data.decode("utf-32")
        # 无 BOM 的 UTF-32：尝试按零字节分布猜 LE/BE
        sample = data[: min(len(data), 8192)]
        if len(sample) >= 8:
            mod0 = sample[0::4]
            mod1 = sample[1::4]
            mod2 = sample[2::4]
            mod3 = sample[3::4]
            if len(mod1) and mod1.count(0) / len(mod1) > 0.6 and mod2.count(0) / len(mod2) > 0.6 \
                    and mod3.count(0) / len(mod3) > 0.6:
                return data.decode("utf-32-le")
            if len(mod0) and mod0.count(0) / len(mod0) > 0.6 and mod1.count(0) / len(mod1) > 0.6 \
                    and mod2.count(0) / len(mod2) > 0.6:
                return data.decode("utf-32-be")
        raise _DecodeFailure(0, "缺少 BOM 或无法判定 UTF-32 字节序")
    return data.decode(codec)


def _decode_replace(data: bytes, codec: str, bom_codec: str | None) -> str:
    if not data:
        return ""
    if codec == "utf-16":
        if data[:2] in (b"\xff\xfe", b"\xfe\xff"):
            return data.decode("utf-16", errors="replace")
        endian = guess_utf16_endian(data) or "utf-16-le"
        return data.decode(endian, errors="replace")
    if codec == "utf-32":
        if bom_codec == "utf-32":
            return data.decode("utf-32", errors="replace")
        return data.decode("utf-32-le", errors="replace")
    try:
        return data.decode(codec, errors="replace")
    except (LookupError, UnicodeError):
        return data.decode("latin-1", errors="replace")


def decode_one(data: bytes, codec: str, filename: str = "",
               analysis_limit: int = ANALYSIS_SAMPLE_CHARS,
               text_limit: int | None = None) -> ProbeResult:
    """用指定编码解码数据（strict + replace 双路），返回完整探测结果。

    text_limit 为存入 ``ProbeResult.text`` 的最大字符数；None / <=0 表示不截断。
    探测全部候选时默认截断（PROBE_TEXT_LIMIT），避免为 23 个候选同时持有完整
    解码文本；显示全文 / 另存为 / 复制等路径不传该参数以保留完整文本。
    """
    codec = normalize(codec)
    bom = detect_bom(data)
    bom_codec = bom.codec if bom is not None else None
    has_bom = bom is not None

    strict_ok = True
    error_offset: int | None = None
    error_reason: str | None = None
    try:
        text = _decode_strict(data, codec, bom_codec)
    except UnicodeDecodeError as exc:
        strict_ok = False
        error_offset = exc.start
        error_reason = exc.reason
        text = _decode_replace(data, codec, bom_codec)
    except _DecodeFailure as exc:
        strict_ok = False
        error_offset = exc.offset
        error_reason = exc.reason
        text = _decode_replace(data, codec, bom_codec)
    except (LookupError, UnicodeError) as exc:
        strict_ok = False
        error_offset = 0
        error_reason = str(exc)
        text = _decode_replace(data, codec, bom_codec)

    if strict_ok:
        decoded_ratio = 1.0
    elif not data:
        decoded_ratio = 1.0
    elif error_offset is not None:
        decoded_ratio = max(0.0, min(1.0, error_offset / len(data)))
    else:
        decoded_ratio = 0.0

    # strict 失败位置是否落在数据尾部（真截断/末尾损坏），用于区分"截断的 UTF-8"
    # 与"根本不匹配的编码"。阈值取 8 字节：UTF-8 截断残留不会超过一个字符宽度。
    error_at_tail = True
    if not strict_ok and error_offset is not None and data:
        error_at_tail = (len(data) - error_offset) <= 8

    # 大文本仅分析前 N 个字符，小文本全量分析（计数/异常/语种比例同口径）
    analysis_text = text
    if analysis_limit > 0 and len(analysis_text) > analysis_limit:
        analysis_text = analysis_text[:analysis_limit]

    anomalies = scan(analysis_text)
    counts = anomaly_counts(anomalies)
    mojibake_hits = find_mojibake(analysis_text)
    script_ratio = compute_script_ratio(analysis_text)
    source = is_source_file(filename, text[:2048])
    ascii_ratio = ascii_struct_ratio(analysis_text)
    word_struct = word_struct_ratio(analysis_text)
    plausibility = common_char_ratio(analysis_text, codec)
    na_plaus = non_ascii_plausibility(analysis_text, codec)
    cyr_purity = cyrillic_purity(analysis_text)
    score = compute_score(
        codec,
        strict_ok=strict_ok,
        counts=counts,
        text_len=len(analysis_text),
        script_ratio=script_ratio,
        mojibake_hits=mojibake_hits,
        is_source=source,
        ascii_ratio=ascii_ratio,
        has_bom=has_bom,
        decoded_ratio=decoded_ratio,
        error_at_tail=error_at_tail,
        word_struct_ratio=word_struct,
        plausibility=plausibility,
        non_ascii_plausibility=na_plaus,
        cyrillic_purity=cyr_purity,
    )

    head = text.split("\n", 1)[0].rstrip("\r")
    head_preview = head[:80]

    stored_text = text
    text_truncated = False
    if text_limit is not None and text_limit > 0 and len(stored_text) > text_limit:
        stored_text = stored_text[:text_limit]
        text_truncated = True

    return ProbeResult(
        codec=codec,
        display_name=display_name(codec),
        strict_ok=strict_ok,
        error_offset=error_offset,
        error_reason=error_reason,
        text=stored_text,
        decoded_ratio=decoded_ratio,
        anomalies=anomalies,
        counts=counts,
        script_ratio=script_ratio,
        mojibake_hits=mojibake_hits,
        score=score,
        plausibility=plausibility,
        head_preview=head_preview,
        text_truncated=text_truncated,
    )


def probe_all(
    data: bytes,
    codecs: list[str] | None = None,
    *,
    filename: str = "",
    cancel_event=None,
    text_limit: int | None = PROBE_TEXT_LIMIT,
) -> list[ProbeResult]:
    """探测全部候选编码，按评分/合理性降序返回。

    默认只保留每个候选前 ``PROBE_TEXT_LIMIT`` 个字符的解码文本（T-B）：
    1 MiB 输入 × 23 个候选的常驻字符数从约 1849 万降到 460 万以内。
    需要完整文本的调用方可传 ``text_limit=None``。
    """
    candidates = [normalize(c) for c in (codecs or CANDIDATE_ENCODINGS)]
    preference = {codec: idx for idx, codec in enumerate(CANDIDATE_ENCODINGS)}
    sample_limit = 4096 if binary_check(data) else ANALYSIS_SAMPLE_CHARS
    scored: list[tuple[float, float, int, int, str, ProbeResult]] = []
    for idx, codec in enumerate(candidates):
        if cancel_event is not None and cancel_event.is_set():
            break
        result = decode_one(
            data, codec, filename,
            analysis_limit=sample_limit,
            text_limit=text_limit,
        )
        scored.append((
            result.score,
            result.plausibility,
            -len(result.anomalies),
            -preference.get(codec, 1000 + idx),
            codec,
            result,
        ))
    scored.sort(key=lambda t: (t[0], t[1], t[2], t[3], t[4]), reverse=True)
    return [entry[5] for entry in scored]


def cyrillic_ambiguity(results: list[ProbeResult]) -> str | None:
    """KOI8-R 与 CP1251 无法自动区分时返回 UI 提示文案（T-D）。

    两者都是西里尔单字节编码，字符集与词结构特征完全一致；当两种候选都在
    结果前列且评分接近时，只能靠首行预览人工判别。
    """
    if not results:
        return None
    by_codec = {r.codec: r for r in results}
    koi = by_codec.get("koi8-r")
    cp = by_codec.get("cp1251")
    if koi is None or cp is None:
        return None
    top_score = results[0].score
    if min(koi.score, cp.score) < top_score - 5.0:
        return None
    if abs(koi.score - cp.score) > 5.0:
        return None
    return (
        "提示：KOI8-R 与 CP1251 同为西里尔单字节编码，字符集与词结构特征一致，"
        "无法自动区分（当前评分接近）；请对照首行预览人工判别。"
    )
