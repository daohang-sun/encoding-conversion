//! 主窗口：应用状态、顶栏、侧栏、右侧栏、运行日志、状态栏、Toast 与快捷键。

use std::path::Path;
use std::time::Duration;

use gpui::prelude::*;
use gpui::{
    AnyElement, App, Bounds, BoxShadow, Context, Div, ExternalPaths, FocusHandle,
    Focusable as _, KeyBinding, MouseButton, Render, Rgba, ScrollHandle, SharedString, TitlebarOptions,
    Window, WindowBounds, WindowControlArea, WindowOptions, actions, div, px, size,
};
use gpui_platform::application;

use super::theme::*;
use super::widgets::{self, BtnKind};
use super::{dialogs::DialogState, menu::MenuState};
use crate::core::probe::ProbeResult;
use crate::core::workbench::WorkbenchState;
use crate::text_input::{TextInput, TextInputEvent};

actions!(
    app,
    [
        OpenFile,
        SwitchRename,
        SwitchPreview,
        ToggleLog,
        Quit,
        About,
        Refresh,
        Escape,
        ConfirmDialog,
        CancelDialog,
        MenuFile,
        MenuTools,
        MenuHelp,
        UndoLast,
        SelectAllReady,
        DeselectAll,
        SaveAs,
        FocusSearch,
        ExecutePrimary,
        SwitchBatch,
        GotoLine
    ]
);

pub fn bind_app_keys(cx: &mut App) {
    let not_input = Some("!TextInput");
    cx.bind_keys([
        KeyBinding::new("ctrl-o", OpenFile, None),
        KeyBinding::new("ctrl-1", SwitchRename, None),
        KeyBinding::new("ctrl-2", SwitchPreview, None),
        KeyBinding::new("ctrl-l", ToggleLog, None),
        KeyBinding::new("ctrl-q", Quit, None),
        KeyBinding::new("f1", About, None),
        KeyBinding::new("f5", Refresh, None),
        KeyBinding::new("escape", Escape, None),
        KeyBinding::new("alt-f", MenuFile, None),
        KeyBinding::new("alt-t", MenuTools, None),
        KeyBinding::new("alt-h", MenuHelp, None),
        KeyBinding::new("enter", ConfirmDialog, Some("Dialog")),
        KeyBinding::new("escape", CancelDialog, Some("Dialog")),
        // ---- 新增快捷键（输入框聚焦时让位给文本编辑动作）
        KeyBinding::new("ctrl-z", UndoLast, not_input),
        KeyBinding::new("ctrl-a", SelectAllReady, not_input),
        KeyBinding::new("ctrl-d", DeselectAll, not_input),
        KeyBinding::new("ctrl-s", SaveAs, not_input),
        KeyBinding::new("ctrl-f", FocusSearch, not_input),
        KeyBinding::new("enter", ExecutePrimary, Some("!TextInput && !Dialog")),
        KeyBinding::new("ctrl-3", SwitchBatch, None),
        KeyBinding::new("ctrl-g", GotoLine, not_input),
    ]);
}

#[derive(Clone, Copy, PartialEq, Eq, Debug)]
pub enum StatusKind {
    Idle,
    Busy,
    Warning,
    Error,
    Success,
}

#[derive(Clone, Copy, PartialEq, Eq, Debug)]
pub enum Page {
    Rename,
    Preview,
    BatchText,
}

/// 目录监控条目（支持多目录、暂停、忽略列表）。
pub struct MonDir {
    pub dir: String,
    pub seen: std::collections::HashSet<String>,
    pub paused: bool,
    pub ignore: Vec<String>,
}

pub struct PendingScan {
    pub slot: std::sync::Arc<
        std::sync::Mutex<
            Option<(crate::core::renamer::ScanResult, crate::core::renamer::Plan, u64)>,
        >,
    >,
}

pub struct PendingProbe {
    pub slot: std::sync::Arc<
        std::sync::Mutex<Option<Result<(Vec<ProbeResult>, u64, f64), String>>>,
    >,
    pub prefer: String,
}

#[derive(Clone, Copy, PartialEq, Eq, Debug)]
pub enum BusyKind {
    Scan,
    Execute,
    Undo,
    Probe,
    Save,
    FullText,
    Copy,
    Batch,
}

#[derive(Clone, Copy, PartialEq, Eq, Debug)]
pub enum ToastAction {
    Undo,
}

#[derive(Clone, Debug)]
pub struct Toast {
    pub text: String,
    pub kind: StatusKind,
    pub action_label: Option<&'static str>,
    pub action: Option<ToastAction>,
    pub seq: u64,
}

/// 文本诊断页状态。
pub struct PreviewState {
    pub path: Option<String>,
    pub file_name: String,
    pub file_meta: String,
    pub file_size: u64,
    pub results: Vec<ProbeResult>,
    pub selected_codec: String,
    pub filter: usize, // 0 全部 1 仅严格成功 2 仅异常>0
    pub filter_open: bool,
    pub delivered: bool,
    pub return_context: Option<(String, String)>, // (source, codec)
    pub full_text: Option<String>,
    pub full_codec: Option<String>,
    pub editable: bool,
    pub jump_line: Option<usize>,
    pub anomaly_index: usize,
    pub truncated_render: bool,
    pub lines_count: usize,
    pub rendered_chars: usize,
    /// 自动检测到的文本乱码修复建议（基于当前选中编码解码出的文本）
    pub fix: Option<crate::core::autofix::TextFix>,
    /// 是否正在预览修复后的文本（尚未保存）
    pub fix_preview: bool,
    /// 修复前后并排对比模式
    pub fix_compare: bool,
    // ---- 页内查找 / 跳转（文本诊断页）
    pub find_query: String,
    /// (行号, 行内起始字符偏移, 长度)
    pub find_matches: Vec<(usize, usize, usize)>,
    pub find_index: usize,
    pub find_open: bool,
}

impl PreviewState {
    pub fn new() -> Self {
        Self {
            path: None,
            file_name: String::new(),
            file_meta: String::new(),
            file_size: 0,
            results: Vec::new(),
            selected_codec: String::new(),
            filter: 0,
            filter_open: false,
            delivered: false,
            return_context: None,
            full_text: None,
            full_codec: None,
            editable: false,
            jump_line: None,
            anomaly_index: 0,
            truncated_render: false,
            lines_count: 0,
            rendered_chars: 0,
            fix: None,
            fix_preview: false,
            fix_compare: false,
            find_query: String::new(),
            find_matches: Vec::new(),
            find_index: 0,
            find_open: false,
        }
    }

    pub fn selected_result(&self) -> Option<&ProbeResult> {
        self.results.iter().find(|r| r.codec == self.selected_codec)
    }
}

pub struct AppView {
    pub wb: WorkbenchState,
    pub page: Page,
    // ---- 文件名转换页
    pub schemes: Vec<crate::core::schemes::Scheme>,
    pub manual_encoding: bool,
    pub warnings_open: bool,
    pub rename_scroll: ScrollHandle,
    pub scheme_scroll: ScrollHandle,
    // ---- 文本诊断页
    pub pv: PreviewState,
    pub pv_scroll: ScrollHandle,
    pub pv_cand_scroll: ScrollHandle,
    // ---- 窗口外观
    pub log_visible: bool,
    pub log_text: String,
    pub log_scroll: ScrollHandle,
    pub rail_hidden: bool,
    pub rail_manual: bool,
    pub add_menu_open: bool,
    pub recent: Vec<String>,
    pub search_input: gpui::Entity<TextInput>,
    pub aux_input: gpui::Entity<TextInput>,
    pub focus_handle: FocusHandle,
    pub dialog_focus: FocusHandle,
    // ---- 状态
    pub status_text: String,
    pub status_kind: StatusKind,
    pub status_meta: String,
    pub busy: Option<BusyKind>,
    pub toast: Option<Toast>,
    pub toast_seq: u64,
    pub menu: Option<MenuState>,
    pub dialog: Option<DialogState>,
    pub window_width: f32,
    pub window_height: f32,
    pub open_select: Option<u8>,
    pub save_ctx: Option<super::dialogs::SaveCtx>,
    pub pending_overwrite: Option<super::dialogs::SaveDialog>,
    pub menu_row: Option<String>,
    pub dialog_focused: bool,
    /// 上一帧是否显示着模态对话框（用于关闭后把焦点交还主窗口）
    pub dialog_prev_open: bool,
    pub focus_aux_next: bool,
    pub undo_available: bool,
    // ---- 目录监控（自动检测新增 / 改名的乱码文件名，支持多目录）
    pub monitor_dirs: Vec<MonDir>,
    pub monitor_paused: bool,
    pub tray: Option<crate::tray::Tray>,
    pub tray_checked: bool,
    // ---- 后台任务 / 进度动画
    pub busy_anim: f32,
    pub busy_spin: bool,
    pub pending_scan: Option<PendingScan>,
    pub pending_probe: Option<PendingProbe>,
    // ---- 批量文本修复页
    pub bt: super::batch_page::BatchState,
    // ---- 预演报告文本（供导出）
    pub last_preview_report: Option<String>,
    // ---- 方案规则 / 最近方案
    pub recent_schemes: Vec<(String, String)>,
    pub rules: Vec<crate::core::rules::SchemeRule>,
    // 调试自动化（仅当环境变量 ET_AUTO 设置时启用；用于功能走查与截图）
    pub auto_steps: Vec<(u64, String)>,
    pub auto_start: Option<std::time::Instant>,
    pub auto_idx: usize,
    pub auto_timer: bool,
}

