//! 弹出菜单（菜单栏、更多、行右键、最近全部）与动作分发。

use gpui::prelude::*;
use gpui::{
    AnyElement, BoxShadow, Context, Div, MouseButton, Rgba, SharedString, Window, div,
    px,
};

use super::app::{AppView, Page, StatusKind, elide};
use super::theme::*;

#[derive(Clone, Copy, PartialEq, Eq, Debug)]
pub enum MenuKind {
    Bar(u8),
    More,
    RowContext,
    RecentAll,
}

pub struct MenuState {
    pub kind: MenuKind,
    pub x: f32,
    pub y: f32,
    pub row_key: Option<String>,
}

#[derive(Clone, Debug)]
pub enum MenuAction {
    OpenFile,
    AddFiles,
    AddFolder,
    OpenRecent(String),
    ClearRecent,
    Quit,
    ToggleLog,
    RefreshLog,
    ClearLog,
    OpenLogDir,
    OpenUserDir,
    About,
    RowPreview(String),
    RowDetail(String),
    RowAutoNumber(String),
    RowRetry(String),
    RowClearOverride(String),
    FullText,
    OpenDefault,
    OpenNotepad,
    ExportReport,
}

enum Entry {
    Section(String),
    Sep,
    Item { label: String, shortcut: Option<&'static str>, enabled: bool, action: Option<MenuAction> },
}

fn item(label: impl Into<String>, shortcut: Option<&'static str>, enabled: bool, action: MenuAction) -> Entry {
    Entry::Item { label: label.into(), shortcut, enabled, action: Some(action) }
}

fn disabled(label: impl Into<String>) -> Entry {
    Entry::Item { label: label.into(), shortcut: None, enabled: false, action: None }
}

impl AppView {
    pub fn open_recent_menu(&mut self, cx: &mut Context<Self>) {
        self.close_menu();
        self.menu = Some(MenuState { kind: MenuKind::RecentAll, x: 140.0, y: 320.0, row_key: None });
        cx.notify();
    }

    pub fn preview_more_menu(&mut self, cx: &mut Context<Self>) {
        self.close_menu();
        let x = (self.window_width - 250.0).max(8.0);
        let y = 250.0;
        self.menu = Some(MenuState { kind: MenuKind::More, x, y, row_key: None });
        cx.notify();
    }

    pub fn open_row_menu(&mut self, key: String, x: f32, y: f32, cx: &mut Context<Self>) {
        self.close_menu();
        self.menu_row = Some(key.clone());
        self.menu = Some(MenuState { kind: MenuKind::RowContext, x, y, row_key: Some(key) });
        cx.notify();
    }

