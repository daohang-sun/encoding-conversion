# -*- coding: utf-8 -*-
"""文件名扫描、校验、冲突预检、执行、持久化撤销日志。纯逻辑，线程安全。"""

from __future__ import annotations

import heapq
import json
import os
import tempfile
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path

from .. import config
from .encodings import normalize
from .log import get_logger
from .textio import to_long_path

_log = get_logger("renamer")

_RESERVED_NAMES = {
    "CON", "PRN", "AUX", "NUL",
    *{f"COM{i}" for i in range(1, 10)},
    *{f"LPT{i}" for i in range(1, 10)},
}
_ILLEGAL_CHARS = set('<>:"|?*')
_FILE_ATTRIBUTE_REPARSE_POINT = 0x400


@dataclass
class ScanItem:
    path: str
    name: str
    new_name: str | None
    ok: bool = True
    reason: str = ""
    is_dir: bool = False


@dataclass
class ScanResult:
    items: list[ScanItem] = field(default_factory=list)
    failed: list[ScanItem] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    skipped_dirs: int = 0
    scanned: int = 0
    cancelled: bool = False


@dataclass
class PlannedItem:
    item: ScanItem
    old_path: str
    new_path: str
    conflict_reason: str = ""
    exec_order: int = 0  # 链式重命名依赖顺序；0 表示调用方未指定


@dataclass
class Plan:
    ready: list[PlannedItem] = field(default_factory=list)
    conflicts: list[PlannedItem] = field(default_factory=list)


@dataclass
class ExecutionResult:
    success: list[tuple[str, str]] = field(default_factory=list)
    failed: list[tuple[str, str, str]] = field(default_factory=list)
    cancelled: bool = False


@dataclass
class UndoResult:
    restored: list[tuple[str, str]] = field(default_factory=list)
    failed: list[tuple[str, str, str]] = field(default_factory=list)
    batches_remaining: int = 0
    had_batch: bool = True


def _norm_key(path: str) -> str:
    try:
        return os.path.normcase(os.path.realpath(os.path.abspath(path)))
    except OSError:
        return os.path.normcase(os.path.abspath(path))


def _is_reparse_point(path: str) -> bool:
    try:
        if os.path.islink(path):
            return True
        st = os.stat(path, follow_symlinks=False)
        attrs = getattr(st, "st_file_attributes", 0)
        return bool(attrs & _FILE_ATTRIBUTE_REPARSE_POINT)
    except OSError:
        return False


def convert_name(name: str, src_encoding: str, dst_encoding: str) -> tuple[str | None, str]:
    """按源/目标编码转换单个名称，包含往返校验（B-09）。"""
    src = normalize(src_encoding)
    dst = normalize(dst_encoding)
    if not src or not dst:
        return None, "编码名称无效"
    try:
        raw = name.encode(src)
    except UnicodeEncodeError as exc:
        return None, f"源编码 {src} 无法编码该名称: {exc.reason}"
    except LookupError:
        return None, f"未知源编码: {src}"
    try:
        new_name = raw.decode(dst)
    except UnicodeDecodeError as exc:
        return None, f"目标编码 {dst} 无法解码转换结果: {exc.reason}"
    except LookupError:
        return None, f"未知目标编码: {dst}"
    # 往返校验
    try:
        back = new_name.encode(dst).decode(src)
    except (UnicodeError, LookupError) as exc:
        return None, f"往返校验失败: {exc}"
    if back != name:
        # 源编码下存在"同字节异字符"（如 cp932 的 ¢ / ￠、Shift_JIS 的 ¥ / \），
        # 转换结果无法可靠还原，按不可转换处理。
        return None, (
            f"往返校验失败: 源编码 {src} 对该名称不可逆"
            f"（{name!r} 还原为 {back!r}），转换结果不可靠"
        )
    return new_name, ""


