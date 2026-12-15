# -*- coding: utf-8 -*-
"""文件名转换工作台状态机（纯逻辑，不依赖 tkinter）。

对应设计稿 v3「01 · 文件名转换」及其状态规则：

* 配置（路径 / 源编码 / 目标编码 / 递归）变化且已有扫描结果 → 旧结果标记「已过期」，
  禁用执行，主按钮切换为「重新扫描」；编码未变的往返不标记过期。
* 扫描完成后自动勾选全部可转换项；过滤 / 搜索只影响展示，不丢勾选。
* 执行成功项转为「已处理」并保留执行摘要；失败项就地显示原因；撤销后恢复为可转换。
* 从文本诊断带回编码：
    - 编码未变         → ``unchanged``，结果保持可用，不重新扫描；
    - 编码已变         → ``changed``，旧结果过期，保留路径/勾选偏好；
    - 尚无来源         → ``seeded``，以该文件作为唯一来源并写入编码，不自动扫描。
"""

from __future__ import annotations

import os
import time
from dataclasses import dataclass

from . import renamer
from .encodings import normalize

FILTER_ALL = "all"
FILTER_READY = "ready"
FILTER_CONFLICT = "conflict"
FILTER_FAILED = "failed"

FILTER_ORDER: tuple[str, ...] = (FILTER_ALL, FILTER_READY, FILTER_CONFLICT, FILTER_FAILED)


def _norm_key(path: str) -> str:
    try:
        return os.path.normcase(os.path.realpath(os.path.abspath(path)))
    except OSError:
        return os.path.normcase(os.path.abspath(path))


def _target_key(item: renamer.ScanItem) -> str:
    """扫描项转换后的目标路径 key（未转换时退化为原路径 key）。"""
    if item.new_name:
        return _norm_key(os.path.join(os.path.dirname(item.path), item.new_name))
    return _norm_key(item.path)


def _is_processed(item: renamer.ScanItem, processed: set[str]) -> bool:
    """``processed`` 保存成功重命名后的新路径 key，按目标路径判断是否已处理。"""
    return _target_key(item) in processed


def _same_codec(a: str, b: str) -> bool:
    try:
        return normalize(a) == normalize(b)
    except Exception:
        return a == b


@dataclass
class Row:
    """审核表中的一行（由扫描结果 + 执行状态派生）。"""

    key: str
    path: str
    name: str
    new_name: str | None
    directory: str
    category: str          # ready | conflict | failed | processed
    status_text: str       # 可转换 | 需确认 | 失败 | 已处理
    detail: str            # 双击查看的完整说明
    item: renamer.ScanItem
    is_dir: bool = False


def build_rows(
    scan_result: renamer.ScanResult | None,
    plan: renamer.Plan | None,
    processed: set[str],
    exec_failures: dict[str, str],
) -> list[Row]:
    """把扫描与执行状态合成为审核表行（顺序：可转换/冲突在前，失败追加在后）。"""
    if scan_result is None:
        return []
    conflict_map: dict[str, renamer.PlannedItem] = {}
    if plan is not None:
        for planned in plan.conflicts:
            conflict_map[_norm_key(planned.old_path)] = planned

    rows: list[Row] = []
    for item in scan_result.items:
        key = _norm_key(item.path)
        common = dict(
            key=key,
            path=item.path,
            name=item.name,
            new_name=item.new_name,
            directory=os.path.dirname(item.path),
            item=item,
            is_dir=item.is_dir,
        )
        if key in exec_failures:
            rows.append(Row(
                category="failed", status_text="失败",
                detail=exec_failures[key], **common,
            ))
        elif _is_processed(item, processed):
            rows.append(Row(
                category="processed", status_text="已处理",
                detail="已重命名（本次会话）", **common,
            ))
        elif key in conflict_map:
            planned = conflict_map[key]
            rows.append(Row(
                category="conflict", status_text="需确认",
                detail=(
                    f"冲突原因：{planned.conflict_reason}\n"
                    f"目标路径：{planned.new_path}"
                ),
                **common,
            ))
        else:
            rows.append(Row(
                category="ready", status_text="可转换",
                detail="校验通过，等待执行", **common,
            ))
    for item in scan_result.failed:
        key = _norm_key(item.path)
        rows.append(Row(
            key=key,
            path=item.path,
            name=item.name,
            new_name=item.new_name,
            directory=os.path.dirname(item.path),
            category="failed",
            status_text="失败",
            detail=f"无法转换：{item.reason or '未知原因'}",
            item=item,
            is_dir=item.is_dir,
        ))
    return rows