    fn menu_entries(&self, state: &MenuState) -> (Vec<Entry>, f32) {
        match state.kind {
            MenuKind::Bar(0) => {
                let mut e = vec![Entry::Section("最近打开".into())];
                if self.recent.is_empty() {
                    e.push(disabled("（暂无）"));
                    e.push(Entry::Sep);
                } else {
                    for p in self.recent.iter().take(10) {
                        let label = crate::core::recent::format_recent_label(p, 48);
                        e.push(item(label, None, true, MenuAction::OpenRecent(p.clone())));
                    }
                    e.push(Entry::Sep);
                    e.push(item("清除最近记录", None, true, MenuAction::ClearRecent));
                    e.push(Entry::Sep);
                }
                let open_label = match self.page {
                    Page::Preview => "打开文本文件…",
                    Page::Rename => "添加文件到任务…",
                    Page::BatchText => "添加文件到批量修复…",
                };
                e.push(item(open_label, Some("Ctrl+O"), true, MenuAction::OpenFile));
                e.push(Entry::Sep);
                e.push(item("退出", Some("Ctrl+Q"), true, MenuAction::Quit));
                (e, 250.0)
            }
            MenuKind::Bar(1) => {
                let e = vec![
                    Entry::Section("日志".into()),
                    item("显示 / 隐藏运行日志", Some("Ctrl+L"), true, MenuAction::ToggleLog),
                    item("刷新日志", None, true, MenuAction::RefreshLog),
                    item("清空日志", None, true, MenuAction::ClearLog),
                    Entry::Sep,
                    Entry::Section("目录".into()),
                    item("打开日志目录", None, true, MenuAction::OpenLogDir),
                    item("打开用户数据目录", None, true, MenuAction::OpenUserDir),
                ];
                (e, 240.0)
            }
            MenuKind::Bar(2) => {
                let e = vec![item("关于", Some("F1"), true, MenuAction::About)];
                (e, 210.0)
            }
            MenuKind::More => {
                let idle = !self.is_busy();
                let has_codec = idle && self.pv.path.is_some() && !self.pv.selected_codec.is_empty();
                let has_file = idle && self.pv.path.is_some();
                let e = vec![
                    Entry::Section("预览".into()),
                    item("用此编码显示全文", None, has_codec, MenuAction::FullText),
                    Entry::Section("系统".into()),
                    item("在默认程序中打开", None, has_file, MenuAction::OpenDefault),
                    item("用记事本打开", None, has_file, MenuAction::OpenNotepad),
                    Entry::Sep,
                    item(
                        "导出诊断报告",
                        None,
                        has_file && !self.pv.results.is_empty(),
                        MenuAction::ExportReport,
                    ),
                ];
                (e, 210.0)
            }
            MenuKind::RecentAll => {
                let mut e = vec![Entry::Section("最近打开".into())];
                if self.recent.is_empty() {
                    e.push(disabled("（暂无）"));
                } else {
                    for p in self.recent.iter() {
                        e.push(item(
                            crate::core::recent::format_recent_label(p, 60),
                            None,
                            true,
                            MenuAction::OpenRecent(p.clone()),
                        ));
                    }
                }
                e.push(Entry::Sep);
                e.push(item("清除最近记录", None, !self.recent.is_empty(), MenuAction::ClearRecent));
                (e, 280.0)
            }
            MenuKind::RowContext => {
                let mut e = Vec::new();
                let Some(key) = state.row_key.clone() else {
                    return (e, 200.0);
                };
                let Some(row) = self.wb.rows.iter().find(|r| r.key == key).cloned() else {
                    return (e, 200.0);
                };
                e.push(Entry::Section(elide(&row.name, 30)));
                match row.category.as_str() {
                    "ready" => {
                        e.push(item("预览诊断", None, true, MenuAction::RowPreview(key.clone())));
                    }
                    "conflict" => {
                        e.push(item("自动编号避让", None, true, MenuAction::RowAutoNumber(key.clone())));
                        e.push(item("查看详情", None, true, MenuAction::RowDetail(key.clone())));
                    }
                    "failed" => {
                        e.push(item("预览诊断", None, true, MenuAction::RowPreview(key.clone())));
                        e.push(item("查看详情", None, true, MenuAction::RowDetail(key.clone())));
                    }
                    "exec_failed" => {
                        e.push(item("重试执行", None, true, MenuAction::RowRetry(key.clone())));
                        e.push(item("查看详情", None, true, MenuAction::RowDetail(key.clone())));
                    }
                    _ => {
                        e.push(item("查看详情", None, true, MenuAction::RowDetail(key.clone())));
                    }
                }
                if row.override_codec.is_some() {
                    e.push(Entry::Sep);
                    let display = row
                        .override_codec
                        .as_deref()
                        .map(crate::core::encodings::display_name)
                        .unwrap_or_default();
                    e.push(item(
                        format!("恢复跟随全局源编码（当前 {display}）"),
                        None,
                        true,
                        MenuAction::RowClearOverride(key.clone()),
                    ));
                }
                (e, 200.0)
            }
            MenuKind::Bar(_) => (Vec::new(), 200.0),
        }
    }