def validate_new_name(new_name: str) -> tuple[bool, str]:
    """校验新文件名合法性（B-10）。返回 (ok, reason)。"""
    if not isinstance(new_name, str) or new_name == "":
        return False, "新名称为空"
    if new_name in (".", ".."):
        return False, "非法名称"
    if len(new_name) > config.MAX_NAME_LENGTH:
        return False, f"名称超过 {config.MAX_NAME_LENGTH} 个字符"
    if "/" in new_name or "\\" in new_name:
        return False, "名称包含路径分隔符"
    drive, _rest = os.path.splitdrive(new_name)
    if drive or os.path.isabs(new_name):
        return False, "名称包含盘符或绝对路径"
    if any(ord(ch) < 32 for ch in new_name):
        return False, "名称包含控制字符"
    bad = sorted({ch for ch in new_name if ch in _ILLEGAL_CHARS})
    if bad:
        return False, f"名称包含非法字符: {''.join(bad)}"
    if new_name.endswith(" ") or new_name.endswith("."):
        return False, "名称结尾不能是空格或点"
    base = new_name.split(".", 1)[0].strip().upper()
    if base in _RESERVED_NAMES:
        return False, f"使用了 Windows 保留设备名: {base}"
    return True, ""


def _process_name(full_path: str, name: str, is_dir: bool, src: str, dst: str,
                  result: ScanResult, seen: set[str]) -> None:
    key = _norm_key(full_path)
    if key in seen:
        return
    seen.add(key)
    result.scanned += 1
    if not name:
        return
    new_name, reason = convert_name(name, src, dst)
    if new_name is None:
        result.failed.append(ScanItem(
            path=full_path, name=name, new_name=None, ok=False,
            reason=reason, is_dir=is_dir,
        ))
        return
    if new_name == name:
        return
    valid, why = validate_new_name(new_name)
    if not valid:
        result.failed.append(ScanItem(
            path=full_path, name=name, new_name=None, ok=False,
            reason=f"新名字非法: {why}", is_dir=is_dir,
        ))
        return
    result.items.append(ScanItem(
        path=full_path, name=name, new_name=new_name, ok=True,
        reason="", is_dir=is_dir,
    ))


def scan(
    paths: list[str],
    recursive: bool,
    src_encoding: str,
    dst_encoding: str,
    *,
    progress_cb=None,
    cancel_event=None,
) -> ScanResult:
    """扫描路径并按编码收集可转换项、失败项与警告。编码在开始时快照（B-09）。"""
    src = normalize(src_encoding)
    dst = normalize(dst_encoding)
    result = ScanResult()
    seen: set[str] = set()
    seen_input: set[str] = set()

    def _cancelled() -> bool:
        return cancel_event is not None and cancel_event.is_set()

    def _progress(path: str) -> None:
        if progress_cb is not None:
            try:
                progress_cb(result.scanned, path)
            except Exception:
                pass

    input_paths: list[str] = []
    for raw in paths:
        if _cancelled():
            result.cancelled = True
            break
        if not raw:
            continue
        key = _norm_key(raw)
        if key in seen_input:
            continue
        seen_input.add(key)
        input_paths.append(raw)

    for path in input_paths:
        if _cancelled():
            result.cancelled = True
            break
        if not os.path.exists(path):
            result.warnings.append(f"路径不存在: {path}")
            _log.warning("扫描时路径不存在: %s", path)
            continue
        if os.path.isfile(path):
            _process_name(path, os.path.basename(path), False, src, dst, result, seen)
            _progress(path)
            continue
        if not os.path.isdir(path):
            result.warnings.append(f"不支持的路径类型: {path}")
            continue
        if _is_reparse_point(path):
            # 输入本身是符号链接/重解析点：不跟随
            continue

        root_name = os.path.basename(os.path.normpath(path))
        if root_name and root_name not in (".", ".."):
            _process_name(path, root_name, True, src, dst, result, seen)
        _progress(path)
        if not recursive:
            continue

        def onerror(err: OSError) -> None:
            result.skipped_dirs += 1
            target = getattr(err, "filename", None) or path
            msg = f"无法访问目录: {target} ({getattr(err, 'strerror', None) or err})"
            result.warnings.append(msg)
            _log.warning(msg)

        for root_dir, dirs, files in os.walk(
            path, topdown=True, onerror=onerror, followlinks=False
        ):
            if _cancelled():
                result.cancelled = True
                break
            kept_dirs: list[str] = []
            for d in dirs:
                full = os.path.join(root_dir, d)
                if _is_reparse_point(full):
                    continue
                kept_dirs.append(d)
                _process_name(full, d, True, src, dst, result, seen)
            dirs[:] = kept_dirs
            for f in files:
                if _cancelled():
                    result.cancelled = True
                    break
                full = os.path.join(root_dir, f)
                if _is_reparse_point(full):
                    continue
                _process_name(full, f, False, src, dst, result, seen)
                _progress(full)
            if result.cancelled:
                break
            _progress(root_dir)
        if result.cancelled:
            break

    def _depth_key(item: ScanItem):
        return (-len(Path(item.path).parts), item.path)

    result.items.sort(key=_depth_key)
    result.failed.sort(key=_depth_key)
    _log.info(
        "扫描完成：可转换 %d 项，失败 %d 项，警告 %d 条，跳过目录 %d 个%s",
        len(result.items), len(result.failed), len(result.warnings),
        result.skipped_dirs, "（已取消）" if result.cancelled else "",
    )
    return result


