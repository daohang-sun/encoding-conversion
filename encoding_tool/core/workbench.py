# -*- coding: utf-8 -*-
"""文件名转换工作台状态机（纯逻辑，不依赖 tkinter）。

对应设计稿 v4「文件名转换」及其状态规则：

* 配置（路径 / 源编码 / 目标编码 / 递归）变化且已有扫描结果 → 旧结果标记「已过期」，
  禁用执行，主按钮切换为「重新扫描」；编码未变的往返不标记过期。
* 扫描完成后自动勾选全部可转换项；过滤 / 搜索只影响展示，不丢勾选。
* 执行成功项转为「已处理」并保留执行摘要；执行期失败单独归为「执行失败」（可重试），
  编码类失败「失败」保留「点预览诊断」；冲突项保持「需确认」并支持自动编号避让。
* 从文本诊断带回编码：
    - 已有当前任务（paths 非空）且定位到具体文件 → 单文件源编码覆盖：
      只更新该文件对应的行，其余结果保持可用；若带回编码等于全局源编码则清除覆盖；
    - 尚无来源 → ``seeded``，以该文件作为唯一来源并写入编码，不自动扫描；
    - 不指定文件（独立诊断页「应用到文件名转换」）→ 修改全局源编码，旧结果过期。
"""

from __future__ import annotations

import os
import time
from dataclasses import dataclass
from pathlib import Path

from . import renamer
from .encodings import normalize
from .textio import to_long_path

FILTER_ALL = "all"
FILTER_READY = "ready"
FILTER_CONFLICT = "conflict"
FILTER_FAILED = "failed"

FILTER_ORDER: tuple[str, ...] = (FILTER_ALL, FILTER_READY, FILTER_CONFLICT, FILTER_FAILED)

FAILED_CATEGORIES = ("failed", "exec_failed")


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
    category: str          # ready | conflict | failed | exec_failed | processed
    status_text: str       # 可转换 | 需确认 | 失败 | 执行失败 | 已处理
    detail: str            # 双击查看的完整说明
    item: renamer.ScanItem
    is_dir: bool = False
    override: str | None = None   # 单文件源编码覆盖（来自文本诊断）