    pub fn render_menu(&mut self, _window: &mut Window, cx: &mut Context<Self>) -> Option<AnyElement> {
        let state = self.menu.as_ref()?;
        let kind = state.kind;
        let x = state.x;
        let y = state.y;
        let (entries, width) = self.menu_entries(state);

        let mut panel = div()
            .absolute()
            .left(px(x))
            .top(px(y))
            .w(px(width))
            .py(px(4.0))
            .rounded(px(10.0))
            .bg(BG_CARD)
            .border_1()
            .border_color(BORDER)
            .shadow(vec![BoxShadow::new(px(0.0), px(6.0), Rgba { r: 0.0, g: 0.0, b: 0.0, a: 0.16 }.into())])
            .on_mouse_down(
                MouseButton::Left,
                cx.listener(|_this, _ev, _window, cx| {
                    cx.stop_propagation();
                }),
            );

        for entry in entries {
            match entry {
                Entry::Section(title) => {
                    panel = panel.child(
                        div()
                            .px(px(12.0))
                            .pt(px(6.0))
                            .pb(px(2.0))
                            .text_size(px(10.67))
                            .line_height(px(14.0))
                            .font_weight(gpui::FontWeight::BOLD)
                            .text_color(TEXT_FAINT)
                            .child(title),
                    );
                }
                Entry::Sep => {
                    panel = panel.child(div().mx(px(8.0)).my(px(4.0)).h(px(1.0)).bg(BORDER_LIGHT));
                }
                Entry::Item { label, shortcut, enabled, action } => {
                    let mut row = div()
                        .flex()
                        .items_center()
                        .flex_none()
                        .h(px(30.0))
                        .px(px(12.0))
                        .gap(px(16.0))
                        .text_size(px(F_SMALL))
                        .line_height(px(17.0));
                    row = if enabled {
                        row.text_color(TEXT_PRIMARY).cursor_pointer().hover(|s| s.bg(BG_SUBTLE))
                    } else {
                        row.text_color(TEXT_FAINT)
                    };
                    if let Some(action) = action.filter(|_| enabled) {
                        row = row.on_mouse_down(gpui::MouseButton::Left, cx.listener(move |this, ev: &gpui::MouseDownEvent, window, cx| {
                            cx.stop_propagation();
                            let _ = ev;
                            this.run_menu_action(action.clone(), window, cx);
                        }));
                    }
                    row = row.child(div().flex_1().min_w_0().truncate().child(label));
                    if let Some(sc) = shortcut {
                        row = row.child(
                            div()
                                .flex_none()
                                .text_color(TEXT_FAINT)
                                .child(SharedString::from(sc)),
                        );
                    }
                    panel = panel.child(row);
                }
            }
        }
        let _ = kind;
        Some(panel.into_any_element())
    }

    pub fn run_menu_action(&mut self, action: MenuAction, window: &mut Window, cx: &mut Context<Self>) {
        self.close_menu();
        match action {
            MenuAction::OpenFile => self.shortcut_open_file(cx),
            MenuAction::AddFiles => self.rename_pick_files(cx),
            MenuAction::AddFolder => self.rename_pick_folder(cx),
            MenuAction::OpenRecent(path) => self.preview_open_recent_path(&path, cx),
            MenuAction::ClearRecent => {
                self.recent = crate::core::recent::clear_recent(None);
                self.set_ok("已清除最近文件记录");
            }
            MenuAction::Quit => self.quit_app(cx),
            MenuAction::ToggleLog => self.toggle_log(cx),
            MenuAction::RefreshLog => {
                self.log_text = crate::core::log::read_tail(300, None);
            }
            MenuAction::ClearLog => {
                crate::core::log::clear_log(None);
                self.log_text = crate::core::log::read_tail(300, None);
            }
            MenuAction::OpenLogDir => self.open_log_dir(cx),
            MenuAction::OpenUserDir => {
                let dir = crate::core::config::get_user_dir();
                if let Err(e) = super::app::open_in_default(&dir.to_string_lossy()) {
                    self.show_message_dialog(
                        cx,
                        "打开失败",
                        format!("无法打开目录：\n{}\n\n{e}", dir.display()),
                        None,
                        StatusKind::Error,
                    );
                }
            }
            MenuAction::About => self.show_about(window, cx),
            MenuAction::RowPreview(key) => self.rename_row_action(&key, cx),
            MenuAction::RowDetail(key) => self.rename_row_detail(&key, cx),
            MenuAction::RowAutoNumber(key) => self.rename_resolve_conflict(&key, cx),
            MenuAction::RowRetry(key) => self.rename_retry_row(&key, cx),
            MenuAction::RowClearOverride(key) => self.rename_clear_override(&key, cx),
            MenuAction::FullText => self.preview_show_full(cx),
            MenuAction::OpenDefault => self.preview_open_external(false, cx),
            MenuAction::OpenNotepad => self.preview_open_external(true, cx),
            MenuAction::ExportReport => self.preview_export_report(window, cx),
        }
        cx.notify();
    }
}

/// 菜单行文字颜色（保留给后续扩展）。
#[allow(dead_code)]
fn _menu_text_color() -> Rgba {
    TEXT_PRIMARY
}

#[allow(dead_code)]
fn _menu_div() -> Div {
    div()
}
