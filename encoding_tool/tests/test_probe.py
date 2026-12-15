# -*- coding: utf-8 -*-
"""probe 模块单元测试（T-12 / T-13）。"""

from __future__ import annotations

import unittest

from encoding_tool.core import probe
from encoding_tool.tests import fixtures


class TestScan(unittest.TestCase):
    def test_replacement_anomaly(self):
        anomalies = probe.scan("abc\ufffddef")
        self.assertEqual(len(anomalies), 1)
        a = anomalies[0]
        self.assertEqual(a.kind, "replacement")
        self.assertEqual((a.start, a.end, a.line), (3, 4, 1))
        self.assertEqual(a.severity, 3)
        self.assertEqual(a.sample, "\ufffd")

    def test_unassigned_detected_in_large_text(self):
        """回归：早期大文本分支漏检未分配码位，同一内容在阈值两侧结果不一致。"""
        small = probe.scan("abc\u0378def")
        big = probe.scan("x" * 25000 + "\u0378" + "y" * 100)
        self.assertEqual([a.kind for a in small], ["unassigned"])
        self.assertEqual([a.kind for a in big], ["unassigned"])
        self.assertEqual(big[0].start, 25000)

    def test_adjacent_runs_not_merged_across_newline(self):
        anomalies = probe.scan("\x01\n\x01")
        self.assertEqual(len(anomalies), 2)
        self.assertEqual([(a.start, a.end, a.line) for a in anomalies], [(0, 1, 1), (2, 3, 2)])

    def test_control_anomaly_excludes_tab_newline_cr(self):
        anomalies = probe.scan("a\tb\nc\r\x01\x02")
        self.assertEqual([a.kind for a in anomalies], ["control"])
        self.assertEqual(anomalies[0].start, 6)
        self.assertEqual(anomalies[0].end, 8)
        self.assertEqual(anomalies[0].line, 2)

    def test_c1_pua_invisible_unassigned(self):
        text = "a\x85b\ue000c\u200bd\u0378e"
        kinds = [a.kind for a in probe.scan(text)]
        self.assertIn("c1", kinds)
        self.assertIn("pua", kinds)
        self.assertIn("invisible", kinds)
        self.assertIn("unassigned", kinds)

    def test_surrogate_anomaly(self):
        anomalies = probe.scan("a\ud800b")
        self.assertTrue(any(a.kind == "surrogate" for a in anomalies))

    def test_mojibake_kunjinkao(self):
        text = "这是锟斤拷乱码"
        anomalies = probe.scan(text)
        mojis = [a for a in anomalies if a.kind == "mojibake"]
        self.assertEqual(len(mojis), 1)
        self.assertEqual(mojis[0].sample, "锟斤拷")
        self.assertIn("锟斤拷", probe.find_mojibake(text))

    def test_mojibake_patterns(self):
        for pattern in ["Ã©", "Ã¨", "â€™", "ï¿½", "锘", "烫烫烫", "屯屯屯", "???"]:
            self.assertIn(pattern, probe.find_mojibake(f"x{pattern}y"), pattern)

    def test_utf8_as_latin1_mojibake(self):
        text = fixtures.utf8_as_latin1_text()
        hits = probe.find_mojibake(text)
        self.assertIn("Ã©", hits)
        self.assertIn("utf8-as-latin1", hits)

    def test_anomaly_sample_max_40(self):
        anomalies = probe.scan("\x01" * 100)
        self.assertEqual(len(anomalies[0].sample), 40)