impl AppView {
    pub fn new(cx: &mut Context<Self>) -> Self {
        let search_input = cx.new(|cx| {
            let mut t = TextInput::new("", false, cx);
            t.text_size = F_SMALL;
            t.line_height = 18.0;
            t
        });
        cx.subscribe(&search_input, |this, input, ev: &TextInputEvent, cx| {
            if matches!(ev, TextInputEvent::Changed) {
                let text = input.read(cx).content.to_string();
                this.on_search_changed(&text, cx);
            }
        })
        .detach();
        let aux_input = cx.new(|cx| {
            let mut t = TextInput::new("", false, cx);
            t.text_size = F_SMALL;
            t.line_height = 18.0;
            t
        });
        cx.subscribe(&aux_input, |this, input, ev: &TextInputEvent, cx| {
            if matches!(ev, TextInputEvent::Enter) {
                this.on_aux_enter(cx);
            } else {
                let text = input.read(cx).content.to_string();
                this.on_aux_changed(&text, cx);
            }
        })
        .detach();

        let recent = crate::core::recent::load_recent(None);
        let rules_data = crate::core::rules::load();
        let status_text = "就绪 — 拖入文件或文件夹，或点击左侧「+」添加来源".to_string();
        Self {
            wb: WorkbenchState::new(),
            page: Page::Rename,
            schemes: Vec::new(),
            manual_encoding: false,
            warnings_open: false,
            rename_scroll: ScrollHandle::new(),
            scheme_scroll: ScrollHandle::new(),
            pv: PreviewState::new(),
            pv_scroll: ScrollHandle::new(),
            pv_cand_scroll: ScrollHandle::new(),
            log_visible: false,
            log_text: String::new(),
            log_scroll: ScrollHandle::new(),
            rail_hidden: false,
            rail_manual: false,
            add_menu_open: false,
            recent,
            search_input,
            aux_input,
            focus_handle: cx.focus_handle(),
            dialog_focus: cx.focus_handle(),
            status_text,
            status_kind: StatusKind::Idle,
            status_meta: String::new(),
            busy: None,
            toast: None,
            toast_seq: 0,
            menu: None,
            dialog: None,
            window_width: 1080.0,
            window_height: 640.0,
            open_select: None,
            save_ctx: None,
            pending_overwrite: None,
            menu_row: None,
            dialog_focused: false,
            dialog_prev_open: false,
            focus_aux_next: false,
            undo_available: crate::core::renamer::has_undoable_batch(None),
            monitor_dirs: Vec::new(),
            monitor_paused: false,
            tray: None,
            tray_checked: false,
            busy_anim: 0.0,
            busy_spin: false,
            pending_scan: None,
            pending_probe: None,
            bt: super::batch_page::BatchState::new(),
            last_preview_report: None,
            recent_schemes: rules_data.recent.clone(),
            rules: rules_data.rules.clone(),
            auto_steps: parse_auto_script(),
            auto_start: None,
            auto_idx: 0,
            auto_timer: false,
        }
    }

    // ------------------------------------------------------------------ 基础状态

    pub fn is_busy(&self) -> bool {
        self.busy.is_some()
    }

    pub fn set_status(&mut self, text: impl Into<String>, kind: StatusKind) {
        self.status_text = text.into();
        self.status_kind = kind;
    }

    pub fn set_ok(&mut self, text: impl Into<String>) {
        self.set_status(text, StatusKind::Idle);
    }

    pub fn set_warn(&mut self, text: impl Into<String>) {
        self.set_status(text, StatusKind::Warning);
    }

    pub fn refresh_status_meta(&mut self) {
        self.status_meta = match self.page {
            Page::Rename => self.rename_status_meta(),
            Page::Preview => self.preview_status_meta(),
            Page::BatchText => self.batch_meta(),
        };
    }

    pub fn log_info(&mut self, msg: &str) {
        crate::core::log::info("ui", msg);
        self.reload_log_if_visible();
    }

    pub fn log_warn(&mut self, msg: &str) {
        crate::core::log::warning("ui", msg);
        self.reload_log_if_visible();
    }

    pub fn log_error(&mut self, msg: &str) {
        crate::core::log::error("ui", msg);
        self.reload_log_if_visible();
    }

    pub fn reload_log_if_visible(&mut self) {
        if self.log_visible {
            self.log_text = crate::core::log::read_tail(300, None);
        }
    }

    pub fn show_toast(
        &mut self,
        cx: &mut Context<Self>,
        text: impl Into<String>,
        kind: StatusKind,
        action_label: Option<&'static str>,
        duration_ms: u64,
    ) {
        self.toast_seq += 1;
        let seq = self.toast_seq;
        self.toast = Some(Toast {
            text: text.into(),
            kind,
            action_label,
            action: if action_label.is_some() { Some(ToastAction::Undo) } else { None },
            seq,
        });
        cx.spawn(async move |this, cx| {
            cx.background_executor().timer(Duration::from_millis(duration_ms)).await;
            let _ = this.update(cx, |this, cx| {
                if this.toast_seq == seq {
                    this.toast = None;
                    cx.notify();
                }
            });
        })
        .detach();
        cx.notify();
    }

    pub fn dismiss_toast(&mut self, cx: &mut Context<Self>) {
        self.toast = None;
        self.toast_seq += 1;
        cx.notify();
    }

    pub fn refresh_recent(&mut self) {
        self.recent = crate::core::recent::load_recent(None);
    }

    pub fn close_menu(&mut self) {
        self.menu = None;
        self.menu_row = None;
        self.pv.filter_open = false;
    }

    // ------------------------------------------------------------------ 动作（快捷键）

    fn on_open_file(&mut self, _: &OpenFile, _window: &mut Window, cx: &mut Context<Self>) {
        self.shortcut_open_file(cx);
    }

    fn on_switch_rename(&mut self, _: &SwitchRename, _window: &mut Window, cx: &mut Context<Self>) {
        self.switch_page(Page::Rename, cx);
    }

    fn on_switch_preview(&mut self, _: &SwitchPreview, _window: &mut Window, cx: &mut Context<Self>) {
        self.switch_page(Page::Preview, cx);
    }

    fn on_toggle_log(&mut self, _: &ToggleLog, _window: &mut Window, cx: &mut Context<Self>) {
        self.toggle_log(cx);
    }

    fn on_quit(&mut self, _: &Quit, _window: &mut Window, cx: &mut Context<Self>) {
        self.quit_app(cx);
    }

    fn on_about(&mut self, _: &About, window: &mut Window, cx: &mut Context<Self>) {
        self.show_about(window, cx);
    }

    fn on_refresh(&mut self, _: &Refresh, _window: &mut Window, cx: &mut Context<Self>) {
        self.refresh_current(cx);
    }

    fn on_escape(&mut self, _: &Escape, _window: &mut Window, cx: &mut Context<Self>) {
        self.handle_escape(cx);
    }

    fn on_menu_file(&mut self, _: &MenuFile, _window: &mut Window, cx: &mut Context<Self>) {
        self.open_menu_bar(0, cx);
    }

    fn on_menu_tools(&mut self, _: &MenuTools, _window: &mut Window, cx: &mut Context<Self>) {
        self.open_menu_bar(1, cx);
    }

    fn on_menu_help(&mut self, _: &MenuHelp, _window: &mut Window, cx: &mut Context<Self>) {
        self.open_menu_bar(2, cx);
    }

    /// 当前焦点是否在文本框（搜索框 / 对话框路径框）内。
    pub fn input_focused(&self, window: &Window, cx: &App) -> bool {
        let search = self.search_input.read(cx).focus_handle(cx);
        if search.is_focused(window) {
            return true;
        }
        let aux = self.aux_input.read(cx).focus_handle(cx);
        aux.is_focused(window)
    }

    fn on_undo_last(&mut self, _: &UndoLast, window: &mut Window, cx: &mut Context<Self>) {
        if self.dialog.is_some() || self.input_focused(window, cx) {
            return;
        }
        if self.menu.is_some() {
            self.close_menu();
        }
        match self.page {
            Page::Rename => self.rename_undo_last(cx),
            Page::Preview => {
                if self.pv.fix_preview {
                    self.preview_toggle_fix_preview(cx);
                } else {
                    self.set_warn("没有可撤销的操作");
                    cx.notify();
                }
            }
            Page::BatchText => {
                self.batch_rollback_last(cx);
            }
        }
    }

    fn on_select_all_ready(&mut self, _: &SelectAllReady, window: &mut Window, cx: &mut Context<Self>) {
        if self.dialog.is_some() || self.input_focused(window, cx) {
            return;
        }
        if self.page == Page::Rename {
            self.rename_select_all(cx);
        }
    }

    fn on_deselect_all(&mut self, _: &DeselectAll, window: &mut Window, cx: &mut Context<Self>) {
        if self.dialog.is_some() || self.input_focused(window, cx) {
            return;
        }
        if self.page == Page::Rename {
            self.rename_deselect_all(cx);
        }
    }

    fn on_save_as(&mut self, _: &SaveAs, window: &mut Window, cx: &mut Context<Self>) {
        if self.dialog.is_some() || self.input_focused(window, cx) {
            return;
        }
        if self.page == Page::Preview {
            self.preview_save_as(window, cx);
        }
    }

    fn on_focus_search(&mut self, _: &FocusSearch, window: &mut Window, cx: &mut Context<Self>) {
        if self.dialog.is_some() {
            return;
        }
        if self.page != Page::Rename {
            return;
        }
        self.close_menu();
        let handle = self.search_input.read(cx).focus_handle(cx);
        window.focus(&handle, cx);
        cx.notify();
    }

    fn on_switch_batch(&mut self, _: &SwitchBatch, _window: &mut Window, cx: &mut Context<Self>) {
        self.switch_page(Page::BatchText, cx);
    }

    fn on_goto_line(&mut self, _: &GotoLine, window: &mut Window, cx: &mut Context<Self>) {
        if self.dialog.is_some() {
            return;
        }
        match self.page {
            Page::Preview => {
                self.preview_find_focus(window, cx);
            }
            Page::Rename => {
                self.on_focus_search(&FocusSearch, window, cx);
            }
            Page::BatchText => {}
        }
    }

    fn on_execute_primary(&mut self, _: &ExecutePrimary, window: &mut Window, cx: &mut Context<Self>) {
        if self.dialog.is_some() || self.input_focused(window, cx) {
            return;
        }
        if self.page == Page::Rename {
            self.rename_primary_action(cx);
        }
    }

    pub fn on_confirm_dialog(&mut self, _: &ConfirmDialog, window: &mut Window, cx: &mut Context<Self>) {
        self.dialog_confirm(window, cx);
    }

    pub fn on_cancel_dialog(&mut self, _: &CancelDialog, window: &mut Window, cx: &mut Context<Self>) {
        self.dialog_cancel(window, cx);
    }

    pub fn toggle_log(&mut self, cx: &mut Context<Self>) {
        self.log_visible = !self.log_visible;
        if self.log_visible {
            self.log_text = crate::core::log::read_tail(300, None);
        }
        cx.notify();
    }