def plan(items: list[ScanItem]) -> Plan:
    """校验与冲突预检，返回 ready（默认执行）与 conflicts（默认排除）。

    目标若正好是本批次中另一项的源，视为「虚拟空位」：先把占用者改名，
    当前项再落位即可。依赖关系按拓扑序写入 ``PlannedItem.exec_order``，
    循环（如 A↔B 交换）仍标记为冲突，因为直接执行会覆盖/失败。
    """
    result = Plan()
    candidates: list[PlannedItem] = []

    for item in items:
        if not item.ok or not item.new_name:
            result.conflicts.append(PlannedItem(
                item=item,
                old_path=item.path,
                new_path=item.path,
                conflict_reason=item.reason or "无效项目",
            ))
            continue
        valid, why = validate_new_name(item.new_name)
        if not valid:
            result.conflicts.append(PlannedItem(
                item=item,
                old_path=item.path,
                new_path=os.path.join(os.path.dirname(item.path), item.new_name),
                conflict_reason=why,
            ))
            continue
        old_path = item.path
        new_path = os.path.join(os.path.dirname(old_path), item.new_name)
        if item.name != item.new_name and os.path.normcase(item.name) == os.path.normcase(item.new_name):
            result.conflicts.append(PlannedItem(
                item=item,
                old_path=old_path,
                new_path=new_path,
                conflict_reason="仅大小写不同（Windows 大小写不敏感）",
            ))
            continue
        candidates.append(PlannedItem(item=item, old_path=old_path, new_path=new_path))

    # 批内目标重名检测
    target_map: dict[str, list[PlannedItem]] = {}
    for planned in candidates:
        target_map.setdefault(_norm_key(planned.new_path), []).append(planned)
    duplicated: set[int] = set()
    for group in target_map.values():
        if len(group) > 1:
            for planned in group:
                planned.conflict_reason = "批内多个源转换为同一目标"
                duplicated.add(id(planned))
                result.conflicts.append(planned)

    active = [p for p in candidates if id(p) not in duplicated]
    by_old: dict[str, PlannedItem] = {}
    duplicate_old: set[int] = set()
    for planned in active:
        key = _norm_key(planned.old_path)
        if key in by_old:
            duplicate_old.add(id(planned))
            duplicate_old.add(id(by_old[key]))
        else:
            by_old[key] = planned
    for planned in active:
        if id(planned) in duplicate_old:
            planned.conflict_reason = "同一源文件在批次中重复出现"
            result.conflicts.append(planned)
    active = [p for p in active if id(p) not in duplicate_old]

    # 依赖图：edge = 目标路径对应源 → 当前项（前者必须先执行）
    deps: dict[int, set[int]] = {}
    dependents: dict[int, set[int]] = {}
    for planned in active:
        pred = by_old.get(_norm_key(planned.new_path))
        if pred is not None and id(pred) != id(planned):
            deps.setdefault(id(planned), set()).add(id(pred))
            dependents.setdefault(id(pred), set()).add(id(planned))

    # 迭代式 DFS 检测循环，避免超大批量时递归溢出
    colors: dict[int, int] = {}
    cycle_ids: set[int] = set()
    for start in (id(p) for p in active):
        if colors.get(start, 0):
            continue
        colors[start] = 1
        path = [start]
        stack = [(start, iter(deps.get(start, ())))]
        while stack:
            oid, children = stack[-1]
            try:
                nxt = next(children)
            except StopIteration:
                colors[oid] = 2
                stack.pop()
                path.pop()
                continue
            state = colors.get(nxt, 0)
            if state == 0:
                colors[nxt] = 1
                path.append(nxt)
                stack.append((nxt, iter(deps.get(nxt, ()))))
            elif state == 1 and nxt in path:
                cycle_ids.update(path[path.index(nxt):])

    for planned in active:
        if id(planned) in cycle_ids:
            planned.conflict_reason = "检测到循环重命名（需要临时中转文件）"
            result.conflicts.append(planned)

    # 外部占用 + 冲突传播：若占用者本批次无法改名，当前项也不能落位
    changed = True
    while changed:
        changed = False
        for planned in active:
            oid = id(planned)
            if oid in cycle_ids:
                continue
            pred = by_old.get(_norm_key(planned.new_path))
            if pred is None:
                if os.path.lexists(to_long_path(planned.new_path)):
                    planned.conflict_reason = "目标文件已存在"
                    cycle_ids.add(oid)
                    result.conflicts.append(planned)
                    changed = True
            elif id(pred) in cycle_ids:
                planned.conflict_reason = "目标文件被本批次中的冲突项占用"
                cycle_ids.add(oid)
                result.conflicts.append(planned)
                changed = True

    # 拓扑排序，同层沿用「子目录优先、路径升序」的既有规则
    by_id = {id(p): p for p in active}
    ready_ids = {id(p) for p in active if id(p) not in cycle_ids}
    indegree = {
        oid: sum(1 for dep in deps.get(oid, ()) if dep in ready_ids)
        for oid in ready_ids
    }

    def _heap_key(oid: int) -> tuple[int, str, int]:
        p = by_id[oid]
        return (-len(Path(p.old_path).parts), p.old_path, oid)

    heap = [_heap_key(oid) for oid, degree in indegree.items() if degree == 0]
    heapq.heapify(heap)
    ordered: list[PlannedItem] = []
    while heap:
        _depth, _path, oid = heapq.heappop(heap)
        planned = by_id[oid]
        planned.exec_order = len(ordered) + 1
        ordered.append(planned)
        for child in dependents.get(oid, ()):
            if child not in indegree:
                continue
            indegree[child] -= 1
            if indegree[child] == 0:
                heapq.heappush(heap, _heap_key(child))

    for oid in ready_ids:
        if oid not in {id(p) for p in ordered}:
            by_id[oid].conflict_reason = "无法确定重命名依赖顺序"
            result.conflicts.append(by_id[oid])

    result.ready = ordered
    result.conflicts.sort(key=lambda p: (-len(Path(p.old_path).parts), p.old_path))
    return result