class TestDecodeOne(unittest.TestCase):
    def test_utf8_sample(self):
        res = probe.decode_one(fixtures.utf8_cn(), "utf-8")
        self.assertTrue(res.strict_ok)
        self.assertEqual(res.text, "中文测试 hello")
        self.assertEqual(res.counts["replacement"], 0)
        self.assertEqual(res.anomalies, [])
        self.assertEqual(res.error_offset, None)
        self.assertEqual(res.head_preview, "中文测试 hello")

    def test_utf8_bom_sample(self):
        res = probe.decode_one(fixtures.utf8_bom(), "utf-8-sig")
        self.assertTrue(res.strict_ok)
        self.assertEqual(res.text, "中文测试 hello")
        self.assertEqual(res.codec, "utf-8-sig")

    def test_utf16le_sample(self):
        res = probe.decode_one(fixtures.utf16le(), "utf-16-le")
        self.assertTrue(res.strict_ok)
        self.assertEqual(res.text, "hello")
        res_auto = probe.decode_one(fixtures.utf16le(), "utf-16")
        self.assertTrue(res_auto.strict_ok)
        self.assertEqual(res_auto.text, "hello")

    def test_gbk_sample(self):
        res = probe.decode_one(fixtures.gbk_cn(), "gbk")
        self.assertTrue(res.strict_ok)
        self.assertEqual(res.text, "中文测试")
        self.assertEqual(probe.decode_one(fixtures.gbk_cn(), "utf-8").strict_ok, False)

    def test_sjis_sample(self):
        res = probe.decode_one(fixtures.sjis_jp(), "shift_jis")
        self.assertTrue(res.strict_ok)
        self.assertEqual(res.text, "日本語テスト")
        self.assertGreater(res.script_ratio["kana"], 0.05)

    def test_eucjp_sample(self):
        res = probe.decode_one(fixtures.eucjp_jp(), "euc-jp")
        self.assertTrue(res.strict_ok)
        self.assertEqual(res.text, "日本語テスト")

    def test_broken_utf8_sample(self):
        res = probe.decode_one(fixtures.broken_utf8(), "utf-8")
        self.assertFalse(res.strict_ok)
        self.assertIsNotNone(res.error_offset)
        self.assertIsNotNone(res.error_reason)
        self.assertGreater(res.counts["replacement"], 0)
        self.assertGreater(res.decoded_ratio, 0.5)
        self.assertGreater(len(res.anomalies), 0)

    def test_binary_sample(self):
        data = fixtures.binary_blob()
        self.assertTrue(probe.binary_check(data))
        res = probe.decode_one(data, "utf-8")
        self.assertFalse(res.strict_ok)
        self.assertGreater(res.counts["replacement"] + res.counts["control"], 0)

    def test_empty_sample(self):
        res = probe.decode_one(b"", "utf-8")
        self.assertTrue(res.strict_ok)
        self.assertEqual(res.text, "")
        self.assertEqual(res.head_preview, "")

    def test_latin1_never_fails(self):
        data = fixtures.binary_blob()
        res = probe.decode_one(data, "latin-1")
        self.assertTrue(res.strict_ok)
        self.assertEqual(len(res.text), len(data))