    pub fn switch_page(&mut self, page: Page, cx: &mut Context<Self>) {
        if self.page == page {
            return;
        }
        self.page = page;
        self.close_menu();
        self.add_menu_open = false;
        match page {
            Page::Preview => {
                self.pv.find_query.clear();
                self.pv.find_matches.clear();
                self.pv.find_index = 0;
                self.pv.find_open = false;
                self.search_input.update(cx, |i, cx| {
                    i.set_placeholder("查找 / :行号 跳转", cx);
                    i.clear(cx);
                });
            }
            Page::Rename => {
                self.search_input.update(cx, |i, cx| {
                    i.set_placeholder("", cx);
                    i.clear(cx);
                });
                self.wb.set_query("");
            }
            Page::BatchText => {}
        }
        self.refresh_status_meta();
        cx.notify();
    }

    pub fn quit_app(&mut self, cx: &mut Context<Self>) {
        crate::core::log::info("app", "应用关闭");
        cx.quit();
    }

    pub fn handle_escape(&mut self, cx: &mut Context<Self>) {
        if self.dialog.is_some() {
            self.dialog_cancel_silent(cx);
            return;
        }
        if self.menu.is_some() {
            self.close_menu();
            cx.notify();
            return;
        }
        if self.pv.filter_open {
            self.pv.filter_open = false;
            cx.notify();
            return;
        }
        if self.add_menu_open {
            self.add_menu_open = false;
            cx.notify();
            return;
        }
        if self.is_busy() {
            self.cancel_current_job(cx);
        }
    }

    pub fn cancel_current_job(&mut self, cx: &mut Context<Self>) {
        if self.is_busy() {
            let was_scan = self.busy == Some(BusyKind::Scan);
            let was_probe = self.busy == Some(BusyKind::Probe);
            self.busy = None;
            self.pending_scan = None;
            self.pending_probe = None;
            if was_scan {
                self.set_warn("扫描已取消（结果已丢弃）");
            } else if was_probe {
                self.set_warn("探测已取消，已回到初始状态");
                self.pv.results.clear();
                self.pv.selected_codec.clear();
                self.pv.fix = None;
                self.pv.fix_preview = false;
            } else {
                self.set_warn("已取消当前任务");
            }
            cx.notify();
        }
    }

    /// 忙碌进度条动画：每隔 80ms 推进一次（0→1 循环），直到不再忙碌。
    pub fn ensure_busy_spin(&mut self, cx: &mut Context<Self>) {
        if self.busy_spin {
            return;
        }
        self.busy_spin = true;
        self.busy_anim = 0.0;
        cx.spawn(async move |this, cx| {
            loop {
                cx.background_executor().timer(Duration::from_millis(80)).await;
                let more = this
                    .update(cx, |this, cx| {
                        if !this.is_busy() {
                            this.busy_spin = false;
                            return false;
                        }
                        this.busy_anim = (this.busy_anim + 0.055) % 1.0;
                        cx.notify();
                        true
                    })
                    .unwrap_or(false);
                if !more {
                    break;
                }
            }
        })
        .detach();
    }

    /// 初始化系统托盘图标（首次渲染时）并处理「最小化到托盘」。
    pub fn ensure_tray(&mut self, window: &mut Window) {
        if !self.tray_checked {
            self.tray_checked = true;
            if let Some(hwnd) = crate::tray::window_hwnd(window) {
                self.tray = crate::tray::Tray::new(hwnd);
            }
        }
        if let Some(tray) = &self.tray {
            if tray.main_minimized() {
                tray.hide_to_tray();
            }
        }
    }

    pub fn refresh_current(&mut self, cx: &mut Context<Self>) {
        match self.page {
            Page::Rename => {
                if self.is_busy() {
                    return;
                }
                self.refresh_schemes();
                cx.notify();
            }
            Page::Preview => self.preview_reprobe(cx),
            Page::BatchText => {
                self.batch_detect(cx);
            }
        }
    }

    pub fn open_menu_bar(&mut self, which: u8, cx: &mut Context<Self>) {
        self.close_menu();
        let x = match which {
            0 => 4.0,
            1 => 82.0,
            _ => 160.0,
        };
        self.menu = Some(MenuState {
            kind: super::menu::MenuKind::Bar(which),
            x,
            y: TOPBAR_H + 4.0,
            row_key: None,
        });
        self.add_menu_open = false;
        cx.notify();
    }

    pub fn shortcut_open_file(&mut self, cx: &mut Context<Self>) {
        self.close_menu();
        match self.page {
            Page::Preview => self.preview_open_dialog(cx),
            Page::Rename => self.rename_pick_files(cx),
            Page::BatchText => self.batch_add_files(cx),
        }
    }

    /// 拖入路径分发：单文件 → 文本诊断；否则 → 文件名转换。
    pub fn on_drop_paths(&mut self, paths: Vec<String>, cx: &mut Context<Self>) {
        if paths.is_empty() {
            return;
        }
        if paths.len() == 1 && Path::new(&paths[0]).is_file() {
            self.page = Page::Preview;
            self.add_menu_open = false;
            self.close_menu();
            self.preview_start_probe(&paths[0], None, None, None, cx);
            self.show_toast(cx, "已打开拖入的文件，进入文本诊断", StatusKind::Busy, None, 3000);
        } else {
            self.page = Page::Rename;
            self.rename_add_paths(&paths, cx);
            self.show_toast(
                cx,
                format!("已添加拖入的 {} 个路径到文件名转换", paths.len()),
                StatusKind::Success,
                None,
                3000,
            );
        }
        self.refresh_status_meta();
        cx.notify();
    }

    // ------------------------------------------------------------------ 调试自动化

    fn run_auto_steps(&mut self, window: &mut Window, cx: &mut Context<Self>) {
        if self.auto_steps.is_empty() || self.auto_idx >= self.auto_steps.len() {
            return;
        }
        if !self.auto_timer {
            self.auto_timer = true;
            cx.spawn(async move |this, cx| {
                loop {
                    cx.background_executor().timer(Duration::from_millis(120)).await;
                    let more = this
                        .update(cx, |this, cx| {
                            cx.notify();
                            this.auto_idx < this.auto_steps.len()
                        })
                        .unwrap_or(false);
                    if !more {
                        break;
                    }
                }
            })
            .detach();
        }
        let start = *self.auto_start.get_or_insert_with(std::time::Instant::now);
        let elapsed = start.elapsed().as_millis() as u64;
        while self.auto_idx < self.auto_steps.len() && elapsed >= self.auto_steps[self.auto_idx].0 {
            let cmd = self.auto_steps[self.auto_idx].1.clone();
            self.auto_idx += 1;
            self.exec_auto_cmd(&cmd, window, cx);
        }
    }

    fn exec_auto_cmd(&mut self, cmd: &str, window: &mut Window, cx: &mut Context<Self>) {
        let (name, arg) = match cmd.split_once('=') {
            Some((a, b)) => (a, b),
            None => (cmd, ""),
        };
        match name {
            "paths" => {
                let list: Vec<String> = arg.split('|').map(|s| s.to_string()).collect();
                self.rename_add_paths(&list, cx);
            }
            "scan" => self.rename_start_scan(true, cx),
            "exec" => self.rename_execute_selected(cx),
            "undo" => self.rename_undo_last(cx),
            "preview" => self.switch_page(Page::Preview, cx),
            "rename" => self.switch_page(Page::Rename, cx),
            "probe" => self.preview_start_probe(arg, None, None, None, cx),
            "log" => self.toggle_log(cx),
            "about" => self.show_about(window, cx),
            "menu0" => self.open_menu_bar(0, cx),
            "menu1" => self.open_menu_bar(1, cx),
            "menu2" => self.open_menu_bar(2, cx),
            "esc" => self.handle_escape(cx),
            "selectall" => self.rename_select_all(cx),
            "filter" => self.rename_set_filter(arg, cx),
            "opencustom" => self.open_custom_dialog(cx),
            "savedlg" => {
                self.open_save_dialog(arg.to_string(), false, cx);
                let h = self.aux_input.read(cx).focus_handle(cx);
                window.focus(&h, cx);
                self.dialog_focused = true;
                self.focus_aux_next = false;
            }
            "saveapply" => {
                self.save_dialog_submit(cx);
            }
            "saveas" => {
                self.preview_save_as(window, cx);
            }
            "copy" => {
                self.preview_copy_text(cx);
            }
            "full" => {
                self.preview_show_full(cx);
            }
            "apply" => {
                self.preview_apply_to_rename(cx);
            }
            "return" => {
                self.preview_return_to_rename(cx);
            }
            "close" => {
                self.quit_app(cx);
            }
            "autofix" => {
                self.rename_autofix_apply(cx);
            }
            "fixpreview" => {
                self.preview_toggle_fix_preview(cx);
            }
            "fixsave" => {
                self.preview_save_fixed(false, cx);
            }
            "fixoverwrite" => {
                self.preview_save_fixed(true, cx);
            }
            "monitor" => {
                self.start_monitor_dir(arg.to_string(), cx);
            }
            "unmonitor" => {
                if let Some(dir) = self.monitor_dirs.first().map(|m| m.dir.clone()) {
                    self.stop_monitor_dir(&dir, cx);
                }
            }
            "pausemonitor" => {
                self.toggle_monitor_pause(cx);
            }
            "find" => {
                self.pv.find_query = arg.to_string();
                self.preview_find_changed(arg, cx);
            }
            "clipdiag" => {
                self.preview_clipboard_diagnose(cx);
            }
            "compare" => {
                self.preview_toggle_fix_compare(cx);
            }
            "rules" => {
                self.open_rules_dialog(cx);
            }
            "batch" => {
                self.switch_page(Page::BatchText, cx);
            }
            "batchadd" => {
                let list: Vec<String> = arg.split('|').filter(|s| !s.is_empty()).map(|s| s.to_string()).collect();
                self.batch_add_paths(list, cx);
            }
            "batchapply" => {
                self.batch_request_apply(cx);
            }
            "batchnow" => {
                self.batch_apply_now(cx);
            }
            "codec" => {
                self.preview_select_codec(arg, cx);
            }
            "confirm" => self.dialog_confirm_no_window(cx),
            "dismiss" => self.dismiss_toast(cx),
            "more" => self.preview_more_menu(cx),
            _ => {}
        }
        cx.notify();
    }