def build_rows(
    scan_result: renamer.ScanResult | None,
    plan: renamer.Plan | None,
    processed: set[str],
    exec_failures: dict[str, str],
    exec_skips: dict[str, str] | None = None,
    overrides: dict[str, str] | None = None,
) -> list[Row]:
    """把扫描与执行状态合成为审核表行（顺序：可转换/冲突在前，失败追加在后）。"""
    if scan_result is None:
        return []
    conflict_map: dict[str, renamer.PlannedItem] = {}
    if plan is not None:
        for planned in plan.conflicts:
            conflict_map[_norm_key(planned.old_path)] = planned
    skip_map = exec_skips or {}
    override_map = overrides or {}

    rows: list[Row] = []
    for item in scan_result.items:
        key = _norm_key(item.path)
        override = override_map.get(key)
        common = dict(
            key=key,
            path=item.path,
            name=item.name,
            new_name=item.new_name,
            directory=os.path.dirname(item.path),
            item=item,
            is_dir=item.is_dir,
            override=override,
        )
        if key in exec_failures:
            rows.append(Row(
                category="exec_failed", status_text="执行失败",
                detail=f"执行失败：{exec_failures[key]}", **common,
            ))
        elif _is_processed(item, processed):
            rows.append(Row(
                category="processed", status_text="已处理",
                detail="已重命名（本次会话）", **common,
            ))
        elif key in skip_map:
            rows.append(Row(
                category="conflict", status_text="需确认",
                detail=(
                    f"执行时重新校验发现冲突，已跳过：{skip_map[key]}\n"
                    f"目标路径：{os.path.join(os.path.dirname(item.path), item.new_name or '')}"
                ),
                **common,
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
            detail = "校验通过，等待执行"
            if override:
                detail += f"\n源编码已单独指定为 {override}（来自文本诊断，右键可恢复跟随全局）"
            rows.append(Row(
                category="ready", status_text="可转换", detail=detail, **common,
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
            override=override_map.get(key),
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
        self.overrides: dict[str, str] = {}
        self.stale = False
        self.last_scan_at: float | None = None
        self.last_scan_ms: int | None = None
        self.last_execution: dict | None = None
        self._exec_failures: dict[str, str] = {}
        self._exec_skips: dict[str, str] = {}

    # ── 配置变更 ────────────────────────────────────────────────
    def _mark_stale_if_scanned(self) -> None:
        if self.scan_result is not None:
            self.stale = True
        if self.scan_result is not None or self.paths:
            self.last_execution = None
        self._exec_failures.clear()
        self._exec_skips.clear()

    def _rebuild_rows(self, preserve_selection: bool = True) -> None:
        self.rows = build_rows(
            self.scan_result, self.plan, self.processed,
            self._exec_failures, self._exec_skips, self.overrides,
        )
        if preserve_selection:
            ready = {r.key for r in self.rows if r.category == "ready"}
            self.selected_keys &= ready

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
        self._prune_overrides(keys)
        if not self.paths:
            self.reset_scan()
        else:
            self._mark_stale_if_scanned()
        return True

    def _prune_overrides(self, removed_keys: set[str]) -> None:
        for key in list(self.overrides):
            if key in removed_keys:
                self.overrides.pop(key, None)
                continue
            for removed in removed_keys:
                prefix = removed.rstrip("\\/") + os.sep
                if key.startswith(prefix):
                    self.overrides.pop(key, None)
                    break

    def clear_paths(self) -> bool:
        if not self.paths and self.scan_result is None:
            return False
        self.paths = []
        self.overrides.clear()
        self.reset_scan()
        return True

    def reset_scan(self) -> None:
        """清空扫描结果与勾选（不改变路径、编码、覆盖表与已处理集合）。"""
        self.scan_result = None
        self.plan = None
        self.rows = []
        self.selected_keys = set()
        self.stale = False
        self._exec_failures.clear()
        self._exec_skips.clear()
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
            if self.filter == FILTER_FAILED and row.category not in FAILED_CATEGORIES:
                continue
            if query:
                haystack = f"{row.name}\n{row.new_name or ''}".lower()
                if query not in haystack:
                    continue
            result.append(row)
        return result

    def counts(self) -> dict[str, int]:
        counts = {
            "all": len(self.rows), "ready": 0, "conflict": 0,
            "failed": 0, "exec_failed": 0, "processed": 0,
        }
        for row in self.rows:
            if row.category in counts:
                counts[row.category] += 1
        counts["failed_total"] = counts["failed"] + counts["exec_failed"]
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

    def has_visible_ready(self) -> bool:
        return any(row.category == "ready" for row in self.visible_rows())

    def override_for(self, file_path: str) -> str | None:
        return self.overrides.get(_norm_key(file_path)) if file_path else None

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
        text = f"共 {len(self.rows)} 项"
        unchanged = getattr(self.scan_result, "unchanged", 0)
        if unchanged:
            text += f"（另有 {unchanged} 项无需处理）"
        text += f" · 扫描于 {when}"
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
            return "点击左侧「+」添加文件或文件夹后开始"
        counts = self.counts()
        parts: list[str] = []
        selected = len(self.selected_ready_rows())
        if selected:
            parts.append(f"将重命名 {selected} 项")
        if counts["conflict"]:
            parts.append(f"跳过冲突 {counts['conflict']} 项（右键可自动编号避让）")
        if counts["failed"]:
            parts.append(f"编码失败 {counts['failed']} 项可点「预览」诊断")
        if counts["exec_failed"]:
            parts.append(f"执行失败 {counts['exec_failed']} 项可右键「重试」")
        if counts["processed"]:
            parts.append(f"已处理 {counts['processed']} 项")
        if self.overrides:
            parts.append(f"单文件编码覆盖 {len(self.overrides)} 项")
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
        self._exec_skips.clear()
        self.rows = build_rows(
            result, plan, self.processed,
            self._exec_failures, self._exec_skips, self.overrides,
        )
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
        for old, new in result.success:
            self.processed.add(_norm_key(new))
            old_key = _norm_key(old)
            self._exec_failures.pop(old_key, None)
            self._exec_skips.pop(old_key, None)
        for old, _new, reason in result.failed:
            old_key = _norm_key(old)
            self._exec_skips.pop(old_key, None)
            self._exec_failures[old_key] = reason or "未知原因"
        # 执行前重新预检发现的新冲突保持「需确认」（不再混进编码失败）
        skipped_list: list[tuple[str, str, str]] = []
        for old, new, reason in skipped or []:
            old_key = _norm_key(old)
            self._exec_failures.pop(old_key, None)
            self._exec_skips[old_key] = reason or "未知原因"
            skipped_list.append((old, new, reason or "未知原因"))
        self.last_execution = {
            "success": len(result.success),
            "failed": len(result.failed),
            # 与 skipped 列表保持一致；调用方只传计数（兼容旧接口）时取较大值
            "skipped": max(len(skipped_list), int(skipped_count or 0)),
            "cancelled": bool(result.cancelled),
            "at": time.time(),
            "success_items": list(result.success),
            "failed_items": list(result.failed),
            "skipped_items": skipped_list,
        }
        self.rows = build_rows(
            self.scan_result, self.plan, self.processed,
            self._exec_failures, self._exec_skips, self.overrides,
        )
        ready_keys = {r.key for r in self.rows if r.category == "ready"}
        self.selected_keys = {k for k in self.selected_keys if k in ready_keys}

    def on_undo_done(self, result: renamer.UndoResult) -> set[str]:
        restored_keys: set[str] = set()
        for new_path, old_path in result.restored:
            self.processed.discard(_norm_key(new_path))
            self.processed.discard(_norm_key(old_path))
            new_key = _norm_key(new_path)
            old_key = _norm_key(old_path)
            self._exec_failures.pop(old_key, None)
            self._exec_failures.pop(new_key, None)
            self._exec_skips.pop(old_key, None)
            self._exec_skips.pop(new_key, None)
            restored_keys.add(old_key)
        if result.restored:
            self.last_execution = None
        self.rows = build_rows(
            self.scan_result, self.plan, self.processed,
            self._exec_failures, self._exec_skips, self.overrides,
        )
        valid = {r.key for r in self.rows if r.category == "ready"}
        self.selected_keys |= (restored_keys & valid)
        return restored_keys

    # ── 单文件源编码覆盖与冲突处置 ──────────────────────────────
    def _key_in_task(self, key: str) -> bool:
        """判断规范化路径 key 是否属于当前任务的路径（文件本身或目录之下）。"""
        for raw in self.paths:
            pk = _norm_key(raw)
            if key == pk:
                return True
            prefix = pk.rstrip("\\/") + os.sep
            if key.startswith(prefix):
                return True
        return False

    def apply_returned_encoding(self, codec: str, file_path: str = "") -> str:
        """带回编码：有具体文件时只覆盖该文件的源编码，返回结果状态。

        返回：unchanged | override_set | override_cleared | changed | seeded | out_of_scope
        """
        if not self.paths:
            if file_path:
                self.paths = [file_path]
            self.src = codec
            self.overrides.clear()
            self.reset_scan()
            return "seeded"
        if not file_path:
            if _same_codec(codec, self.src):
                return "unchanged"
            self.src = codec
            self._mark_stale_if_scanned()
            return "changed"
        key = _norm_key(file_path)
        if not self._key_in_task(key):
            # 文件不在当前任务中：不写入永远匹配不到的覆盖项，也不改动任何状态
            return "out_of_scope"
        effective = self.overrides.get(key) or self.src
        if _same_codec(codec, effective):
            return "unchanged"
        if _same_codec(codec, self.src):
            self.overrides.pop(key, None)
            if self.scan_result is not None and not self._apply_override_effect(key, None):
                # 扫描结果里已找不到该项（文件被外部改名/删除）：如实报告未变
                return "unchanged"
            return "override_cleared"
        self.overrides[key] = codec
        if self.scan_result is not None:
            self._apply_override_effect(key, codec)
        return "override_set"

    def clear_override(self, file_path: str) -> bool:
        """清除单文件源编码覆盖，恢复跟随全局源编码。"""
        key = _norm_key(file_path)
        if key not in self.overrides:
            return False
        self.overrides.pop(key, None)
        if self.scan_result is not None:
            self._apply_override_effect(key, None)
        return True

    def retry_exec_failed(self, key: str) -> bool:
        """清除某个执行失败项的失败标记，让它重新回到可执行状态。"""
        if key not in self._exec_failures:
            return False
        self._exec_failures.pop(key, None)
        self.rows = build_rows(
            self.scan_result, self.plan, self.processed,
            self._exec_failures, self._exec_skips, self.overrides,
        )
        if any(r.key == key and r.category == "ready" for r in self.rows):
            self.selected_keys.add(key)
        return True

    def _apply_override_effect(self, key: str, codec: str | None) -> bool:
        """只重算指定文件对应的扫描项，其余行保持不变。"""
        if self.scan_result is None:
            return False
        result = self.scan_result
        src_eff = codec or self.src
        target: renamer.ScanItem | None = None
        from_unchanged = False
        for bucket_name in ("items", "failed", "unchanged_items"):
            bucket = getattr(result, bucket_name, None)
            if not bucket:
                continue
            for idx, item in enumerate(bucket):
                if _norm_key(item.path) == key:
                    target = bucket.pop(idx)
                    from_unchanged = bucket_name == "unchanged_items"
                    break
            if target is not None:
                break
        if target is None:
            return False
        if from_unchanged:
            result.unchanged = max(0, result.unchanged - 1)
        new_name, reason = renamer.convert_name(target.name, src_eff, self.dst)
        if new_name is None:
            target.new_name = None
            target.ok = False
            target.reason = reason
            result.failed.append(target)
        elif new_name == target.name:
            target.new_name = new_name
            target.ok = True
            target.reason = ""
            result.unchanged += 1
            result.unchanged_items.append(target)
        else:
            valid, why = renamer.validate_new_name(new_name)
            if not valid:
                target.new_name = None
                target.ok = False
                target.reason = f"新名字非法: {why}"
                result.failed.append(target)
            else:
                target.new_name = new_name
                target.ok = True
                target.reason = ""
                result.items.append(target)
        depth_key = lambda it: (-len(Path(it.path).parts), it.path)
        result.items.sort(key=depth_key)
        result.failed.sort(key=depth_key)
        try:
            result.unchanged_items.sort(key=depth_key)
        except Exception:
            pass
        self.plan = renamer.plan(result.items)
        self.rows = build_rows(
            result, self.plan, self.processed,
            self._exec_failures, self._exec_skips, self.overrides,
        )
        valid_keys = {r.key for r in self.rows if r.category == "ready"}
        self.selected_keys &= valid_keys
        row = next((r for r in self.rows if r.key == key), None)
        if row is not None and row.category == "ready":
            self.selected_keys.add(key)
        return True

    def resolve_conflict_auto_rename(self, key: str) -> tuple[bool, str]:
        """为冲突行生成一个不冲突的新名字（追加「 (2)」「 (3)」…）。"""
        if self.scan_result is None:
            return False, ""
        row = next((r for r in self.rows if r.key == key), None)
        if row is None or row.category != "conflict":
            return False, ""
        base = row.new_name or row.name
        if not base:
            return False, ""
        directory = row.directory
        stem, ext = os.path.splitext(base)
        if not stem:
            stem, ext = base, ""
        used: set[str] = set()
        for bucket_name in ("items", "failed", "unchanged_items"):
            bucket = getattr(self.scan_result, bucket_name, None) or []
            for item in bucket:
                if _norm_key(item.path) == key or not item.new_name:
                    continue
                used.add(_norm_key(os.path.join(os.path.dirname(item.path), item.new_name)))
        for index in range(2, 1000):
            candidate = f"{stem} ({index}){ext}"
            valid, _why = renamer.validate_new_name(candidate)
            if not valid:
                continue
            if _norm_key(os.path.join(directory, candidate)) in used:
                continue
            try:
                if os.path.lexists(to_long_path(os.path.join(directory, candidate))):
                    continue
            except OSError:
                continue
            row.item.new_name = candidate
            row.item.ok = True
            row.item.reason = ""
            self.plan = renamer.plan(self.scan_result.items)
            self.rows = build_rows(
                self.scan_result, self.plan, self.processed,
                self._exec_failures, self._exec_skips, self.overrides,
            )
            if any(r.key == key and r.category == "ready" for r in self.rows):
                self.selected_keys.add(key)
            return True, candidate
        return False, ""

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
            "overrides": dict(self.overrides),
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
        self.overrides = dict(data.get("overrides") or {})
        self.reset_scan()
        self.stale = bool(data.get("stale", False))

    def restored_selection(self, data: dict) -> set[str]:
        return set(data.get("selected") or set())