class TestScoring(unittest.TestCase):
    def _base(self, **overrides):
        kwargs = dict(
            strict_ok=True,
            counts={"replacement": 0, "control": 0, "c1": 0, "pua": 0,
                    "unassigned": 0, "invisible": 0},
            text_len=100,
            script_ratio={"han": 1.0, "kana": 0.0, "hangul": 0.0,
                          "latin": 0.0, "ascii": 0.0, "other": 0.0},
            mojibake_hits=[],
            is_source=False,
            ascii_ratio=0.0,
            has_bom=False,
            decoded_ratio=1.0,
        )
        kwargs.update(overrides)
        return kwargs

    def test_strict_fail_penalty(self):
        ok = probe.compute_score("utf-8", **self._base(strict_ok=True))
        bad = probe.compute_score("utf-8", **self._base(strict_ok=False, decoded_ratio=0.0))
        self.assertAlmostEqual(ok - bad, 40.0)

    def test_replacement_penalty_capped(self):
        s = probe.compute_score("utf-8", **self._base(counts={**self._base()["counts"], "replacement": 10}))
        self.assertAlmostEqual(s, 90.0)
        s2 = probe.compute_score("utf-8", **self._base(counts={**self._base()["counts"], "replacement": 100}))
        self.assertAlmostEqual(s2, 60.0)

    def test_control_c1_pua_unassigned_invisible_penalties(self):
        base = self._base(text_len=100)
        base_score = probe.compute_score("utf-8", **base)
        self.assertAlmostEqual(base_score, 100.0)
        s_control = probe.compute_score("utf-8", **self._base(
            counts={**base["counts"], "control": 10}))
        self.assertAlmostEqual(base_score - s_control, 10.0)
        s_c1 = probe.compute_score("utf-8", **self._base(
            counts={**base["counts"], "c1": 5}))
        self.assertAlmostEqual(base_score - s_c1, 5.0)
        s_pua = probe.compute_score("utf-8", **self._base(
            counts={**base["counts"], "pua": 10}))
        self.assertAlmostEqual(base_score - s_pua, 10.0)
        s_un = probe.compute_score("utf-8", **self._base(
            counts={**base["counts"], "unassigned": 10}))
        self.assertAlmostEqual(base_score - s_un, 10.0)
        s_inv = probe.compute_score("utf-8", **self._base(
            counts={**base["counts"], "invisible": 1}))
        self.assertAlmostEqual(base_score - s_inv, 10.0)

    def test_mojibake_penalty(self):
        s = probe.compute_score("utf-8", **self._base(mojibake_hits=["锟斤拷"]))
        self.assertAlmostEqual(s, 85.0)
        s2 = probe.compute_score("utf-8", **self._base(mojibake_hits=["a", "b", "c"]))
        self.assertAlmostEqual(s2, 75.0)

    def test_expected_script_bonus_and_penalty(self):
        han = probe.compute_score("gbk", **self._base(script_ratio={
            "han": 0.5, "kana": 0, "hangul": 0, "latin": 0, "ascii": 0, "other": 0}))
        self.assertAlmostEqual(min(100.0, han), 100.0)
        no_han = probe.compute_score("gbk", **self._base(script_ratio={
            "han": 0.0, "kana": 1.0, "hangul": 0, "latin": 0, "ascii": 0, "other": 0}))
        self.assertAlmostEqual(no_han, 85.0)

    def test_latin1_downgrade(self):
        s = probe.compute_score("latin-1", **self._base(script_ratio={
            "han": 0, "kana": 0, "hangul": 0, "latin": 1.0, "ascii": 0, "other": 0}))
        self.assertAlmostEqual(s, 90.0)  # +10 语种命中，-20 latin-1 降权
        s_cp = probe.compute_score("cp1252", **self._base(script_ratio={
            "han": 0, "kana": 0, "hangul": 0, "latin": 1.0, "ascii": 0, "other": 0}))
        self.assertGreater(s_cp, s)

    def test_cp437_downgrade(self):
        s_latin = probe.compute_score("latin-1", **self._base(script_ratio={
            "han": 0, "kana": 0, "hangul": 0, "latin": 0.0, "ascii": 0, "other": 1.0}))
        s_cp = probe.compute_score("cp437", **self._base(script_ratio={
            "han": 0, "kana": 0, "hangul": 0, "latin": 0.0, "ascii": 0, "other": 1.0}))
        self.assertAlmostEqual(s_latin, s_cp)
        self.assertLess(s_latin, 100.0)

    def test_source_file_bonus(self):
        s = probe.compute_score("utf-8", **self._base(is_source=True, ascii_ratio=0.5))
        self.assertAlmostEqual(s, 100.0)
        s_low = probe.compute_score("ascii", **self._base(is_source=True, ascii_ratio=0.2,
                                                          script_ratio=exp_scripts_zero()))
        self.assertLess(s_low, 100.0)

    def test_utf8_sig_no_bom_penalty(self):
        s = probe.compute_score("utf-8-sig", **self._base(has_bom=False))
        self.assertAlmostEqual(s, 85.0)
        s_bom = probe.compute_score("utf-8-sig", **self._base(has_bom=True))
        self.assertAlmostEqual(s_bom, 100.0)

    def test_truncated_utf8_tail_gets_full_bonus(self):
        """错误落在数据尾部（真截断）时补偿足额，错误在中段时补偿受限。"""
        kw = self._base(strict_ok=False, decoded_ratio=0.82)
        tail = probe.compute_score("utf-8", **kw, error_at_tail=True)
        mid = probe.compute_score("utf-8", **kw, error_at_tail=False)
        self.assertAlmostEqual(tail, 100.0)          # 100 - 40 + min(55, 70*0.82)
        self.assertAlmostEqual(mid, 100.0 - 40.0 + 15.0)  # 补偿上限 15

    def test_cyrillic_word_structure_penalty(self):
        """西里尔编码解出无空格文本（多为 CJK 字节误读）应被扣分。"""
        base = self._base(script_ratio={
            "han": 0, "kana": 0, "hangul": 0, "cyrillic": 1.0,
            "latin": 0, "ascii": 0, "other": 0})
        ok = probe.compute_score("koi8-r", **base, word_struct_ratio=0.19)
        bad = probe.compute_score("koi8-r", **base, word_struct_ratio=0.0)
        self.assertAlmostEqual(ok, 100.0)   # 100 + 10 语种命中，被上限钳到 100
        self.assertAlmostEqual(bad, 75.0)   # 再扣 35 词结构惩罚
        # 非西里尔编码不受词结构影响
        self.assertAlmostEqual(
            probe.compute_score("gbk", **self._base(), word_struct_ratio=0.0), 100.0)

    def test_low_plausibility_penalty(self):
        """常见字符占比过低（典型误读）应扣分，默认值不影响既有行为。"""
        kw = self._base()
        # utf-8 无预期文字种类，不带语种加分，基准就是 100
        self.assertAlmostEqual(probe.compute_score("utf-8", **kw), 100.0)
        low = probe.compute_score("utf-8", **kw, plausibility=0.23)
        self.assertAlmostEqual(low, 100.0 - min(20.0, 60.0 * 0.27))
        self.assertLess(low, 90.0)

    def test_expected_script_cyrillic(self):
        from encoding_tool.core import encodings
        self.assertEqual(encodings.expected_scripts("koi8-r"), {"cyrillic"})
        self.assertEqual(encodings.expected_scripts("cp1251"), {"cyrillic"})