    // ------------------------------------------------------------------ 顶栏

    fn menu_button(&self, label: &'static str, which: u8, cx: &mut Context<Self>) -> Div {
        div()
            .flex()
            .items_center()
            .flex_none()
            .h(px(26.0))
            .px(px(10.0))
            .rounded(px(6.0))
            .text_size(px(F_SMALL))
            .line_height(px(16.0))
            .text_color(TEXT_SECONDARY)
            .cursor_pointer()
            .hover(|s| s.bg(BG_SUBTLE))
            .on_mouse_down(
                MouseButton::Left,
                cx.listener(move |this, _ev, _window, cx| {
                    cx.stop_propagation();
                    let same = matches!(&this.menu, Some(m) if m.kind == super::menu::MenuKind::Bar(which));
                    if same {
                        this.close_menu();
                    } else {
                        this.open_menu_bar(which, cx);
                    }
                    cx.notify();
                }),
            )
            .child(label)
    }

    /// 标题栏按钮（最小化 / 最大化·还原 / 关闭）。
    ///
    /// 按钮位于可拖动区域右侧独立子节点里（普通客户区，命中测试为 HTCLIENT），点击由这里自己处理：
    /// 最大化按钮在「最大化 / 还原」之间切换（GPUI 0.3 的 zoom() 只会最大化、不会还原）。
    fn caption_button(&self, window: &Window, kind: u8, cx: &mut Context<Self>) -> Div {
        let (name, hover_bg, glyph) = match kind {
            0 => ("cap-min", CAPTION_HOVER, super::icons::MINUS),
            1 => (
                "cap-max",
                CAPTION_HOVER,
                if window.is_maximized() { super::icons::RESTORE } else { super::icons::MAXIMIZE },
            ),
            _ => ("cap-close", CLOSE_HOVER, super::icons::X),
        };
        let group = SharedString::from(name);
        let mut icon_el = widgets::icon(glyph, 16.0, CAPTION_GLYPH);
        if kind == 2 {
            icon_el = icon_el.group_hover(group.clone(), |s| s.text_color(FG_ON_ACCENT));
        }
        div()
            .group(group)
            .flex()
            .items_center()
            .justify_center()
            .flex_none()
            .w(px(CAPTION_W))
            .h_full()
            .cursor_pointer()
            .hover(move |s| s.bg(hover_bg))
            .on_mouse_down(
                MouseButton::Left,
                cx.listener(move |this, _ev, window, cx| {
                    cx.stop_propagation();
                    match kind {
                        0 => window.minimize_window(),
                        1 => {
                            toggle_window_maximize(window);
                            cx.notify();
                        }
                        _ => this.quit_app(cx),
                    }
                }),
            )
            .child(icon_el)
    }