# ── 撤销日志（JSONL 持久化）────────────────────────────────────
def _journal_file(journal_path: str | os.PathLike | None) -> Path:
    return Path(journal_path) if journal_path is not None else config.get_journal_path()


def _read_journal(path: Path) -> list[dict]:
    if not path.exists():
        return []
    entries: list[dict] = []
    try:
        with path.open("r", encoding="utf-8", errors="replace") as fh:
            for line in fh:
                line = line.strip()
                if not line:
                    continue
                try:
                    obj = json.loads(line)
                except (ValueError, TypeError):
                    _log.warning("跳过损坏的撤销日志行")
                    continue
                if isinstance(obj, dict) and isinstance(obj.get("batch"), list):
                    entries.append(obj)
    except OSError as exc:
        _log.warning("读取撤销日志失败: %s", exc)
    return entries


def _write_journal(path: Path, entries: list[dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    lines = [json.dumps(entry, ensure_ascii=False) for entry in entries]
    data = ("\n".join(lines) + ("\n" if lines else "")).encode("utf-8")
    fd, tmp_path = tempfile.mkstemp(prefix=".journal_", suffix=".tmp", dir=str(path.parent))
    try:
        with os.fdopen(fd, "wb") as fh:
            fh.write(data)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp_path, str(path))
    except Exception:
        try:
            os.unlink(tmp_path)
        except OSError:
            pass
        raise


def append_journal(batch: list[tuple[str, str]],
                   journal_path: str | os.PathLike | None = None) -> None:
    """追加一批成功重命名记录，超出上限裁剪旧批次（B-19）。"""
    if not batch:
        return
    path = _journal_file(journal_path)
    entries = _read_journal(path)
    entries.append({
        "ts": datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds"),
        "batch": [[old, new] for old, new in batch],
    })
    if len(entries) > config.MAX_JOURNAL_BATCHES:
        entries = entries[-config.MAX_JOURNAL_BATCHES:]
    _write_journal(path, entries)


def load_journal(journal_path: str | os.PathLike | None = None) -> list[dict]:
    return _read_journal(_journal_file(journal_path))


def _last_batch(path: Path) -> tuple[list[dict], list[tuple[str, str]]] | None:
    """读取最后一批记录但不删除，返回 (全部条目, 最后一批)。"""
    entries = _read_journal(path)
    if not entries:
        return None
    last = entries[-1]
    batch: list[tuple[str, str]] = []
    for pair in last.get("batch", []):
        if isinstance(pair, (list, tuple)) and len(pair) == 2:
            batch.append((str(pair[0]), str(pair[1])))
    return entries, batch


def _upsert_execution_entry(
    path: Path,
    token: str,
    batch: list[tuple[str, str]],
    *,
    finished: bool,
) -> None:
    """写入/更新执行中的撤销日志条目（T-A 增量落盘）。

    同一批重命名使用 token 标识：第一次落盘时追加一条带 ``partial`` 与
    ``token`` 的条目，后续增量落盘与最终收尾都原地更新同一条，避免把一次
    执行拆成多个可撤销批次。进程被强杀时，文件中会留下最后一次增量落盘的
    已完成项，重启后仍可撤销。
    """
    entries = _read_journal(path)
    entry: dict = {
        "ts": datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds"),
        "batch": [[old, new] for old, new in batch],
    }
    if not finished:
        entry["token"] = token
        entry["partial"] = True
    idx = None
    for i in range(len(entries) - 1, -1, -1):
        if entries[i].get("token") == token:
            idx = i
            break
    if idx is None:
        entries.append(entry)
    else:
        entries[idx] = entry
    if len(entries) > config.MAX_JOURNAL_BATCHES:
        entries = entries[-config.MAX_JOURNAL_BATCHES:]
    _write_journal(path, entries)


def execute(
    plan_obj: Plan,
    *,
    progress_cb=None,
    cancel_event=None,
    journal_path: str | os.PathLike | None = None,
) -> ExecutionResult:
    """执行计划中 ready 项（子先父后），成功后写入撤销日志。

    每成功 ``JOURNAL_FLUSH_INTERVAL`` 项增量落盘一次，全部结束后再写一次
    最终记录（T-A）。这样进程在重命名中途被强杀，已完成的部分仍可撤销。
    """
    result = ExecutionResult()
    ready = list(plan_obj.ready)
    if any(getattr(p, "exec_order", 0) for p in ready):
        # plan() 已为链式重命名计算依赖顺序；同层仍按子目录优先。
        ready.sort(key=lambda p: (p.exec_order, -len(Path(p.old_path).parts), p.old_path))
    else:
        ready.sort(key=lambda p: (-len(Path(p.old_path).parts), p.old_path))
    total = len(ready)
    batch: list[tuple[str, str]] = []
    journal = _journal_file(journal_path)
    token = f"{os.getpid()}-{time.time_ns()}"
    interval = max(1, int(config.JOURNAL_FLUSH_INTERVAL))

    def _flush(finished: bool) -> None:
        try:
            _upsert_execution_entry(journal, token, batch, finished=finished)
        except Exception as exc:
            _log.error("写入撤销日志失败: %s", exc)

    for idx, planned in enumerate(ready):
        if cancel_event is not None and cancel_event.is_set():
            result.cancelled = True
            break
        old_path, new_path = planned.old_path, planned.new_path
        try:
            os.rename(to_long_path(old_path), to_long_path(new_path))
            batch.append((old_path, new_path))
            result.success.append((old_path, new_path))
            _log.info("重命名成功: %s -> %s", old_path, new_path)
            if len(batch) % interval == 0:
                _flush(finished=False)
        except Exception as exc:
            reason = str(exc)
            result.failed.append((old_path, new_path, reason))
            _log.error("重命名失败: %s -> %s (%s)", old_path, new_path, reason)
        if progress_cb is not None:
            try:
                progress_cb(idx + 1, total, old_path)
            except Exception:
                pass
    if batch:
        _flush(finished=True)
    return result


def undo_last(
    *,
    journal_path: str | os.PathLike | None = None,
    progress_cb=None,
) -> UndoResult:
    """撤销最近一批重命名（保持 reversed 顺序：先父后子），逐项预检。

    日志条目在撤销动作完成之后才移除：若中途崩溃或被取消，记录仍然保留，
    用户可以重新发起撤销（已恢复的项会安全地报告"目标不存在"）。
    """
    path = _journal_file(journal_path)
    loaded = _last_batch(path)
    if loaded is None:
        return UndoResult(had_batch=False, batches_remaining=0)
    entries, batch = loaded
    result = UndoResult(had_batch=True)
    total = len(batch)
    for idx, (old_path, new_path) in enumerate(reversed(batch)):
        old_long = to_long_path(old_path)
        new_long = to_long_path(new_path)
        if not os.path.lexists(new_long):
            reason = "目标不存在（可能已被外部移动或修改）"
            result.failed.append((old_path, new_path, reason))
            _log.error("撤销失败: %s -> %s (%s)", new_path, old_path, reason)
        elif os.path.lexists(old_long) and os.path.normcase(old_path) != os.path.normcase(new_path):
            reason = "原名已存在，无法恢复"
            result.failed.append((old_path, new_path, reason))
            _log.error("撤销失败: %s -> %s (%s)", new_path, old_path, reason)
        else:
            try:
                os.rename(new_long, old_long)
                result.restored.append((new_path, old_path))
                _log.info("撤销成功: %s -> %s", new_path, old_path)
            except Exception as exc:
                reason = str(exc)
                result.failed.append((old_path, new_path, reason))
                _log.error("撤销失败: %s -> %s (%s)", new_path, old_path, reason)
        if progress_cb is not None:
            try:
                progress_cb(idx + 1, total, new_path)
            except Exception:
                pass

    remaining = entries[:-1]
    try:
        _write_journal(path, remaining)
    except Exception as exc:
        _log.error("更新撤销日志失败，本批记录仍保留: %s", exc)
        remaining = entries
    result.batches_remaining = len(remaining)
    return result