class TestScriptAndPlausibility(unittest.TestCase):
    def test_cyrillic_bucket(self):
        ratios = probe.compute_script_ratio("Привет")
        self.assertAlmostEqual(ratios["cyrillic"], 1.0)
        self.assertAlmostEqual(ratios["other"], 0.0)

    def test_common_char_ratio_is_codec_aware(self):
        ru = "Привет мир, это тест."
        self.assertGreater(probe.common_char_ratio(ru, "koi8-r"), 0.9)
        # 同一段俄文在非西里尔编码下不应计入西里尔常见字母
        self.assertLess(probe.common_char_ratio(ru, "gbk"), 0.5)

    def test_word_struct_ratio(self):
        self.assertGreater(probe.word_struct_ratio("a b, c."), 0.3)
        self.assertEqual(probe.word_struct_ratio("中文测试"), 0.0)


def exp_scripts_zero():
    return {"han": 0, "kana": 0, "hangul": 0, "latin": 0, "ascii": 0, "other": 0}


class TestProbeAll(unittest.TestCase):
    def _top(self, data, filename=""):
        return probe.probe_all(data, filename=filename)

    def test_utf8_cn_top(self):
        results = self._top(fixtures.utf8_cn(), "sample.txt")
        self.assertEqual(results[0].codec, "utf-8")
        latin = next(r for r in results if r.codec == "latin-1")
        self.assertLess(latin.score, results[0].score)

    def test_utf8_bom_top(self):
        results = self._top(fixtures.utf8_bom(), "sample.txt")
        self.assertEqual(results[0].codec, "utf-8-sig")

    def test_utf16le_top(self):
        results = self._top(fixtures.utf16le(), "sample.txt")
        self.assertEqual(results[0].codec, "utf-16-le")
        self.assertTrue(results[0].strict_ok)

    def test_gbk_top(self):
        results = self._top(fixtures.gbk_cn(), "sample.txt")
        self.assertIn(results[0].codec, ("gbk", "gb18030"))
        self.assertTrue(results[0].strict_ok)

    def test_sjis_top(self):
        results = self._top(fixtures.sjis_jp(), "sample.txt")
        self.assertIn(results[0].codec, ("shift_jis", "cp932"))

    def test_eucjp_top(self):
        results = self._top(fixtures.eucjp_jp(), "sample.txt")
        self.assertEqual(results[0].codec, "euc-jp")

    def test_big5_top(self):
        results = self._top(fixtures.big5_tw(), "sample.txt")
        self.assertIn(results[0].codec, ("big5", "big5hkscs"))

    def test_euckr_top(self):
        results = self._top(fixtures.euckr_kr(), "sample.txt")
        self.assertIn(results[0].codec, ("euc-kr", "cp949"))

    def test_broken_utf8_top(self):
        results = self._top(fixtures.broken_utf8(), "sample.txt")
        self.assertEqual(results[0].codec, "utf-8")
        self.assertFalse(results[0].strict_ok)

    def test_gbk_as_utf8_top(self):
        results = self._top(fixtures.gbk_as_utf8(), "sample.txt")
        self.assertIn(results[0].codec, ("gbk", "gb18030"))

    def test_mojibake_hit_on_utf8_as_latin1(self):
        data = fixtures.utf8_as_latin1()
        results = self._top(data, "sample.txt")
        utf8_res = next(r for r in results if r.codec == "utf-8")
        self.assertIn("Ã©", utf8_res.mojibake_hits)
        self.assertLess(utf8_res.score, 100.0)

    def test_mojibake_kunjinkao_hit(self):
        results = self._top(fixtures.mojibake_kunjinkao(), "sample.txt")
        utf8_res = next(r for r in results if r.codec == "utf-8")
        self.assertIn("锟斤拷", utf8_res.mojibake_hits)
        self.assertGreater(utf8_res.counts["mojibake"], 0)

    def test_binary_flagged(self):
        data = fixtures.binary_blob()
        self.assertTrue(probe.binary_check(data))
        results = self._top(data, "blob.bin")
        self.assertGreaterEqual(len(results), 15)

    def test_empty_all(self):
        results = self._top(fixtures.empty(), "empty.txt")
        self.assertGreaterEqual(len(results), 15)
        for res in results:
            self.assertEqual(res.text, "")

    def test_candidate_count_and_sorted(self):
        results = self._top(fixtures.utf8_cn(), "x.py")
        self.assertGreaterEqual(len(results), 15)
        scores = [r.score for r in results]
        self.assertEqual(scores, sorted(scores, reverse=True))

    def test_cancel(self):
        import threading
        ev = threading.Event()
        ev.set()
        results = probe.probe_all(fixtures.utf8_cn(), cancel_event=ev)
        self.assertEqual(results, [])

    # ── 评分准确性回归（早期实现会把正确编码排到后面）──────────────
    def test_russian_koi8r_ranks_cyrillic_first(self):
        data = fixtures.russian_koi8r()
        results = self._top(data, "ru.txt")
        self.assertIn(results[0].codec, ("koi8-r", "cp1251"))
        # 误读成拉丁系的 cp1252 不应再排到正确编码前面
        cp1252 = next(r for r in results if r.codec == "cp1252")
        self.assertLess(cp1252.score, results[0].score)

    def test_cyrillic_misread_of_gbk_does_not_win(self):
        """GBK 中文被 cp1251/koi8-r 误读成"伪西里尔"，不能排在 GBK 前面。"""
        results = self._top(fixtures.gbk_cn(), "cn.txt")
        self.assertIn(results[0].codec, ("gbk", "gb18030", "gb2312"))
        for codec in ("cp1251", "koi8-r"):
            res = next(r for r in results if r.codec == codec)
            self.assertLess(res.score, results[0].score)

    def test_mid_file_utf8_error_not_scored_full(self):
        """小文件里 UTF-8 错误出现在中段时不应拿到足额截断补偿。"""
        data = "Bonjour le monde, c'est un fichier de test très agréable.\n".encode("cp1252")
        results = self._top(data, "fr.txt")
        utf8 = next(r for r in results if r.codec == "utf-8")
        self.assertFalse(utf8.strict_ok)
        self.assertLess(utf8.score, 100.0)
        self.assertEqual(results[0].codec, "cp1252")

    def test_text_limit_truncates_probe_results(self):
        """T-B：probe_all 默认截断候选文本以控制内存，显式路径可关闭截断。"""
        from encoding_tool import config
        data = ("中文测试 hello world\n" * 12000).encode("utf-8")
        self.assertGreater(len(data), 200_000)
        results = probe.probe_all(data, filename="big.txt")
        total_chars = sum(len(r.text) for r in results)
        self.assertLessEqual(total_chars, len(results) * config.PROBE_TEXT_LIMIT)
        self.assertLessEqual(total_chars, 5_000_000)
        utf8 = next(r for r in results if r.codec == "utf-8")
        self.assertLessEqual(len(utf8.text), config.PROBE_TEXT_LIMIT)
        self.assertTrue(utf8.text_truncated)

        full = probe.decode_one(data, "utf-8", filename="big.txt")
        self.assertFalse(full.text_truncated)
        self.assertEqual(len(full.text), len(data.decode("utf-8")))
        limited = probe.decode_one(data, "utf-8", text_limit=100)
        self.assertTrue(limited.text_truncated)
        self.assertEqual(len(limited.text), 100)
        no_limit = probe.probe_all(data, text_limit=None)
        self.assertFalse(next(r for r in no_limit if r.codec == "utf-8").text_truncated)

    def test_cyrillic_ambiguity_hint(self):
        """T-D：KOI8-R 与 CP1251 评分接近时给出明确 UI 提示。"""
        results = probe.probe_all(fixtures.russian_koi8r(), filename="ru.txt")
        msg = probe.cyrillic_ambiguity(results)
        self.assertIsNotNone(msg)
        self.assertIn("KOI8-R", msg)
        self.assertIn("CP1251", msg)
        cn_results = probe.probe_all(fixtures.gbk_cn(), filename="cn.txt")
        self.assertIsNone(probe.cyrillic_ambiguity(cn_results))


if __name__ == "__main__":
    unittest.main()