    fn render_topbar(&mut self, window: &mut Window, cx: &mut Context<Self>) -> AnyElement {
        let hint: &'static str = match self.page {
            Page::Rename => "拖入文件或文件夹即可开始",
            Page::Preview => "把单个文本文件拖入窗口即可诊断",
            Page::BatchText => "批量检测文本乱码：添加文件或文件夹后自动检测",
        };
        // 左侧整条为可拖动区域（标记 Drag → Windows 返回 HTCAPTION：原生拖动、贴边分屏、
        // 双击最大化/还原）；右侧三个按钮各自标记 Min / Max / Close 控制区。
        let drag_area = div()
            .flex()
            .items_center()
            .h_full()
            .flex_1()
            .min_w_0()
            .pl(px(4.0))
            .window_control_area(WindowControlArea::Drag)
            .on_mouse_down(MouseButton::Left, cx.listener(|this, _ev, _window, cx| {
                if this.menu.is_some() || this.pv.filter_open {
                    this.close_menu();
                    cx.notify();
                }
            }))
            .child(self.menu_button("文件(F) ▾", 0, cx))
            .child(self.menu_button("工具(T) ▾", 1, cx))
            .child(self.menu_button("帮助(H) ▾", 2, cx))
            .child(div().flex_1())
            .child(div().mx(px(14.0)).my(px(4.0)).child(widgets::kbd("Ctrl O")))
            .child(
                div()
                    .px(px(4.0))
                    .text_size(px(F_SMALL))
                    .line_height(px(16.0))
                    .text_color(TEXT_FAINT)
                    .child(hint),
            );
        div()
            .relative()
            .flex()
            .items_center()
            .flex_none()
            .h(px(TOPBAR_H))
            .w_full()
            .bg(BG_CARD)
            .border_b_1()
            .border_color(BORDER)
            .child(drag_area)
            .child(self.caption_button(window, 0, cx))
            .child(self.caption_button(window, 1, cx))
            .child(self.caption_button(window, 2, cx))
            .into_any_element()
    }

    // ------------------------------------------------------------------ 侧栏

    fn nav_item(&self, index: usize, label: &'static str, icon: &'static str, cx: &mut Context<Self>) -> Div {
        let active = (index == 0 && self.page == Page::Rename)
            || (index == 1 && self.page == Page::Preview)
            || (index == 2 && self.page == Page::BatchText);
        let mut el = div()
            .relative()
            .flex()
            .items_center()
            .flex_none()
            .h(px(NAV_ITEM_H))
            .w_full()
            .pl(px(22.0))
            .pr(px(10.0))
            .gap(px(9.0))
            .rounded(px(10.0))
            .cursor_pointer();
        if active {
            el = el.bg(PRIMARY_SOFT).text_color(PRIMARY_SOFT_FG).font_weight(gpui::FontWeight::BOLD);
        } else {
            el = el.text_color(TEXT_SECONDARY).hover(|s| s.bg(BG_SUBTLE));
        }
        el = el
            .on_mouse_down(gpui::MouseButton::Left, cx.listener(move |this, _ev: &gpui::MouseDownEvent, _window, cx| {
                let target = match index {
                    0 => Page::Rename,
                    1 => Page::Preview,
                    _ => Page::BatchText,
                };
                this.switch_page(target, cx);
            }))
            .child(
                div()
                    .flex()
                    .items_center()
                    .justify_center()
                    .size(px(18.0))
                    .flex_none()
                    .child(widgets::icon(icon, 16.0, if active { PRIMARY } else { TEXT_MUTED })),
            )
            .child(
                div()
                    .text_size(px(if active { F_BODY } else { F_BODY }))
                    .line_height(px(18.0))
                    .child(label),
            );
        if active {
            el = el.child(
                div()
                    .absolute()
                    .left(px(6.0))
                    .top(px((NAV_ITEM_H - 18.0) / 2.0))
                    .w(px(5.0))
                    .h(px(18.0))
                    .rounded(px(1.5))
                    .bg(PRIMARY),
            );
        }
        el
    }

    fn sidebar_add_button(&self, cx: &mut Context<Self>) -> Div {
        let open = self.add_menu_open;
        let mut el = div()
            .flex()
            .items_center()
            .justify_center()
            .flex_none()
            .size(px(24.0))
            .rounded_full()
            .cursor_pointer()
            .text_size(px(15.0))
            .line_height(px(16.0))
            .font_weight(gpui::FontWeight::BOLD);
        el = if open {
            el.bg(PRIMARY).text_color(FG_ON_ACCENT)
        } else {
            el.bg(BG_SUBTLE).text_color(TEXT_SECONDARY)
        };
        el.on_mouse_down(gpui::MouseButton::Left, cx.listener(|this, _ev: &gpui::MouseDownEvent, _window, cx| {
            this.add_menu_open = !this.add_menu_open;
            this.close_menu();
            cx.notify();
        }))
        .child(if open { "×" } else { "+" })
    }

    fn sidebar_path_row(&self, path: &str, cx: &mut Context<Self>) -> Div {
        let p = Path::new(path);
        let name = p
            .file_name()
            .map(|s| s.to_string_lossy().into_owned())
            .unwrap_or_else(|| path.to_string());
        let dir = p
            .parent()
            .map(|s| s.to_string_lossy().into_owned())
            .unwrap_or_default();
        let is_dir = p.is_dir();
        let owned = path.to_string();
        div()
            .flex()
            .items_center()
            .flex_none()
            .px(px(14.0))
            .py(px(4.0))
            .gap(px(7.0))
            .child(
                div()
                    .flex_none()
                    .size(px(16.0))
                    .flex()
                    .items_center()
                    .justify_center()
                    .child(widgets::icon(
                        if is_dir { super::icons::FOLDER } else { super::icons::DOC },
                        14.0,
                        TEXT_MUTED,
                    )),
            )
            .child(
                div()
                    .flex()
                    .flex_col()
                    .flex_1()
                    .min_w_0()
                    .child(
                        div()
                            .text_size(px(F_SMALL))
                            .line_height(px(15.0))
                            .font_weight(gpui::FontWeight::BOLD)
                            .text_color(TEXT_PRIMARY)
                            .truncate()
                            .child(elide(&name, 18)),
                    )
                    .child(
                        div()
                            .text_size(px(F_SMALL))
                            .line_height(px(14.0))
                            .text_color(TEXT_FAINT)
                            .truncate()
                            .child(elide(&dir, 22)),
                    ),
            )
            .child(
                div()
                    .flex_none()
                    .size(px(18.0))
                    .flex()
                    .items_center()
                    .justify_center()
                    .rounded(px(5.0))
                    .text_size(px(13.0))
                    .line_height(px(14.0))
                    .text_color(TEXT_FAINT)
                    .cursor_pointer()
                    .hover(|s| s.bg(BG_HOVER).text_color(TEXT_PRIMARY))
                    .on_mouse_down(gpui::MouseButton::Left, cx.listener(move |this, _ev: &gpui::MouseDownEvent, _window, cx| {
                        this.rename_remove_path(&owned, cx);
                    }))
                    .child("×"),
            )
    }

    fn render_sidebar(&mut self, _window: &mut Window, cx: &mut Context<Self>) -> AnyElement {
        let paths = self.wb.paths.clone();
        let recent = self.recent.clone();
        let log_visible = self.log_visible;
        let add_open = self.add_menu_open;

        let mut col = div()
            .flex()
            .flex_col()
            .flex_none()
            .w(px(SIDEBAR_W))
            .h_full()
            .bg(BG_SIDEBAR)
            .border_r_1()
            .border_color(BORDER)
            .overflow_hidden();

        // logo
        col = col.child(
            div()
                .flex()
                .items_center()
                .flex_none()
                .gap(px(9.0))
                .px(px(14.0))
                .pt(px(14.0))
                .pb(px(10.0))
                .child(
                    div()
                        .flex()
                        .items_center()
                        .justify_center()
                        .flex_none()
                        .size(px(30.0))
                        .rounded(px(9.0))
                        .bg(PRIMARY)
                        .text_color(FG_ON_ACCENT)
                        .child(widgets::icon(super::icons::SWAP, 17.0, FG_ON_ACCENT)),
                )
                .child(
                    div()
                        .flex()
                        .flex_col()
                        .min_w_0()
                        .child(
                            div()
                                .text_size(px(13.0))
                                .line_height(px(17.0))
                                .font_weight(gpui::FontWeight::BOLD)
                                .text_color(TEXT_STRONG)
                                .child("编码转换工具"),
                        )
                        .child(
                            div()
                                .text_size(px(10.5))
                                .line_height(px(13.0))
                                .text_color(TEXT_MUTED)
                                .child("桌面版 v4.4.0"),
                        ),
                ),
        );

        // 导航
        col = col.child(
            div()
                .flex()
                .flex_col()
                .flex_none()
                .child(
                    div()
                        .px(px(14.0))
                        .pt(px(4.0))
                        .pb(px(5.0))
                        .text_size(px(F_EYEBROW))
                        .line_height(px(14.0))
                        .font_weight(gpui::FontWeight::BOLD)
                        .text_color(TEXT_FAINT)
                        .child("工作区"),
                )
                .child(
                    div()
                        .flex()
                        .flex_col()
                        .flex_none()
                        .gap(px(4.0))
                        .px(px(10.0))
                        .child(self.nav_item(0, "文件名转换", super::icons::SWAP, cx))
                        .child(self.nav_item(1, "文本诊断", super::icons::EYE, cx))
                        .child(self.nav_item(2, "批量文本修复", super::icons::DOC, cx)),
                ),
        );

        // 来源
        let source_count = paths.len();
        let mut source_block = div()
            .flex()
            .flex_col()
            .flex_none()
            .pt(px(14.0))
            .child(
                div()
                    .flex()
                    .items_center()
                    .flex_none()
                    .px(px(14.0))
                    .pb(px(4.0))
                    .child(
                        div()
                            .flex_1()
                            .text_size(px(F_EYEBROW))
                            .line_height(px(14.0))
                            .font_weight(gpui::FontWeight::BOLD)
                            .text_color(TEXT_FAINT)
                            .child("当前任务"),
                    )
                    .child(self.sidebar_add_button(cx)),
            );
        if add_open {
            let panel = div()
                .relative()
                .mx(px(12.0))
                .mb(px(6.0))
                .rounded(px(12.0))
                .bg(BG_CARD)
                .border_1()
                .border_color(PRIMARY_SOFT_BORDER)
                .shadow(vec![BoxShadow::new(px(0.0), px(3.0), Rgba { r: 0.0, g: 0.0, b: 0.0, a: 0.10 }.into())]);

            let add_row = |label: &'static str, target: u8| -> Div {
                div()
                    .flex()
                    .items_center()
                    .gap(px(6.0))
                    .px(px(12.0))
                    .py(px(8.0))
                    .cursor_pointer()
                    .hover(|s| s.bg(BG_SUBTLE))
                    .on_mouse_down(gpui::MouseButton::Left, cx.listener(move |this, _ev: &gpui::MouseDownEvent, _window, cx| {
                        this.add_menu_open = false;
                        if target == 0 {
                            this.rename_pick_files(cx);
                        } else {
                            this.rename_pick_folder(cx);
                        }
                    }))
                    .child(
                        div()
                            .text_size(px(F_SMALL))
                            .font_weight(gpui::FontWeight::BOLD)
                            .text_color(PRIMARY_SOFT_FG)
                            .child("+"),
                    )
                    .child(
                        div()
                            .text_size(px(F_SMALL))
                            .line_height(px(18.0))
                            .font_weight(gpui::FontWeight::BOLD)
                            .text_color(TEXT_PRIMARY)
                            .child(label),
                    )
            };
            source_block = source_block.child(panel.child(add_row("添加文件", 0)).child(add_row("添加文件夹", 1)));
        }
        if paths.is_empty() {
            source_block = source_block.child(
                div()
                    .px(px(14.0))
                    .py(px(4.0))
                    .text_size(px(F_SMALL))
                    .line_height(px(17.0))
                    .text_color(TEXT_FAINT)
                    .child("尚未添加文件或文件夹"),
            );
        } else {
            for p in paths.iter().take(4) {
                source_block = source_block.child(self.sidebar_path_row(p, cx));
            }
            if paths.len() > 4 {
                source_block = source_block.child(
                    div()
                        .px(px(14.0))
                        .py(px(3.0))
                        .text_size(px(F_SMALL))
                        .line_height(px(16.0))
                        .text_color(TEXT_FAINT)
                        .child(format!("… 另有 {} 个路径", paths.len() - 4)),
                );
            }
            source_block = source_block.child(
                div()
                    .px(px(14.0))
                    .py(px(5.0))
                    .text_size(px(F_SMALL))
                    .line_height(px(17.0))
                    .font_weight(gpui::FontWeight::BOLD)
                    .text_color(PRIMARY_SOFT_FG)
                    .cursor_pointer()
                    .hover(|s| s.text_color(PRIMARY))
                    .on_mouse_down(gpui::MouseButton::Left, cx.listener(|this, _ev: &gpui::MouseDownEvent, _window, cx| {
                        this.rename_clear_paths(cx);
                    }))
                    .child(format!("清空全部（{}）", source_count)),
            );
        }
        col = col.child(source_block);

        // 最近
        let mut recent_block = div()
            .flex()
            .flex_col()
            .flex_none()
            .pt(px(10.0))
            .child(
                div()
                    .flex()
                    .items_center()
                    .flex_none()
                    .px(px(14.0))
                    .pb(px(3.0))
                    .child(
                        div()
                            .flex_1()
                            .text_size(px(F_EYEBROW))
                            .line_height(px(14.0))
                            .font_weight(gpui::FontWeight::BOLD)
                            .text_color(TEXT_FAINT)
                            .child("最近处理"),
                    )
                    .child(
                        div()
                            .flex_none()
                            .text_size(px(F_SMALL))
                            .line_height(px(15.0))
                            .text_color(PRIMARY_SOFT_FG)
                            .cursor_pointer()
                            .hover(|s| s.text_color(PRIMARY))
                            .on_mouse_down(
                                gpui::MouseButton::Left,
                                cx.listener(|this, _ev: &gpui::MouseDownEvent, _window, cx| {
                                    this.open_recent_menu(cx);
                                }),
                            )
                            .child("查看全部"),
                    ),
            );
        if recent.is_empty() {
            recent_block = recent_block.child(
                div()
                    .px(px(14.0))
                    .py(px(3.0))
                    .text_size(px(F_SMALL))
                    .line_height(px(17.0))
                    .text_color(TEXT_FAINT)
                    .child("还没有打开记录"),
            );
        } else {
            for path in recent.iter().take(3) {
                let p = Path::new(path);
                let name = p
                    .file_name()
                    .map(|s| s.to_string_lossy().into_owned())
                    .unwrap_or_else(|| path.clone());
                let dir = p.parent().map(|s| s.to_string_lossy().into_owned()).unwrap_or_default();
                let owned = path.clone();
                recent_block = recent_block.child(
                    div()
                        .flex()
                        .items_center()
                        .flex_none()
                        .mx(px(8.0))
                        .px(px(6.0))
                        .py(px(4.0))
                        .gap(px(7.0))
                        .rounded(px(9.0))
                        .cursor_pointer()
                        .hover(|s| s.bg(BG_SUBTLE))
                        .on_mouse_down(gpui::MouseButton::Left, cx.listener(move |this, _ev: &gpui::MouseDownEvent, _window, cx| {
                            this.preview_open_recent_path(&owned, cx);
                        }))
                        .child(
                            div()
                                .flex_none()
                                .size(px(16.0))
                                .flex()
                                .items_center()
                                .justify_center()
                                .child(widgets::icon(super::icons::DOC, 14.0, TEXT_MUTED)),
                        )
                        .child(
                            div()
                                .flex()
                                .flex_col()
                                .flex_1()
                                .min_w_0()
                                .child(
                                    div()
                                        .text_size(px(F_SMALL))
                                        .line_height(px(15.0))
                                        .font_weight(gpui::FontWeight::BOLD)
                                        .text_color(TEXT_PRIMARY)
                                        .truncate()
                                        .child(elide(&name, 24)),
                                )
                                .child(
                                    div()
                                        .text_size(px(F_SMALL))
                                        .line_height(px(14.0))
                                        .text_color(TEXT_FAINT)
                                        .truncate()
                                        .child(elide(&dir, 28)),
                                ),
                        ),
                );
            }
        }
        col = col.child(recent_block);

        // 底部日志按钮
        col = col.child(
            div()
                .mt_auto()
                .mx(px(12.0))
                .mb(px(12.0))
                .flex()
                .items_center()
                .flex_none()
                .h(px(36.0))
                .px(px(12.0))
                .gap(px(8.0))
                .rounded(px(11.0))
                .bg(BG_SUBTLE)
                .cursor_pointer()
                .hover(|s| s.bg(BG_HOVER))
                .on_mouse_down(gpui::MouseButton::Left, cx.listener(|this, _ev: &gpui::MouseDownEvent, _window, cx| {
                    this.log_visible = !this.log_visible;
                    if this.log_visible {
                        this.reload_log_if_visible();
                    }
                    cx.notify();
                }))
                .child(widgets::icon(super::icons::LOG, 15.0, TEXT_SECONDARY))
                .child(
                    div()
                        .text_size(px(F_SMALL))
                        .line_height(px(17.0))
                        .font_weight(gpui::FontWeight::BOLD)
                        .text_color(TEXT_SECONDARY)
                        .child(if log_visible { "收起运行日志" } else { "运行日志" }),
                ),
        );

        col.into_any_element()
    }

    // ------------------------------------------------------------------ 右侧栏

    fn render_rail(&mut self, _window: &mut Window, cx: &mut Context<Self>) -> AnyElement {
        if self.rail_hidden {
            return div()
                .flex()
                .flex_col()
                .flex_none()
                .w(px(24.0))
                .h_full()
                .bg(BG_SIDEBAR)
                .border_l_1()
                .border_color(BORDER)
                .items_center()
                .pt(px(16.0))
                .child(
                    div()
                        .flex()
                        .items_center()
                        .justify_center()
                        .size(px(20.0))
                        .rounded(px(6.0))
                        .cursor_pointer()
                        .text_size(px(F_TITLE))
                        .text_color(TEXT_MUTED)
                        .hover(|s| s.bg(BG_HOVER))
                        .on_mouse_down(gpui::MouseButton::Left, cx.listener(|this, _ev: &gpui::MouseDownEvent, _window, cx| {
                            this.rail_hidden = false;
                            this.rail_manual = true;
                            cx.notify();
                        }))
                        .child("›"),
                )
                .into_any_element();
        }

        let (title, steps, actions, current_text): (&'static str, Vec<(&'static str, u8)>, Vec<(&'static str, u8)>, String) =
            match self.page {
                Page::Rename => {
                    let has_paths = !self.wb.paths.is_empty();
                    let scheme_done = has_paths && !self.wb.same_encoding();
                    let review_done = self.wb.scan_result.is_some() && !self.wb.stale && !self.wb.rows.is_empty();
                    let done_done = self.wb.last_execution.as_ref().map(|e| e.success > 0).unwrap_or(false);
                    let done_flags = [scheme_done, review_done, done_done];
                    let cur = done_flags.iter().position(|d| !*d).unwrap_or(done_flags.len());
                    let labels = ["设置编码方案", "审核转换结果", "执行并验证"];
                    let steps_view: Vec<(&'static str, u8)> = labels
                        .iter()
                        .enumerate()
                        .map(|(i, label)| (*label, if done_flags[i] { 0 } else if i == cur { 1 } else { 2 }))
                        .collect();
                    let current = self
                        .wb
                        .paths
                        .last()
                        .map(|p| {
                            Path::new(p)
                                .file_name()
                                .map(|s| s.to_string_lossy().into_owned())
                                .unwrap_or_else(|| p.clone())
                        })
                        .unwrap_or_else(|| "尚未选择文件".to_string());
                    (
                        "文件名转换",
                        steps_view,
                        vec![
                            ("添加文件", 0),
                            ("打开文本诊断", 2),
                            ("显示 / 隐藏日志", 4),
                            ("打开用户数据目录", 5),
                        ],
                        current,
                    )
                }
                Page::Preview => {
                    let open = self.pv.path.is_some();
                    let codec = open && !self.pv.selected_codec.is_empty();
                    let verify = codec && self.pv.selected_result().is_some();
                    let deliver = self.pv.delivered;
                    let vals = [open, codec, verify, deliver];
                    let cur = vals.iter().position(|v| !*v).unwrap_or(vals.len());
                    let labels = ["打开或拖入文件", "选择候选编码", "核对可疑字符", "另存或带回编码"];
                    let steps_view: Vec<(&'static str, u8)> = labels
                        .iter()
                        .enumerate()
                        .map(|(i, label)| (*label, if vals[i] { 0 } else if i == cur { 1 } else { 2 }))
                        .collect();
                    let current = if self.pv.file_name.is_empty() {
                        "尚未打开文件".to_string()
                    } else {
                        self.pv.file_name.clone()
                    };
                    (
                        "文本诊断",
                        steps_view,
                        vec![
                            ("打开文件", 0),
                            ("返回文件名转换", 3),
                            ("显示 / 隐藏日志", 4),
                            ("导出诊断报告", 6),
                        ],
                        current,
                    )
                }
                Page::BatchText => {
                    let n = self.bt.rows.len();
                    let fixable = self.bt.rows.iter().filter(|r| r.det.as_ref().map(|d| d.fixable()).unwrap_or(false)).count();
                    let selected = self.bt.rows.iter().filter(|r| r.selected && r.det.as_ref().map(|d| d.fixable()).unwrap_or(false)).count();
                    let applied = self.bt.rows.iter().any(|r| r.applied.is_some());
                    let vals = [n > 0, fixable > 0, selected > 0 || applied];
                    let cur = vals.iter().position(|v| !*v).unwrap_or(vals.len());
                    let labels = ["添加文件", "自动检测", "确认修复"];
                    let steps_view: Vec<(&'static str, u8)> = labels
                        .iter()
                        .enumerate()
                        .map(|(i, label)| (*label, if vals[i] { 0 } else if i == cur { 1 } else { 2 }))
                        .collect();
                    (
                        "批量文本修复",
                        steps_view,
                        vec![
                            ("添加文件", 7),
                            ("打开文本诊断", 2),
                            ("显示 / 隐藏日志", 4),
                            ("打开用户数据目录", 5),
                        ],
                        self.batch_meta(),
                    )
                }
            };

        let mut col = div()
            .flex()
            .flex_col()
            .flex_none()
            .w(px(RAIL_W))
            .h_full()
            .bg(BG_SIDEBAR)
            .border_l_1()
            .border_color(BORDER)
            .overflow_hidden();

        col = col.child(
            div()
                .flex()
                .items_center()
                .flex_none()
                .px(px(18.0))
                .pt(px(18.0))
                .pb(px(12.0))
                .child(
                    div()
                        .flex_1()
                        .text_size(px(13.5))
                        .line_height(px(18.0))
                        .font_weight(gpui::FontWeight::BOLD)
                        .text_color(TEXT_STRONG)
                        .child(title),
                )
                .child(
                    div()
                        .flex()
                        .items_center()
                        .justify_center()
                        .size(px(22.0))
                        .rounded(px(6.0))
                        .cursor_pointer()
                        .text_size(px(F_TITLE))
                        .text_color(TEXT_MUTED)
                        .hover(|s| s.bg(BG_HOVER))
                        .on_mouse_down(gpui::MouseButton::Left, cx.listener(|this, _ev: &gpui::MouseDownEvent, _window, cx| {
                            this.rail_hidden = true;
                            this.rail_manual = true;
                            cx.notify();
                        }))
                        .child("‹"),
                ),
        );

        // 步骤
        let mut step_block = div().flex().flex_col().flex_none().px(px(18.0)).child(
            div()
                .pb(px(4.0))
                .text_size(px(F_EYEBROW))
                .line_height(px(14.0))
                .font_weight(gpui::FontWeight::BOLD)
                .text_color(TEXT_FAINT)
                .child("任务进展"),
        );
        for (label, state) in steps {
            let color = match state {
                0 => TEXT_SECONDARY,
                1 => PRIMARY_SOFT_FG,
                _ => TEXT_FAINT,
            };
            let mut row = div()
                .flex()
                .items_start()
                .flex_none()
                .pt(px(7.0))
                .gap(px(8.0))
                .child(widgets::step_dot(state))
                .child(
                    div()
                        .flex_1()
                        .min_w_0()
                        .text_size(px(F_SMALL))
                        .line_height(px(17.0))
                        .text_color(color)
                        .child(label),
                );
            if state == 1 {
                row = row.font_weight(gpui::FontWeight::BOLD);
            }
            step_block = step_block.child(row);
        }
        col = col.child(step_block);

        // 快捷操作
        let mut act_block = div().flex().flex_col().flex_none().px(px(18.0)).pt(px(14.0)).child(
            div()
                .pb(px(4.0))
                .text_size(px(F_EYEBROW))
                .line_height(px(14.0))
                .font_weight(gpui::FontWeight::BOLD)
                .text_color(TEXT_FAINT)
                .child("快捷操作"),
        );
        for (label, action_id) in actions {
            act_block = act_block.child(
                div()
                    .flex()
                    .items_center()
                    .flex_none()
                    .px(px(4.0))
                    .py(px(5.0))
                    .rounded(px(9.0))
                    .cursor_pointer()
                    .text_size(px(F_SMALL))
                    .line_height(px(17.0))
                    .text_color(TEXT_SECONDARY)
                    .hover(|s| s.bg(BG_SUBTLE).text_color(TEXT_PRIMARY))
                    .on_mouse_down(
                        gpui::MouseButton::Left,
                        cx.listener(move |this, _ev: &gpui::MouseDownEvent, window, cx| {
                            this.rail_action(action_id, window, cx);
                        }),
                    )
                    .child(label),
            );
        }
        col = col.child(act_block);

        // 当前文件
        col = col.child(
            div()
                .flex()
                .flex_col()
                .flex_none()
                .px(px(18.0))
                .pt(px(14.0))
                .child(
                    div()
                        .pb(px(4.0))
                        .text_size(px(F_EYEBROW))
                        .line_height(px(14.0))
                        .font_weight(gpui::FontWeight::BOLD)
                        .text_color(TEXT_FAINT)
                        .child("当前文件"),
                )
                .child(
                    div()
                        .text_size(px(F_SMALL))
                        .line_height(px(17.0))
                        .text_color(TEXT_SECONDARY)
                        .child(current_text),
                ),
        );

        col.into_any_element()
    }

    pub fn rail_action(&mut self, id: u8, window: &mut Window, cx: &mut Context<Self>) {
        match id {
            0 => {
                if self.page == Page::Preview {
                    self.preview_open_dialog(cx);
                } else {
                    self.rename_pick_files(cx);
                }
            }
            1 => self.rename_pick_folder(cx),
            2 => self.switch_page(Page::Preview, cx),
            3 => self.switch_page(Page::Rename, cx),
            4 => self.toggle_log(cx),
            5 => {
                let dir = crate::core::config::get_user_dir();
                if let Err(e) = open_in_default(&dir.to_string_lossy()) {
                    self.show_message_dialog(
                        cx,
                        "打开失败",
                        format!("无法打开目录：\n{}\n\n{e}", dir.display()),
                        None,
                        StatusKind::Error,
                    );
                }
            }
            7 => self.batch_add_files(cx),
            6 => {
                if self.page == Page::Preview {
                    self.preview_export_report(window, cx);
                } else {
                    self.preview_copy_text(cx);
                }
            }
            _ => {}
        }
    }

    // ------------------------------------------------------------------ 运行日志

    fn render_log_panel(&mut self, _window: &mut Window, cx: &mut Context<Self>) -> AnyElement {
        let text = if self.log_text.is_empty() {
            "（暂无日志）".to_string()
        } else {
            self.log_text.clone()
        };
        div()
            .flex()
            .flex_col()
            .flex_none()
            .h(px(170.0))
            .w_full()
            .bg(BG_CARD)
            .border_t_1()
            .border_color(BORDER)
            .child(
                div()
                    .flex()
                    .items_center()
                    .flex_none()
                    .px(px(14.0))
                    .pt(px(8.0))
                    .pb(px(6.0))
                    .child(
                        div()
                            .flex_1()
                            .text_size(px(F_SMALL))
                            .font_weight(gpui::FontWeight::BOLD)
                            .text_color(TEXT_PRIMARY)
                            .child("运行日志"),
                    )
                    .child(widgets::btn(
                        "刷新",
                        BtnKind::Ghost,
                        8.0,
                        2.0,
                        true,
                        false,
                        cx.listener(|this, _ev: &gpui::MouseDownEvent, _window, cx| {
                            this.log_text = crate::core::log::read_tail(300, None);
                            cx.notify();
                        }),
                    ))
                    .child(widgets::btn(
                        "清空",
                        BtnKind::Ghost,
                        8.0,
                        2.0,
                        true,
                        false,
                        cx.listener(|this, _ev: &gpui::MouseDownEvent, _window, cx| {
                            crate::core::log::clear_log(None);
                            this.log_text = crate::core::log::read_tail(300, None);
                            cx.notify();
                        }),
                    ))
                    .child(widgets::btn(
                        "打开日志目录",
                        BtnKind::Ghost,
                        8.0,
                        2.0,
                        true,
                        false,
                        cx.listener(|this, _ev: &gpui::MouseDownEvent, _window, cx| {
                            this.open_log_dir(cx);
                        }),
                    ))
                    .child(widgets::btn(
                        "关闭",
                        BtnKind::Ghost,
                        8.0,
                        2.0,
                        true,
                        false,
                        cx.listener(|this, _ev: &gpui::MouseDownEvent, _window, cx| {
                            this.log_visible = false;
                            cx.notify();
                        }),
                    )),
            )
            .child(
                div()
                    .flex_1()
                    .min_h_0()
                    .mx(px(14.0))
                    .mb(px(10.0))
                    .rounded(px(12.0))
                    .bg(FIELD_BG)
                    .border_1()
                    .border_color(BORDER_LIGHT)
                    .overflow_hidden()
                    .child(
                        div()
                            .size_full()
                            .p(px(6.0))
                            .id("log-scroll")
                            .overflow_scroll()
                            .track_scroll(&self.log_scroll)
                            .child(
                                div()
                                    .font_family(FONT_MONO)
                                    .text_size(px(F_MONO_SMALL))
                                    .line_height(px(17.0))
                                    .text_color(TEXT_PRIMARY)
                                    .whitespace_normal()
                                    .child(text),
                            ),
                    ),
            )
            .into_any_element()
    }

    pub fn open_log_dir(&mut self, cx: &mut Context<Self>) {
        let dir = crate::core::config::get_log_dir();
        if let Err(e) = open_in_default(&dir.to_string_lossy()) {
            self.show_message_dialog(
                cx,
                "打开失败",
                format!("无法打开目录：\n{}\n\n{e}", dir.display()),
                None,
                StatusKind::Error,
            );
        }
    }

    // ------------------------------------------------------------------ 状态栏

    fn render_statusbar(&mut self, _window: &mut Window, cx: &mut Context<Self>) -> AnyElement {
        let (dot_color, text_color) = status_colors(self.status_kind);
        let log_label = if self.log_visible { "运行日志 ▴" } else { "运行日志 ▾" };
        let mut row = div()
            .flex()
            .items_center()
            .flex_none()
            .h(px(STATUSBAR_H))
            .w_full()
            .px(px(14.0))
            .bg(BG_CARD)
            .border_t_1()
            .border_color(BORDER)
            .child(widgets::dot(8.0, dot_color))
            .child(
                div()
                    .flex_1()
                    .min_w_0()
                    .pl(px(8.0))
                    .pr(px(10.0))
                    .truncate()
                    .text_size(px(F_SMALL))
                    .line_height(px(16.0))
                    .text_color(text_color)
                    .child(self.status_text.clone()),
            );
        if self.is_busy() {
            row = row.child(
                div()
                    .flex_none()
                    .w(px(110.0))
                    .mr(px(4.0))
                    .child(widgets::meter(
                        0.12 + 0.76 * if self.busy_anim < 0.5 { self.busy_anim * 2.0 } else { (1.0 - self.busy_anim) * 2.0 },
                        PRIMARY,
                        BG_HOVER,
                        6.0,
                    )),
            );
        }
        if !self.status_meta.is_empty() {
            row = row.child(
                div()
                    .flex_none()
                    .px(px(6.0))
                    .text_size(px(F_SMALL))
                    .line_height(px(16.0))
                    .text_color(TEXT_MUTED)
                    .child(self.status_meta.clone()),
            );
        }
        row = row.child(
            div()
                .flex_none()
                .px(px(10.0))
                .py(px(4.0))
                .rounded(px(6.0))
                .cursor_pointer()
                .text_size(px(F_SMALL))
                .line_height(px(16.0))
                .text_color(TEXT_SECONDARY)
                .hover(|s| s.text_color(PRIMARY_SOFT_FG))
                .on_mouse_down(gpui::MouseButton::Left, cx.listener(|this, _ev: &gpui::MouseDownEvent, _window, cx| {
                    this.toggle_log(cx);
                    cx.notify();
                }))
                .child(log_label),
        );
        row.into_any_element()
    }

    // ------------------------------------------------------------------ Toast

    fn render_toast(&mut self, cx: &mut Context<Self>) -> Option<AnyElement> {
        let toast = self.toast.clone()?;
        let (bg, border, fg) = match toast.kind {
            StatusKind::Success => (SUCCESS_BG, SUCCESS_BORDER, SUCCESS),
            StatusKind::Error => (DANGER_BG, DANGER_BORDER, DANGER),
            StatusKind::Warning => (WARNING_BG, WARNING_BORDER, WARNING),
            _ => (BG_CARD, BORDER, TEXT_PRIMARY),
        };
        let mut el = div()
            .absolute()
            .right(px(22.0))
            .bottom(px(112.0))
            .flex()
            .items_center()
            .gap(px(12.0))
            .max_w(px(520.0))
            .px(px(14.0))
            .py(px(10.0))
            .rounded(px(12.0))
            .bg(bg)
            .border_1()
            .border_color(border)
            .shadow(vec![BoxShadow::new(px(0.0), px(4.0), Rgba { r: 0.0, g: 0.0, b: 0.0, a: 0.14 }.into())])
            .child(
                div()
                    .flex_1()
                    .min_w_0()
                    .text_size(px(F_SMALL))
                    .line_height(px(18.0))
                    .text_color(fg)
                    .whitespace_normal()
                    .child(toast.text.clone()),
            );
        if let Some(label) = toast.action_label {
            el = el.child(
                div()
                    .flex_none()
                    .px(px(6.0))
                    .py(px(2.0))
                    .rounded(px(6.0))
                    .cursor_pointer()
                    .text_size(px(F_SMALL))
                    .font_weight(gpui::FontWeight::BOLD)
                    .text_color(PRIMARY_SOFT_FG)
                    .hover(|s| s.bg(PRIMARY_SOFT))
                    .on_mouse_down(gpui::MouseButton::Left, cx.listener(|this, _ev: &gpui::MouseDownEvent, _window, cx| {
                        if let Some(t) = this.toast.clone() {
                            match t.action {
                                Some(ToastAction::Undo) => {
                                    this.dismiss_toast(cx);
                                    this.rename_undo_last(cx);
                                }
                                None => {}
                            }
                        }
                    }))
                    .child(label),
            );
        }
        el = el.child(
            div()
                .flex_none()
                .flex()
                .items_center()
                .justify_center()
                .size(px(20.0))
                .rounded(px(6.0))
                .cursor_pointer()
                .text_size(px(13.0))
                .text_color(fg)
                .hover(|s| s.bg(BG_HOVER))
                .on_mouse_down(gpui::MouseButton::Left, cx.listener(|this, _ev: &gpui::MouseDownEvent, _window, cx| {
                    this.dismiss_toast(cx);
                }))
                .child("✕"),
        );
        Some(el.into_any_element())
    }
}

impl Render for AppView {
    fn render(&mut self, window: &mut Window, cx: &mut Context<Self>) -> impl IntoElement {
        let vs = window.viewport_size();
        let vw = vs.width.as_f32();
        let vh = vs.height.as_f32();
        self.window_width = vw;
        self.window_height = vh;

        // 右侧栏自动显隐：窗口宽度 < 1200 隐藏，>= 1280 显示；手动切换后不再自动。
        if !self.rail_manual {
            if vw < 1200.0 {
                self.rail_hidden = true;
            } else if vw >= 1280.0 {
                self.rail_hidden = false;
            }
        }
        self.refresh_status_meta();
        let _ = vh;
        self.ensure_tray(window);
        if self.is_busy() {
            self.ensure_busy_spin(cx);
        }
        self.run_auto_steps(window, cx);

        // 模态对话框焦点：打开时聚焦对话框（或另存为路径输入框）；关闭后把焦点交还主窗口，
        // 否则焦点停留在已销毁的 Dialog 上下文里，全局快捷键（Ctrl+Z / Ctrl+Q 等）会失效。
        if self.dialog.is_some() {
            if !self.dialog_focused {
                if self.focus_aux_next {
                    let h = self.aux_input.read(cx).focus_handle(cx);
                    window.focus(&h, cx);
                    self.focus_aux_next = false;
                } else {
                    let h = self.dialog_focus.clone();
                    window.focus(&h, cx);
                }
                self.dialog_focused = true;
            } else if self.focus_aux_next {
                let h = self.aux_input.read(cx).focus_handle(cx);
                window.focus(&h, cx);
                self.focus_aux_next = false;
            }
            self.dialog_prev_open = true;
        } else if self.dialog_prev_open {
            self.dialog_prev_open = false;
            self.dialog_focused = false;
            self.focus_aux_next = false;
            window.focus(&self.focus_handle, cx);
        }

        let page_el: AnyElement = match self.page {
            Page::Rename => self.render_rename(window, cx),
            Page::Preview => self.render_preview(window, cx),
            Page::BatchText => self.render_batch(window, cx),
        };

        let mut center = div().flex().flex_col().flex_1().min_w_0().h_full().child(page_el);
        if self.log_visible {
            center = center.child(self.render_log_panel(window, cx));
        }

        let mut root = div()
            .relative()
            .flex()
            .flex_col()
            .size_full()
            .bg(BG_MAIN)
            .font_family(FONT_UI)
            .text_color(TEXT_PRIMARY)
            .track_focus(&self.focus_handle)
            .key_context("App")
            .on_action(cx.listener(Self::on_open_file))
            .on_action(cx.listener(Self::on_switch_rename))
            .on_action(cx.listener(Self::on_switch_preview))
            .on_action(cx.listener(Self::on_toggle_log))
            .on_action(cx.listener(Self::on_quit))
            .on_action(cx.listener(Self::on_about))
            .on_action(cx.listener(Self::on_refresh))
            .on_action(cx.listener(Self::on_escape))
            .on_action(cx.listener(Self::on_menu_file))
            .on_action(cx.listener(Self::on_menu_tools))
            .on_action(cx.listener(Self::on_menu_help))
            .on_action(cx.listener(Self::on_undo_last))
            .on_action(cx.listener(Self::on_select_all_ready))
            .on_action(cx.listener(Self::on_deselect_all))
            .on_action(cx.listener(Self::on_save_as))
            .on_action(cx.listener(Self::on_focus_search))
            .on_action(cx.listener(Self::on_execute_primary))
            .on_action(cx.listener(Self::on_switch_batch))
            .on_action(cx.listener(Self::on_goto_line))
            .on_mouse_down(
                MouseButton::Left,
                cx.listener(|this, _ev, _window, cx| {
                    // 点击空白处关闭弹出菜单
                    if this.menu.is_some() || this.pv.filter_open {
                        this.close_menu();
                        cx.notify();
                    }
                }),
            )
            .on_drop::<ExternalPaths>(cx.listener(|this, paths: &ExternalPaths, _window, cx| {
                let list: Vec<String> = paths.0.iter().map(|p| p.to_string_lossy().into_owned()).collect();
                this.on_drop_paths(list, cx);
            }))
            .child(self.render_topbar(window, cx))
            .child(
                div()
                    .flex()
                    .flex_row()
                    .flex_1()
                    .min_h_0()
                    .w_full()
                    .child(self.render_sidebar(window, cx))
                    .child(center)
                    .child(self.render_rail(window, cx)),
            )
            .child(self.render_statusbar(window, cx));

        if let Some(toast) = self.render_toast(cx) {
            root = root.child(toast);
        }
        if let Some(menu) = self.render_menu(window, cx) {
            root = root.child(menu);
        }
        if let Some(dialog) = self.render_dialog(window, cx) {
            root = root.child(dialog);
        }
        root
    }
}

// ---------------------------------------------------------------------- 工具函数

pub fn elide(text: &str, limit: usize) -> String {
    let chars: Vec<char> = text.chars().collect();
    if chars.len() <= limit {
        return text.to_string();
    }
    if limit <= 1 {
        return "…".to_string();
    }
    let tail: String = chars[chars.len() - (limit - 1)..].iter().collect();
    format!("…{tail}")
}

pub fn elide_middle(text: &str, limit: usize) -> String {
    let chars: Vec<char> = text.chars().collect();
    let n = chars.len();
    if n <= limit {
        return text.to_string();
    }
    if limit <= 2 {
        return "…".to_string();
    }
    let keep = limit - 1;
    let head = (keep + 1) / 2;
    let tail = keep - head;
    let h: String = chars[..head].iter().collect();
    let t: String = chars[n - tail..].iter().collect();
    format!("{h}…{t}")
}

/// Win32 窗口图标相关 API（仅 Windows 使用）。
#[cfg(target_os = "windows")]
mod win_icon {
    use core::ffi::c_void;
    #[link(name = "user32")]
    unsafe extern "system" {
        pub fn GetSystemMetrics(n_index: i32) -> i32;
        pub fn LoadImageW(
            h_inst: *mut c_void,
            name: *const u16,
            typ: u32,
            cx: i32,
            cy: i32,
            flags: u32,
        ) -> *mut c_void;
        pub fn SendMessageW(hwnd: *mut c_void, msg: u32, wparam: usize, lparam: isize) -> isize;
    }
    #[link(name = "kernel32")]
    unsafe extern "system" {
        pub fn GetModuleHandleW(name: *const u16) -> *mut c_void;
    }
}

/// 给窗口设置图标：使用 exe 内嵌的图标资源（ID 1，来自 packaging/app.ico），
/// 保证任务栏、Alt+Tab 与窗口切换器中显示「编码转换工具」自己的图标。
pub fn apply_window_icon(window: &Window) {
    #[cfg(target_os = "windows")]
    {
        use raw_window_handle::RawWindowHandle;
        if let Ok(handle) = raw_window_handle::HasWindowHandle::window_handle(window) {
            if let RawWindowHandle::Win32(h) = handle.as_raw() {
                let hwnd = h.hwnd.get() as *mut core::ffi::c_void;
                unsafe {
                    let hinst = win_icon::GetModuleHandleW(core::ptr::null());
                    let small_x = win_icon::GetSystemMetrics(49); // SM_CXSMICON
                    let small_y = win_icon::GetSystemMetrics(50); // SM_CYSMICON
                    let big_x = win_icon::GetSystemMetrics(11); // SM_CXICON
                    let big_y = win_icon::GetSystemMetrics(12); // SM_CYICON
                    let name = 1usize as *const u16; // MAKEINTRESOURCEW(1)
                    let image_icon = 1u32; // IMAGE_ICON
                    let hsmall = win_icon::LoadImageW(hinst, name, image_icon, small_x, small_y, 0);
                    let hbig = win_icon::LoadImageW(hinst, name, image_icon, big_x, big_y, 0);
                    if !hsmall.is_null() {
                        win_icon::SendMessageW(hwnd, 0x0080, 0, hsmall as isize); // WM_SETICON, ICON_SMALL
                    }
                    if !hbig.is_null() {
                        win_icon::SendMessageW(hwnd, 0x0080, 1, hbig as isize); // WM_SETICON, ICON_BIG
                    }
                }
            }
        }
    }
    #[cfg(not(target_os = "windows"))]
    {
        let _ = window;
    }
}

/// 切换窗口最大化 / 还原（GPUI 0.3 的 `zoom_window()` 只会最大化，不会还原）。
pub fn toggle_window_maximize(window: &Window) {
    #[cfg(target_os = "windows")]
    {
        use raw_window_handle::RawWindowHandle;
        unsafe extern "system" {
            fn ShowWindowAsync(hwnd: *mut core::ffi::c_void, n_cmd_show: i32) -> i32;
        }
        if let Ok(handle) = raw_window_handle::HasWindowHandle::window_handle(window) {
            if let RawWindowHandle::Win32(h) = handle.as_raw() {
                let hwnd = h.hwnd.get() as *mut core::ffi::c_void;
                // SW_RESTORE = 9, SW_MAXIMIZE = 3；用异步版本，避免在事件处理中重入 WM_SIZE/重绘。
                let cmd = if window.is_maximized() { 9 } else { 3 };
                unsafe {
                    ShowWindowAsync(hwnd, cmd);
                }
            }
        }
    }
    #[cfg(not(target_os = "windows"))]
    {
        window.zoom_window();
    }
}

pub fn open_in_default(path: &str) -> Result<(), String> {
    #[cfg(target_os = "windows")]
    {
        std::process::Command::new("cmd")
            .args(["/C", "start", "", path])
            .spawn()
            .map(|_| ())
            .map_err(|e| e.to_string())
    }
    #[cfg(not(target_os = "windows"))]
    {
        let _ = path;
        Err("当前平台不支持".to_string())
    }
}

pub fn open_in_notepad(path: &str) -> Result<(), String> {
    #[cfg(target_os = "windows")]
    {
        std::process::Command::new("notepad.exe")
            .arg(path)
            .spawn()
            .map(|_| ())
            .map_err(|e| e.to_string())
    }
    #[cfg(not(target_os = "windows"))]
    {
        let _ = path;
        Err("「用记事本打开」仅支持 Windows".to_string())
    }
}

fn parse_auto_script() -> Vec<(u64, String)> {
    let Ok(raw) = std::env::var("ET_AUTO") else {
        return Vec::new();
    };
    let mut out = Vec::new();
    for part in raw.split(';') {
        let part = part.trim();
        if part.is_empty() {
            continue;
        }
        if let Some((ms, cmd)) = part.split_once(':') {
            if let Ok(at) = ms.trim().parse::<u64>() {
                out.push((at, cmd.trim().to_string()));
                continue;
            }
        }
        let last = out.last().map(|(t, _)| *t).unwrap_or(0);
        out.push((last + 300, part.to_string()));
    }
    out
}

pub fn run() {
    application().run(|cx: &mut App| {
        crate::text_input::bind_keys(cx);
        bind_app_keys(cx);
        crate::core::log::info("app", "启动 编码转换工具 (DPI 感知: per-monitor-v2)");
        crate::core::log::info("app", "已启用文件拖拽打开");
        let bounds = Bounds::centered(None, size(px(1324.0), px(784.0)), cx);
        let options = WindowOptions {
            titlebar: Some(TitlebarOptions {
                title: Some("编码转换工具 v4.4.0".into()),
                appears_transparent: true,
                ..Default::default()
            }),
            window_bounds: Some(WindowBounds::Windowed(bounds)),
            window_min_size: Some(size(px(760.0), px(480.0))),
            focus: true,
            ..Default::default()
        };
        cx.open_window(options, |window, cx| {
            apply_window_icon(window);
            let view = cx.new(|cx| AppView::new(cx));
            let handle = view.read(cx).focus_handle.clone();
            window.focus(&handle, cx);
            view
        })
        .detach_and_log_err(cx);
        cx.activate(true);
    });
}