class WorkbenchState:
    """文件名转换页的配置、扫描结果、勾选与过期状态。"""

    def __init__(self) -> None:
        self.paths: list[str] = []
        self.src = "shift_jis"
        self.dst = "gbk"
        self.recursive = True
        self.filter = FILTER_ALL
        self.query = ""

        self.scan_result: renamer.ScanResult | None = None
        self.plan: renamer.Plan | None = None
        self.rows: list[Row] = []
        self.selected_keys: set[str] = set()
        self.processed: set[str] = set()
        self.stale = False
        self.last_scan_at: float | None = None
        self.last_scan_ms: int | None = None
        self.last_execution: dict | None = None
        self._exec_failures: dict[str, str] = {}

    # ── 配置变更 ────────────────────────────────────────────────
    def _mark_stale_if_scanned(self) -> None:
        if self.scan_result is not None:
            self.stale = True
        if self.scan_result is not None or self.paths:
            self.last_execution = None
        self._exec_failures.clear()

    def add_paths(self, paths) -> list[str]:
        """追加来源路径（按规范化路径去重），返回实际新增的路径。"""
        existing = {_norm_key(p) for p in self.paths}
        added: list[str] = []
        for raw in paths or []:
            if not raw or not str(raw).strip():
                continue
            key = _norm_key(raw)
            if key in existing:
                continue
            existing.add(key)
            self.paths.append(raw)
            added.append(raw)
        if added:
            self._mark_stale_if_scanned()
        return added

    def remove_path(self, path: str) -> bool:
        return self.remove_paths([path])

    def remove_paths(self, paths) -> bool:
        keys = {_norm_key(p) for p in (paths or []) if p}
        before = len(self.paths)
        self.paths = [p for p in self.paths if _norm_key(p) not in keys]
        if len(self.paths) == before:
            return False
        if not self.paths:
            self.reset_scan()
        else:
            self._mark_stale_if_scanned()
        return True

    def clear_paths(self) -> bool:
        if not self.paths and self.scan_result is None:
            return False
        self.paths = []
        self.reset_scan()
        return True

    def reset_scan(self) -> None:
        """清空扫描结果与勾选（不改变路径、编码与已处理集合）。"""
        self.scan_result = None
        self.plan = None
        self.rows = []
        self.selected_keys = set()
        self.stale = False
        self._exec_failures.clear()
        self.last_execution = None
        self.last_scan_at = None
        self.last_scan_ms = None

    def set_encoding(self, src: str | None = None, dst: str | None = None) -> bool:
        changed = False
        if src is not None and not _same_codec(src, self.src):
            self.src = src
            changed = True
        if dst is not None and not _same_codec(dst, self.dst):
            self.dst = dst
            changed = True
        if changed:
            self._mark_stale_if_scanned()
        return changed

    def swap_encodings(self) -> bool:
        if _same_codec(self.src, self.dst):
            return False
        self.src, self.dst = self.dst, self.src
        self._mark_stale_if_scanned()
        return True

    def set_recursive(self, recursive: bool) -> bool:
        value = bool(recursive)
        if value == self.recursive:
            return False
        self.recursive = value
        self._mark_stale_if_scanned()
        return True

    # ── 视图状态（不触发过期）───────────────────────────────────
    def set_filter(self, value: str) -> None:
        if value in FILTER_ORDER:
            self.filter = value

    def set_query(self, text: str) -> None:
        self.query = text or ""

    def same_encoding(self) -> bool:
        return _same_codec(self.src, self.dst)

    def can_scan(self) -> bool:
        return bool(self.paths) and not self.same_encoding()

    # ── 展示与计数 ──────────────────────────────────────────────
    def visible_rows(self) -> list[Row]:
        query = self.query.strip().lower()
        result: list[Row] = []
        for row in self.rows:
            if self.filter == FILTER_READY and row.category != "ready":
                continue
            if self.filter == FILTER_CONFLICT and row.category != "conflict":
                continue
            if self.filter == FILTER_FAILED and row.category != "failed":
                continue
            if query:
                haystack = f"{row.name}\n{row.new_name or ''}".lower()
                if query not in haystack:
                    continue
            result.append(row)
        return result

    def counts(self) -> dict[str, int]:
        counts = {"all": len(self.rows), "ready": 0, "conflict": 0, "failed": 0, "processed": 0}
        for row in self.rows:
            if row.category in counts:
                counts[row.category] += 1
        return counts

    def has_selection(self) -> bool:
        return bool(self.selected_keys)

    def selected_ready_rows(self) -> list[Row]:
        return [
            row for row in self.rows
            if row.category == "ready" and row.key in self.selected_keys
        ]

    def has_ready_selection(self) -> bool:
        return bool(self.selected_ready_rows())

    def select_all_ready(self) -> int:
        ready_keys = {row.key for row in self.rows if row.category == "ready"}
        if not ready_keys:
            return 0
        self.selected_keys |= ready_keys
        return len(ready_keys)

    def select_ready_visible(self) -> int:
        ready_keys = {row.key for row in self.visible_rows() if row.category == "ready"}
        if not ready_keys:
            return 0
        self.selected_keys |= ready_keys
        return len(ready_keys)

    def deselect_all(self) -> None:
        self.selected_keys.clear()

    def set_selection(self, keys) -> None:
        self.selected_keys = set(keys or set())

    # ── 状态派生 ────────────────────────────────────────────────
    def state_name(self) -> str:
        if not self.paths:
            return "empty"
        if self.same_encoding():
            return "blocked"
        if self.scan_result is None:
            return "unscanned"
        if self.stale:
            return "stale"
        if not any(row.category == "ready" for row in self.rows):
            return "nothing"
        return "ready"

    def primary_action(self) -> tuple[str, str, bool]:
        """返回 (模式, 主按钮文字, 是否可用)；模式为 scan | execute | blocked。"""
        if self.same_encoding():
            return ("blocked", "重新扫描" if self.scan_result is not None else "扫描预览", False)
        if not self.paths:
            return ("scan", "扫描预览", False)
        if self.stale:
            return ("scan", "重新扫描", True)
        if self.scan_result is None:
            return ("scan", "扫描预览", True)
        if any(row.category == "ready" for row in self.rows):
            return ("execute", "执行重命名", self.has_ready_selection())
        return ("scan", "重新扫描", True)

    def scan_meta_text(self) -> str:
        if self.scan_result is None:
            return "尚未扫描"
        if self.stale:
            return f"共 {len(self.rows)} 项 · 结果已过期（配置已变更）"
        when = time.strftime("%H:%M", time.localtime(self.last_scan_at or time.time()))
        text = f"共 {len(self.rows)} 项 · 扫描于 {when}"
        if self.last_scan_ms is not None:
            text += f" · 耗时 {self.last_scan_ms / 1000:.1f} 秒"
        return text

    def selection_title(self) -> str:
        if self.stale:
            return "扫描结果已过期"
        if self.scan_result is None:
            return "尚未扫描"
        selected = len(self.selected_ready_rows())
        return f"已选择 {selected} 项" if selected else "未选中可转换项"

    def selection_detail(self) -> str:
        if self.stale:
            return "配置已变更，旧结果已过期；请点击「重新扫描」后再执行"
        if self.scan_result is None:
            if self.paths:
                return "点击「扫描预览」开始"
            return "添加路径并设置编码后点击「扫描预览」"
        counts = self.counts()
        parts: list[str] = []
        selected = len(self.selected_ready_rows())
        if selected:
            parts.append(f"将重命名 {selected} 项")
        if counts["conflict"]:
            parts.append(f"跳过冲突 {counts['conflict']} 项")
        if counts["failed"]:
            parts.append(f"失败 {counts['failed']} 项可点「预览」诊断")
        if counts["processed"]:
            parts.append(f"已处理 {counts['processed']} 项")
        if not parts:
            parts.append("没有需要转换的项目")
        return " · ".join(parts)

    # ── 扫描 / 执行 / 撤销 结果 ─────────────────────────────────
    def on_scan_result(
        self,
        result: renamer.ScanResult,
        plan: renamer.Plan,
        elapsed_ms: int | None = None,
        preserve_selection: set[str] | None = None,
    ) -> None:
        self.scan_result = result
        self.plan = plan
        self._exec_failures.clear()
        self.rows = build_rows(result, plan, self.processed, self._exec_failures)
        if preserve_selection is None:
            self.selected_keys = {r.key for r in self.rows if r.category == "ready"}
        else:
            valid = {r.key for r in self.rows}
            self.selected_keys = {k for k in preserve_selection if k in valid}
        self.stale = False
        self.last_execution = None
        self.last_scan_at = time.time()
        self.last_scan_ms = elapsed_ms

    def on_execute_done(
        self,
        result: renamer.ExecutionResult,
        skipped_count: int = 0,
        skipped: list[tuple[str, str, str]] | None = None,
    ) -> None:
        for _old, new in result.success:
            self.processed.add(_norm_key(new))
        self._exec_failures.clear()
        # 执行前重新预检发现的新冲突也要写回行状态，否则表格会继续显示
        # 「可转换」并保持勾选，与状态栏的「跳过 N 项」不一致。
        for old, _new, reason in skipped or []:
            self._exec_failures[_norm_key(old)] = f"执行跳过：{reason or '未知原因'}"
        for old, _new, reason in result.failed:
            self._exec_failures[_norm_key(old)] = f"执行失败：{reason}"
        self.last_execution = {
            "success": len(result.success),
            "failed": len(result.failed),
            "skipped": int(skipped_count),
            "cancelled": bool(result.cancelled),
            "at": time.time(),
        }
        self.rows = build_rows(self.scan_result, self.plan, self.processed, self._exec_failures)
        ready_keys = {r.key for r in self.rows if r.category == "ready"}
        self.selected_keys = {k for k in self.selected_keys if k in ready_keys}

    def on_undo_done(self, result: renamer.UndoResult) -> set[str]:
        restored_keys: set[str] = set()
        for new_path, old_path in result.restored:
            self.processed.discard(_norm_key(new_path))
            self.processed.discard(_norm_key(old_path))
            self._exec_failures.pop(_norm_key(old_path), None)
            restored_keys.add(_norm_key(old_path))
        if result.restored:
            self.last_execution = None
        self.rows = build_rows(self.scan_result, self.plan, self.processed, self._exec_failures)
        valid = {r.key for r in self.rows if r.category == "ready"}
        self.selected_keys |= (restored_keys & valid)
        return restored_keys

    # ── 往返：从文本诊断带回编码 ────────────────────────────────
    def apply_returned_encoding(self, codec: str, file_path: str = "") -> str:
        """带回编码并写回源编码，返回 unchanged | changed | seeded。"""
        if not self.paths:
            if file_path:
                self.paths = [file_path]
            self.src = codec
            self.reset_scan()
            return "seeded"
        if _same_codec(codec, self.src):
            return "unchanged"
        self.src = codec
        self._mark_stale_if_scanned()
        return "changed"

    # ── 导出/恢复（DPI 重建用）──────────────────────────────────
    def export_state(self) -> dict:
        return {
            "paths": list(self.paths),
            "src": self.src,
            "dst": self.dst,
            "recursive": self.recursive,
            "filter": self.filter,
            "query": self.query,
            "had_scan": self.scan_result is not None,
            "selected": set(self.selected_keys),
            "processed": set(self.processed),
            "stale": self.stale,
        }

    def import_state(self, data: dict) -> None:
        self.paths = list(data.get("paths") or [])
        self.src = data.get("src", self.src)
        self.dst = data.get("dst", self.dst)
        self.recursive = bool(data.get("recursive", True))
        self.filter = data.get("filter", FILTER_ALL)
        if self.filter not in FILTER_ORDER:
            self.filter = FILTER_ALL
        self.query = data.get("query", "")
        self.processed = set(data.get("processed") or set())
        self.reset_scan()
        self.stale = bool(data.get("stale", False))

    def restored_selection(self, data: dict) -> set[str]:
        return set(data.get("selected") or set())
