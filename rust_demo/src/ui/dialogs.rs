//! 应用内模态对话框：消息框 / 确认框 / 另存为（转码保存）/ 自定义编码，以及关于与另存为流程。

use gpui::prelude::*;
use gpui::{
    AnyElement, BoxShadow, Context, Div, Focusable as _, MouseButton, Rgba, ScrollHandle,
    SharedString, Window, div, px,
};

use super::app::{AppView, StatusKind};
use super::theme::*;
use super::widgets::{self, BtnKind};
use crate::core::encodings::display_name;

pub const PRESETS: &[(&str, &str, &str)] = &[
    ("Shift_JIS → GBK", "shift_jis", "gbk"),
    ("GBK → Shift_JIS", "gbk", "shift_jis"),
    ("GBK → UTF-8", "gbk", "utf-8"),
    ("Shift_JIS → UTF-8", "shift_jis", "utf-8"),
    ("latin-1 → UTF-8", "latin-1", "utf-8"),
];

#[derive(Clone, Copy, PartialEq, Eq, Debug)]
pub enum ConfirmAction {
    None,
    SaveLossy,
    OverwriteSave,
    FullText,
    CopyText,
    SaveSoft,
    ExecuteRename,
    BatchTextApply,
}

pub struct MessageDialog {
    pub title: String,
    pub message: String,
    pub details: Option<String>,
    pub kind: StatusKind,
    pub cancel_label: Option<&'static str>,
    pub confirm_label: &'static str,
    pub confirm: ConfirmAction,
    pub details_scroll: ScrollHandle,
    /// 是否显示「导出预演报告…」按钮（执行前预演对话框）
    pub export_preview: bool,
}

#[derive(Clone)]
pub struct SaveDialog {
    pub path: String,
    pub encoding: String,
    pub newline: String, // keep | LF | CRLF
    pub write_bom: bool,
    pub backup: bool,
}

#[derive(Clone)]
pub struct CustomDialog {
    pub src: String,
    pub dst: String,
    pub preset: usize, // 0 = 选择常用组合…；1..=PRESETS.len()
}

pub enum DialogState {
    Message(MessageDialog),
    Save(SaveDialog),
    Custom(CustomDialog),
    /// 方案规则管理（扩展名 / 目录 → 编码方案）
    Rules,
}

#[derive(Clone)]
pub struct SaveCtx {
    pub codec: String,
    pub full_text: String,
    pub introduced: usize,
    pub strict_ok: bool,
    pub err_offset: usize,
    pub err_reason: String,
}

pub fn bom_forced(codec: &str) -> bool {
    codec == "utf-8-sig"
}

pub fn bom_allowed(codec: &str) -> bool {
    matches!(
        codec,
        "utf-8" | "utf-8-sig" | "utf-16" | "utf-16-le" | "utf-16-be" | "utf-32"
    )
}

impl AppView {
    pub fn show_message_dialog(
        &mut self,
        cx: &mut Context<Self>,
        title: impl Into<String>,
        message: impl Into<String>,
        details: Option<String>,
        kind: StatusKind,
    ) {
        self.close_menu();
        self.add_menu_open = false;
        self.open_select = None;
        self.dialog = Some(DialogState::Message(MessageDialog {
            title: title.into(),
            message: message.into(),
            details,
            kind,
            cancel_label: None,
            confirm_label: "确定",
            confirm: ConfirmAction::None,
            details_scroll: ScrollHandle::new(),
            export_preview: false,
        }));
        self.dialog_focused = false;
        cx.notify();
    }

    pub fn show_confirm_dialog(
        &mut self,
        cx: &mut Context<Self>,
        title: impl Into<String>,
        message: impl Into<String>,
        cancel_label: Option<&'static str>,
        confirm_label: &'static str,
        kind: StatusKind,
        confirm: ConfirmAction,
    ) {
        self.show_confirm_dialog_details(cx, title, message, None, cancel_label, confirm_label, kind, confirm);
    }

    /// 带详情区（可滚动预演文本）的确认对话框。
    pub fn show_confirm_dialog_details(
        &mut self,
        cx: &mut Context<Self>,
        title: impl Into<String>,
        message: impl Into<String>,
        details: Option<&str>,
        cancel_label: Option<&'static str>,
        confirm_label: &'static str,
        kind: StatusKind,
        confirm: ConfirmAction,
    ) {
        self.close_menu();
        self.add_menu_open = false;
        self.open_select = None;
        self.dialog = Some(DialogState::Message(MessageDialog {
            title: title.into(),
            message: message.into(),
            details: details.map(|d| d.to_string()),
            kind,
            cancel_label,
            confirm_label,
            confirm,
            details_scroll: ScrollHandle::new(),
            export_preview: false,
        }));
        self.dialog_focused = false;
        cx.notify();
    }

    pub fn show_about(&mut self, _window: &mut Window, cx: &mut Context<Self>) {
        let details = "零第三方依赖的批量文件名编码转换与文本乱码诊断工具。\n\n\
工作区说明\n\
· 文件名转换：按文件名自动识别候选编码方案，扫描预览、勾选审核后一键重命名，并支持随时撤销。\n\
· 文本诊断：打开文本文件，自动探测编码并给出候选评分，可高亮可疑字符、另存为其他编码或导出诊断报告。\n\n\
拖拽分发\n\
· 拖入单个文本文件：进入文本诊断并立即开始探测。\n\
· 拖入其他文件或文件夹：添加到文件名转换任务。\n\n\
快捷键\n\
· Ctrl+O  打开 / 添加文件\n\
· Ctrl+1 / Ctrl+2  切换「文件名转换」/「文本诊断」\n\
· Ctrl+L  显示 / 隐藏运行日志\n\
· F5  刷新（重新探测 / 重新识别编码方案）\n\
· F1  关于\n\
· Ctrl+Q  退出\n\
· Esc  关闭菜单 / 取消对话框 / 取消当前任务"
            .to_string();
        self.show_message_dialog(cx, "关于", "编码转换工具 v4.4.0", Some(details), StatusKind::Idle);
    }

    pub fn close_dialog(&mut self, cx: &mut Context<Self>) {
        self.dialog = None;
        self.open_select = None;
        self.dialog_focused = false;
        self.focus_aux_next = false;
        cx.notify();
    }

    pub fn dialog_cancel_silent(&mut self, cx: &mut Context<Self>) {
        if let Some(DialogState::Message(m)) = &self.dialog {
            if m.confirm == ConfirmAction::SaveLossy {
                self.dialog = None;
                self.set_warn("已取消另存为");
                self.dialog_focused = false;
                cx.notify();
                return;
            }
        }
        if let Some(DialogState::Save(_)) = &self.dialog {
            self.dialog = None;
            self.set_warn("已取消另存为");
            self.dialog_focused = false;
            cx.notify();
            return;
        }
        self.close_dialog(cx);
    }

    pub fn dialog_cancel(&mut self, window: &mut Window, cx: &mut Context<Self>) {
        self.dialog_cancel_silent(cx);
        let h = self.focus_handle.clone();
        window.focus(&h, cx);
    }

    pub fn on_aux_changed(&mut self, text: &str, cx: &mut Context<Self>) {
        if let Some(DialogState::Save(s)) = &mut self.dialog {
            s.path = text.to_string();
            cx.notify();
        }
    }

    pub fn on_aux_enter(&mut self, cx: &mut Context<Self>) {
        match &self.dialog {
            Some(DialogState::Save(_)) => {
                self.save_dialog_submit(cx);
            }
            Some(DialogState::Message(_)) => {
                self.dialog_confirm_no_window(cx);
            }
            _ => {}
        }
    }

    pub fn dialog_confirm(&mut self, window: &mut Window, cx: &mut Context<Self>) {
        self.dialog_confirm_no_window(cx);
        let _ = window;
    }

    pub fn dialog_confirm_no_window(&mut self, cx: &mut Context<Self>) {
        let Some(state) = self.dialog.take() else {
            return;
        };
        self.open_select = None;
        match state {
            DialogState::Message(m) => {
                self.dialog_focused = false;
                match m.confirm {
                    ConfirmAction::None => {}
                    ConfirmAction::SaveLossy => {
                        if let Some(ctx) = self.save_ctx.clone() {
                            let path = self.default_save_path(&ctx.codec, "utf-8");
                            self.open_save_dialog(path, false, cx);
                        }
                    }
                    ConfirmAction::OverwriteSave => {
                        if let Some(sd) = self.pending_overwrite.take() {
                            self.perform_save(&sd, cx);
                        }
                    }
                    ConfirmAction::FullText => {
                        if let (Some(path), code) = (self.pv.path.clone(), self.pv.selected_codec.clone()) {
                            self.preview_show_full_inner(&path, &code, cx);
                        }
                    }
                    ConfirmAction::CopyText => {
                        if let (Some(path), code) = (self.pv.path.clone(), self.pv.selected_codec.clone()) {
                            self.preview_copy_inner(&path, &code, cx);
                        }
                    }
                    ConfirmAction::SaveSoft => {
                        self.preview_save_as_core(cx);
                    }
                    ConfirmAction::ExecuteRename => {
                        self.rename_execute_now(cx);
                    }
                    ConfirmAction::BatchTextApply => {
                        self.batch_apply_now(cx);
                    }
                }
            }
            DialogState::Save(sd) => {
                if sd.path.trim().is_empty() {
                    self.set_warn("目标路径不能为空。");
                    self.show_toast(cx, "目标路径不能为空。", StatusKind::Warning, None, 3000);
                    self.dialog = Some(DialogState::Save(sd));
                    cx.notify();
                    return;
                }
                let same_path = self
                    .pv
                    .path
                    .as_ref()
                    .map(|p| crate::core::renamer::norm_key(p) == crate::core::renamer::norm_key(&sd.path))
                    .unwrap_or(false);
                if same_path && !sd.backup {
                    self.pending_overwrite = Some(sd);
                    self.show_confirm_dialog(
                        cx,
                        "覆盖确认",
                        "目标路径与原文件相同，且未勾选备份。\n保存后原内容将无法恢复，是否继续？",
                        Some("取消"),
                        "继续保存",
                        StatusKind::Warning,
                        ConfirmAction::OverwriteSave,
                    );
                    return;
                }
                self.dialog_focused = false;
                self.perform_save(&sd, cx);
            }
            DialogState::Custom(cd) => {
                self.dialog_focused = false;
                self.custom_apply(&cd.src, &cd.dst, cx);
            }
            DialogState::Rules => {
                self.dialog_focused = false;
            }
        }
        cx.notify();
    }

    // ---------------------------------------------------------------- 另存为流程

    pub fn default_save_path(&self, _codec: &str, target: &str) -> String {
        let Some(src) = &self.pv.path else {
            return String::new();
        };
        let p = std::path::Path::new(src);
        let stem = p.file_stem().map(|s| s.to_string_lossy().into_owned()).unwrap_or_default();
        let suffix = p.extension().map(|e| format!(".{}", e.to_string_lossy())).unwrap_or_default();
        let compact: String = target.chars().filter(|c| *c != '-').collect();
        let name = format!("{stem}_{compact}{suffix}");
        match p.parent() {
            Some(dir) if !dir.as_os_str().is_empty() => dir.join(name).to_string_lossy().into_owned(),
            _ => name,
        }
    }

    pub fn preview_save_as(&mut self, window: &mut Window, cx: &mut Context<Self>) {
        if self.is_busy() {
            return;
        }
        if self.pv.path.is_none() || self.pv.selected_codec.is_empty() {
            self.set_warn("请先打开文件并在左侧选择一种编码");
            self.show_toast(cx, "请先打开文件并在左侧选择一种编码", StatusKind::Warning, None, 3000);
            cx.notify();
            return;
        }
        if !self.guard_full_read("转码保存", cx) {
            return;
        }
        self.preview_save_as_core(cx);
        let handle = self.aux_input.read(cx).focus_handle(cx);
        window.focus(&handle, cx);
    }

    pub fn preview_save_as_core(&mut self, cx: &mut Context<Self>) {
        if self.is_busy() {
            return;
        }
        let (Some(path), codec) = (self.pv.path.clone(), self.pv.selected_codec.clone()) else {
            self.set_warn("请先打开文件并在左侧选择一种编码");
            self.show_toast(cx, "请先打开文件并在左侧选择一种编码", StatusKind::Warning, None, 3000);
            cx.notify();
            return;
        };
        if codec.is_empty() {
            self.set_warn("请先打开文件并在左侧选择一种编码");
            self.show_toast(cx, "请先打开文件并在左侧选择一种编码", StatusKind::Warning, None, 3000);
            cx.notify();
            return;
        }
        self.set_status("正在对全文件做无损解码预检…", StatusKind::Busy);
        let data = match crate::core::textio::read_all(&path) {
            Ok(d) => d,
            Err(e) => {
                self.set_status(format!("转码预检失败：{e}"), StatusKind::Error);
                self.show_toast(cx, format!("转码预检失败：{e}"), StatusKind::Error, None, 5000);
                cx.notify();
                return;
            }
        };
        let (text, strict_ok, err_offset, err_reason) = match crate::core::codec::decode_strict(&codec, &data) {
            Ok(t) => (t, true, 0usize, String::new()),
            Err(e) => (crate::core::codec::decode_replace(&codec, &data), false, e.offset, e.reason),
        };
        let replacements = text.matches('\u{FFFD}').count();
        let introduced = if strict_ok { 0 } else { replacements };
        self.save_ctx = Some(SaveCtx {
            codec: codec.clone(),
            full_text: text,
            introduced,
            strict_ok,
            err_offset,
            err_reason: err_reason.clone(),
        });
        if !strict_ok {
            let message = format!(
                "全文件严格解码失败：字节 {}，原因：{}。\n\n预计写入 {} 个替换字符（U+FFFD）。继续保存会用占位符替代无法解码的字节，原文件仍会保留备份。\n\n是否继续？",
                err_offset, err_reason, introduced
            );
            self.show_confirm_dialog(
                cx,
                "有损转换确认",
                message,
                Some("取消"),
                "继续保存",
                StatusKind::Warning,
                ConfirmAction::SaveLossy,
            );
            cx.notify();
            return;
        }
        let path_default = self.default_save_path(&codec, "utf-8");
        self.open_save_dialog(path_default, false, cx);
    }

    pub fn open_save_dialog(&mut self, path: String, _need_focus: bool, cx: &mut Context<Self>) {
        self.close_menu();
        self.open_select = None;
        let codec = self.pv.selected_codec.clone();
        let encoding = if codec.is_empty() { "utf-8".to_string() } else { "utf-8".to_string() };
        let write_bom = bom_forced(&encoding);
        self.aux_input.update(cx, |input, cx| {
            input.set_placeholder("目标路径", cx);
            input.set_value(path.clone(), cx);
        });
        self.dialog = Some(DialogState::Save(SaveDialog {
            path,
            encoding,
            newline: "keep".into(),
            write_bom,
            backup: true,
        }));
        self.dialog_focused = false;
        self.focus_aux_next = true;
        cx.notify();
    }

    pub fn perform_save(&mut self, sd: &SaveDialog, cx: &mut Context<Self>) {
        let Some(ctx) = self.save_ctx.clone() else {
            return;
        };
        let codec = crate::core::encodings::normalize(&sd.encoding);
        let write_bom = if bom_forced(&codec) {
            true
        } else if bom_allowed(&codec) {
            sd.write_bom
        } else {
            false
        };
        self.set_status("正在转码保存（备份 + 原子写）…", StatusKind::Busy);
        match crate::core::textio::save_text(&ctx.full_text, &sd.path, &codec, write_bom, &sd.newline, sd.backup) {
            Ok(saved) => {
                let saved_text = crate::core::textio::read_full_text(&saved.saved_path, &saved.encoding).unwrap_or_default();
                let extra = saved_text.matches('\u{FFFD}').count().saturating_sub(ctx.full_text.matches('\u{FFFD}').count());
                let backup_flag = if sd.backup { "1" } else { "0" };
                self.log_info(&format!(
                    "另存为完成: {} ({}, {} bytes, backup={}, verify_top=0, extra_fffd={})",
                    saved.saved_path, saved.encoding, saved.bytes_written, backup_flag, extra
                ));
                let mut msg = format!(
                    "已保存为 {}（{} 字节），正在重新探测…",
                    saved.encoding, saved.bytes_written
                );
                if extra > 0 {
                    msg.push_str(" 注意：输出中出现额外 U+FFFD，请检查目标文件");
                }
                let kind = if extra > 0 { StatusKind::Warning } else { StatusKind::Success };
                self.set_status(msg.clone(), kind);
                self.show_toast(cx, msg, kind, None, 4500);
                let saved_path = saved.saved_path.clone();
                let saved_codec = saved.encoding.clone();
                let had_return = self.pv.return_context.is_some();
                if had_return {
                    self.preview_start_probe(&saved_path, Some(&saved_codec), Some("rename"), Some(&saved_codec), cx);
                } else {
                    self.preview_start_probe(&saved_path, Some(&saved_codec), None, None, cx);
                }
                self.pv.delivered = true;
            }
            Err(e) => {
                self.log_error(&format!("另存为失败: {} ({})", sd.path, e));
                self.set_status(format!("保存失败：{e}"), StatusKind::Error);
                self.show_toast(cx, format!("保存失败：{e}"), StatusKind::Error, None, 5000);
            }
        }
        cx.notify();
    }

    pub fn save_dialog_submit(&mut self, cx: &mut Context<Self>) {
        // 从 aux 输入框读取最新路径
        let path = self.aux_input.read(cx).content.to_string();
        if let Some(DialogState::Save(s)) = &mut self.dialog {
            s.path = path;
        }
        self.dialog_confirm_no_window(cx);
    }

    // ---------------------------------------------------------------- 自定义编码

    pub fn custom_apply(&mut self, src_in: &str, dst_in: &str, cx: &mut Context<Self>) {
        let src = crate::core::encodings::normalize(src_in);
        let dst = crate::core::encodings::normalize(dst_in);
        self.manual_encoding = true;
        self.wb.set_encoding(Some(&src), Some(&dst));
        self.set_ok(format!(
            "已设置自定义编码方案：{} → {}",
            crate::core::encodings::display_name(&src),
            crate::core::encodings::display_name(&dst)
        ));
        cx.notify();
    }

    // ---------------------------------------------------------------- 渲染

    fn dialog_panel(&self) -> Div {
        div()
            .flex()
            .flex_col()
            .bg(BG_CARD)
            .rounded(px(14.0))
            .border_1()
            .border_color(BORDER)
            .shadow(vec![BoxShadow::new(px(0.0), px(10.0), Rgba { r: 0.0, g: 0.0, b: 0.0, a: 0.22 }.into())])
            .overflow_hidden()
    }

    fn render_message_dialog(&mut self, m: &mut MessageDialog, cx: &mut Context<Self>) -> AnyElement {
        let width = if m.details.is_some() { 600.0 } else { 440.0 };
        let confirm_kind = if m.kind == StatusKind::Error { BtnKind::Danger } else { BtnKind::Primary };
        let title = m.title.clone();
        let message = m.message.clone();
        let details = m.details.clone();
        let confirm_label = m.confirm_label;
        let cancel_label = m.cancel_label;

        let mut panel = self
            .dialog_panel()
            .w(px(width))
            .child(
                div()
                    .flex()
                    .items_center()
                    .flex_none()
                    .h(px(40.0))
                    .px(px(18.0))
                    .border_b_1()
                    .border_color(BORDER_LIGHT)
                    .text_size(px(F_TITLE))
                    .font_weight(gpui::FontWeight::BOLD)
                    .text_color(TEXT_STRONG)
                    .child(title),
            )
            .child(
                div()
                    .px(px(18.0))
                    .pt(px(14.0))
                    .pb(px(4.0))
                    .text_size(px(F_SMALL))
                    .line_height(px(19.0))
                    .text_color(TEXT_PRIMARY)
                    .whitespace_normal()
                    .child(message),
            );

        if let Some(details) = &details {
            panel = panel.child(
                div()
                    .mx(px(18.0))
                    .my(px(10.0))
                    .rounded(px(12.0))
                    .bg(FIELD_BG)
                    .border_1()
                    .border_color(BORDER_LIGHT)
                    .overflow_hidden()
                    .child(
                        div()
                            .h(px(250.0))
                            .id("dlg-details")
                            .p(px(10.0))
                            .overflow_y_scroll()
                            .child(
                                div()
                                    .font_family(FONT_MONO)
                                    .text_size(px(F_MONO_SMALL))
                                    .line_height(px(18.0))
                                    .text_color(TEXT_PRIMARY)
                                    .whitespace_normal()
                                    .child(details.clone()),
                            ),
                    ),
            );
        }

        let mut buttons = div().flex().items_center().justify_end().flex_none().px(px(18.0)).pt(px(12.0)).pb(px(14.0)).gap(px(8.0));
        if m.export_preview {
            buttons = buttons.child(widgets::btn(
                "导出预演报告…",
                BtnKind::Secondary,
                12.0,
                5.0,
                true,
                true,
                cx.listener(|this, _ev: &gpui::MouseDownEvent, _window, cx| {
                    this.export_preview_report(cx);
                }),
            ));
        }
        let details_for_copy = details.clone();
        if details_for_copy.is_some() {
            buttons = buttons.child(widgets::btn(
                "复制详情",
                BtnKind::Secondary,
                14.0,
                5.0,
                true,
                true,
                cx.listener(move |_this, _ev: &gpui::MouseDownEvent, _window, cx| {
                    if let Some(d) = &details_for_copy {
                        cx.write_to_clipboard(gpui::ClipboardItem::new_string(d.clone()));
                    }
                }),
            ));
        }
        if let Some(cancel) = cancel_label {
            buttons = buttons.child(widgets::btn(
                cancel,
                BtnKind::Secondary,
                14.0,
                5.0,
                true,
                true,
                cx.listener(|this, _ev: &gpui::MouseDownEvent, window, cx| {
                    this.dialog_cancel(window, cx);
                }),
            ));
        }
        buttons = buttons.child(widgets::btn(
            confirm_label,
            confirm_kind,
            16.0,
            5.0,
            true,
            true,
            cx.listener(|this, _ev: &gpui::MouseDownEvent, _window, cx| {
                this.dialog_confirm_no_window(cx);
            }),
        ));
        panel.child(buttons).into_any_element()
    }

    fn select_box(&self, id: u8, label: String, open: bool, min_w: f32) -> Div {
        let mut el = div()
            .flex()
            .items_center()
            .flex_none()
            .h(px(32.0))
            .min_w(px(min_w))
            .px(px(10.0))
            .rounded(px(8.0))
            .bg(BG_CARD)
            .border_1()
            .border_color(if open { PRIMARY_SOFT_BORDER } else { BORDER_STRONG })
            .cursor_pointer()
            .text_size(px(F_SMALL))
            .line_height(px(17.0))
            .text_color(TEXT_PRIMARY)
            .child(div().flex_1().min_w_0().truncate().child(label))
            .child(widgets::icon(super::icons::CHEVRON_DOWN, 13.0, TEXT_MUTED));
        el = el.on_mouse_down(gpui::MouseButton::Left, 
            // 由调用方在外层包裹处理；这里仅保留 hover
            |_, _, _| {},
        );
        let _ = id;
        el.hover(|s| s.bg(BG_SUBTLE))
    }

    fn dropdown_list(&self, id: u8, options: Vec<(String, String)>, current: String, cx: &mut Context<Self>) -> gpui::Stateful<Div> {
        let mut list = div()
            .flex()
            .flex_col()
            .flex_none()
            .id("dlg-dropdown")
            .max_h(px(196.0))
            .overflow_y_scroll()
            .rounded(px(10.0))
            .bg(BG_CARD)
            .border_1()
            .border_color(BORDER)
            .shadow(vec![BoxShadow::new(px(0.0), px(4.0), Rgba { r: 0.0, g: 0.0, b: 0.0, a: 0.14 }.into())]);
        for (value, label) in options {
            let selected = value == current;
            let is_id = id;
            let val = value.clone();
            let mut row = div()
                .flex()
                .items_center()
                .flex_none()
                .h(px(28.0))
                .px(px(10.0))
                .text_size(px(F_SMALL))
                .line_height(px(17.0))
                .cursor_pointer()
                .hover(|s| s.bg(BG_SUBTLE));
            if selected {
                row = row.bg(PRIMARY_SOFT).text_color(PRIMARY_SOFT_FG).font_weight(gpui::FontWeight::BOLD);
            } else {
                row = row.text_color(TEXT_PRIMARY);
            }
            row = row.on_mouse_down(gpui::MouseButton::Left, cx.listener(move |this, _ev: &gpui::MouseDownEvent, _window, cx| {
                this.dialog_select(is_id, &val, cx);
            }));
            list = list.child(row.child(label));
        }
        list
    }

    pub fn dialog_select(&mut self, id: u8, value: &str, cx: &mut Context<Self>) {
        self.open_select = None;
        match id {
            0 => {
                if let Some(DialogState::Custom(c)) = &mut self.dialog {
                    c.src = value.to_string();
                    c.preset = 0;
                }
            }
            1 => {
                if let Some(DialogState::Custom(c)) = &mut self.dialog {
                    c.dst = value.to_string();
                    c.preset = 0;
                }
            }
            2 => {
                let idx: usize = value.parse().unwrap_or(0);
                if let Some(DialogState::Custom(c)) = &mut self.dialog {
                    c.preset = idx;
                    if idx >= 1 && idx <= PRESETS.len() {
                        c.src = PRESETS[idx - 1].1.to_string();
                        c.dst = PRESETS[idx - 1].2.to_string();
                    }
                }
            }
            3 => {
                if let Some(DialogState::Save(s)) = &mut self.dialog {
                    s.encoding = value.to_string();
                    let codec = crate::core::encodings::normalize(value);
                    if bom_forced(&codec) {
                        s.write_bom = true;
                    } else if !bom_allowed(&codec) {
                        s.write_bom = false;
                    }
                }
            }
            4 => {
                if let Some(DialogState::Save(s)) = &mut self.dialog {
                    s.newline = value.to_string();
                }
            }
            _ => {}
        }
        cx.notify();
    }

    fn toggle_select(&mut self, id: u8, cx: &mut Context<Self>) {
        self.open_select = if self.open_select == Some(id) { None } else { Some(id) };
        cx.notify();
    }

    fn render_custom_dialog(&mut self, cd: &mut CustomDialog, cx: &mut Context<Self>) -> AnyElement {
        let src_label = crate::core::encodings::display_name(&cd.src);
        let dst_label = crate::core::encodings::display_name(&cd.dst);
        let enc_opts: Vec<(String, String)> = crate::core::encodings::DIALOG_ENCODINGS
            .iter()
            .map(|c| (c.to_string(), crate::core::encodings::display_name(c)))
            .collect();
        let mut preset_opts: Vec<(String, String)> = vec![("0".into(), "选择常用组合…".into())];
        for (i, (label, _, _)) in PRESETS.iter().enumerate() {
            preset_opts.push(((i + 1).to_string(), label.to_string()));
        }
        let preset_label = if cd.preset >= 1 && cd.preset <= PRESETS.len() {
            PRESETS[cd.preset - 1].0.to_string()
        } else {
            "选择常用组合…".to_string()
        };
        let src_open = self.open_select == Some(0);
        let dst_open = self.open_select == Some(1);
        let preset_open = self.open_select == Some(2);

        let src_sel = self
            .select_box(0, src_label, src_open, 180.0)
            .w(px(270.0))
            .on_mouse_down(gpui::MouseButton::Left, cx.listener(|this, _ev: &gpui::MouseDownEvent, _window, cx| this.toggle_select(0, cx)));
        let dst_sel = self
            .select_box(1, dst_label, dst_open, 180.0)
            .w(px(270.0))
            .on_mouse_down(gpui::MouseButton::Left, cx.listener(
                |this, _ev: &gpui::MouseDownEvent, _window, cx| this.toggle_select(1, cx),
            ));
        let preset_sel = self
            .select_box(2, preset_label, preset_open, 300.0)
            .w(px(300.0))
            .on_mouse_down(gpui::MouseButton::Left, cx.listener(
                |this, _ev: &gpui::MouseDownEvent, _window, cx| this.toggle_select(2, cx),
            ));

        let mut panel = self
            .dialog_panel()
            .w(px(520.0))
            .child(
                div()
                    .flex()
                    .items_center()
                    .flex_none()
                    .h(px(40.0))
                    .px(px(18.0))
                    .border_b_1()
                    .border_color(BORDER_LIGHT)
                    .text_size(px(F_TITLE))
                    .font_weight(gpui::FontWeight::BOLD)
                    .text_color(TEXT_STRONG)
                    .child("自定义编码方案"),
            )
            .child(
                div()
                    .px(px(18.0))
                    .pt(px(12.0))
                    .pb(px(6.0))
                    .text_size(px(F_SMALL))
                    .line_height(px(18.0))
                    .text_color(TEXT_MUTED)
                    .whitespace_normal()
                    .child("源编码 = 乱码文件名被错误显示时使用的编码；目标编码 = 原文件名实际编码。"),
            )
            .child(
                div()
                    .flex()
                    .items_center()
                    .flex_none()
                    .gap(px(10.0))
                    .px(px(18.0))
                    .py(px(6.0))
                    .child(
                        div()
                            .flex_none()
                            .w(px(56.0))
                            .text_size(px(F_SMALL))
                            .text_color(TEXT_SECONDARY)
                            .child("源编码"),
                    )
                    .child(src_sel)
                    .child(widgets::btn(
                        "⇄ 交换",
                        BtnKind::Ghost,
                        10.0,
                        4.0,
                        true,
                        false,
                        cx.listener(|this, _ev: &gpui::MouseDownEvent, _window, cx| {
                            if let Some(DialogState::Custom(c)) = &mut this.dialog {
                                std::mem::swap(&mut c.src, &mut c.dst);
                                c.preset = 0;
                            }
                            cx.notify();
                        }),
                    )),
            );
        if src_open {
            panel = panel.child(div().px(px(84.0)).child(self.dropdown_list(0, enc_opts.clone(), cd.src.clone(), cx)));
        }
        panel = panel.child(
            div()
                .flex()
                .items_center()
                .flex_none()
                .gap(px(10.0))
                .px(px(18.0))
                .py(px(6.0))
                .child(
                    div()
                        .flex_none()
                        .w(px(56.0))
                        .text_size(px(F_SMALL))
                        .text_color(TEXT_SECONDARY)
                        .child("目标编码"),
                )
                .child(dst_sel),
        );
        if dst_open {
            panel = panel.child(div().px(px(84.0)).child(self.dropdown_list(1, enc_opts, cd.dst.clone(), cx)));
        }
        panel = panel.child(
            div()
                .flex()
                .items_center()
                .flex_none()
                .gap(px(10.0))
                .px(px(18.0))
                .py(px(6.0))
                .child(
                    div()
                        .flex_none()
                        .w(px(56.0))
                        .text_size(px(F_SMALL))
                        .text_color(TEXT_SECONDARY)
                        .child("预设"),
                )
                .child(preset_sel),
        );
        if preset_open {
            panel = panel.child(div().px(px(84.0)).child(self.dropdown_list(2, preset_opts, cd.preset.to_string(), cx)));
        }
        panel
            .child(
                div()
                    .flex()
                    .items_center()
                    .justify_end()
                    .flex_none()
                    .px(px(18.0))
                    .pt(px(14.0))
                    .pb(px(14.0))
                    .gap(px(8.0))
                    .child(widgets::btn(
                        "取消",
                        BtnKind::Ghost,
                        14.0,
                        5.0,
                        true,
                        true,
                        cx.listener(|this, _ev: &gpui::MouseDownEvent, window, cx| {
                            this.dialog_cancel(window, cx);
                        }),
                    ))
                    .child(widgets::btn(
                        "应用",
                        BtnKind::Primary,
                        16.0,
                        5.0,
                        true,
                        true,
                        cx.listener(|this, _ev: &gpui::MouseDownEvent, _window, cx| {
                            this.dialog_confirm_no_window(cx);
                        }),
                    )),
            )
            .into_any_element()
    }

    fn render_save_dialog(&mut self, sd: &mut SaveDialog, cx: &mut Context<Self>) -> AnyElement {
        let enc_opts: Vec<(String, String)> = crate::core::encodings::candidate_encodings()
            .iter()
            .map(|c| (c.to_string(), crate::core::encodings::display_name(c)))
            .collect();
        let enc_label = crate::core::encodings::display_name(&sd.encoding);
        let nl_opts: Vec<(String, String)> = vec![
            ("keep".into(), "保持原样".into()),
            ("LF".into(), "LF".into()),
            ("CRLF".into(), "CRLF".into()),
        ];
        let nl_label = match sd.newline.as_str() {
            "LF" => "LF",
            "CRLF" => "CRLF",
            _ => "保持原样",
        }
        .to_string();
        let codec = crate::core::encodings::normalize(&sd.encoding);
        let forced = bom_forced(&codec);
        let allowed = bom_allowed(&codec);
        let eff_bom = if forced {
            true
        } else if allowed {
            sd.write_bom
        } else {
            false
        };
        let bom_note = if forced {
            "utf-8-sig 固定写入 BOM".to_string()
        } else if allowed {
            "可勾选为 Unicode 编码写入 BOM".to_string()
        } else {
            format!("{} 不支持 BOM，写文件时不会添加 BOM", codec)
        };
        let enc_open = self.open_select == Some(3);
        let nl_open = self.open_select == Some(4);

        let path_box = div()
            .flex()
            .items_center()
            .flex_1()
            .min_w_0()
            .h(px(32.0))
            .px(px(10.0))
            .rounded(px(8.0))
            .bg(FIELD_BG)
            .border_1()
            .border_color(if self.focus_aux_next { PRIMARY_SOFT_BORDER } else { BORDER })
            .cursor_text()
            .on_mouse_down(
                gpui::MouseButton::Left,
                cx.listener(|this, _ev, window, cx| {
                    let handle = this.aux_input.read(cx).focus_handle(cx);
                    window.focus(&handle, cx);
                    cx.stop_propagation();
                }),
            )
            .child(self.aux_input.clone());

        let enc_sel = self
            .select_box(3, enc_label, enc_open, 200.0)
            .on_mouse_down(gpui::MouseButton::Left, cx.listener(|this, _ev: &gpui::MouseDownEvent, _window, cx| this.toggle_select(3, cx)));
        let nl_sel = self
            .select_box(4, nl_label, nl_open, 120.0)
            .on_mouse_down(gpui::MouseButton::Left, cx.listener(|this, _ev: &gpui::MouseDownEvent, _window, cx| this.toggle_select(4, cx)));

        let save_state = SaveDialog {
            path: sd.path.clone(),
            encoding: sd.encoding.clone(),
            newline: sd.newline.clone(),
            write_bom: sd.write_bom,
            backup: sd.backup,
        };

        let mut panel = self
            .dialog_panel()
            .w(px(620.0))
            .child(
                div()
                    .flex()
                    .items_center()
                    .flex_none()
                    .h(px(40.0))
                    .px(px(18.0))
                    .border_b_1()
                    .border_color(BORDER_LIGHT)
                    .text_size(px(F_TITLE))
                    .font_weight(gpui::FontWeight::BOLD)
                    .text_color(TEXT_STRONG)
                    .child("另存为（转码保存）"),
            )
            .child(
                div()
                    .flex()
                    .items_center()
                    .flex_none()
                    .gap(px(10.0))
                    .px(px(18.0))
                    .pt(px(14.0))
                    .pb(px(8.0))
                    .child(
                        div()
                            .flex_none()
                            .w(px(60.0))
                            .text_size(px(F_SMALL))
                            .text_color(TEXT_SECONDARY)
                            .child("目标路径"),
                    )
                    .child(path_box)
                    .child(widgets::btn(
                        "浏览…",
                        BtnKind::Primary,
                        14.0,
                        5.0,
                        true,
                        true,
                        cx.listener(|this, _ev: &gpui::MouseDownEvent, _window, cx| {
                            let cur = this.aux_input.read(cx).content.to_string();
                            let start_dir = std::path::Path::new(&cur)
                                .parent()
                                .map(|p| p.to_path_buf())
                                .unwrap_or_default();
                            if let Some(p) = rfd::FileDialog::new().set_directory(start_dir).save_file() {
                                let p = p.to_string_lossy().into_owned();
                                this.aux_input.update(cx, |input, cx| {
                                    input.set_value(p.clone(), cx);
                                });
                                if let Some(DialogState::Save(s)) = &mut this.dialog {
                                    s.path = p;
                                }
                                this.dialog_focused = false;
                                this.focus_aux_next = true;
                                cx.notify();
                            }
                        }),
                    )),
            )
            .child(
                div()
                    .flex()
                    .items_center()
                    .flex_none()
                    .gap(px(10.0))
                    .px(px(18.0))
                    .py(px(6.0))
                    .child(
                        div()
                            .flex_none()
                            .w(px(60.0))
                            .text_size(px(F_SMALL))
                            .text_color(TEXT_SECONDARY)
                            .child("目标编码"),
                    )
                    .child(enc_sel)
                    .child(
                        div()
                            .flex_none()
                            .ml(px(10.0))
                            .text_size(px(F_SMALL))
                            .text_color(TEXT_SECONDARY)
                            .child("换行策略"),
                    )
                    .child(nl_sel),
            );
        if enc_open {
            panel = panel.child(
                div()
                    .px(px(88.0))
                    .pb(px(6.0))
                    .child(self.dropdown_list(3, enc_opts, save_state.encoding.clone(), cx)),
            );
        }
        if nl_open {
            panel = panel.child(
                div()
                    .px(px(88.0))
                    .pb(px(6.0))
                    .child(self.dropdown_list(4, nl_opts, save_state.newline.clone(), cx)),
            );
        }
        panel = panel.child(
            div()
                .flex()
                .flex_col()
                .flex_none()
                .gap(px(6.0))
                .px(px(18.0))
                .pt(px(4.0))
                .child(
                    div()
                        .flex()
                        .items_center()
                        .flex_none()
                        .gap(px(18.0))
                        .child(widgets::checkbox(
                            "写入 BOM",
                            eff_bom,
                            allowed && !forced,
                            cx.listener(|this, _ev: &gpui::MouseDownEvent, _window, cx| {
                                if let Some(DialogState::Save(s)) = &mut this.dialog {
                                    s.write_bom = !s.write_bom;
                                }
                                cx.notify();
                            }),
                        ))
                        .child(widgets::checkbox(
                            "保存前备份原文件（.bak）",
                            save_state.backup,
                            true,
                            cx.listener(|this, _ev: &gpui::MouseDownEvent, _window, cx| {
                                if let Some(DialogState::Save(s)) = &mut this.dialog {
                                    s.backup = !s.backup;
                                }
                                cx.notify();
                            }),
                        )),
                )
                .child(
                    div()
                        .text_size(px(F_SMALL))
                        .line_height(px(17.0))
                        .text_color(TEXT_MUTED)
                        .child(bom_note),
                ),
        );
        panel = panel.child(
            div()
                .px(px(18.0))
                .pt(px(10.0))
                .text_size(px(F_SMALL))
                .line_height(px(18.0))
                .text_color(TEXT_MUTED)
                .whitespace_normal()
                .child("保存使用临时文件 + 原子替换；如目标已存在且勾选备份，将先生成 .bak（重名加时间戳）。"),
        );
        panel
            .child(
                div()
                    .flex()
                    .items_center()
                    .justify_end()
                    .flex_none()
                    .px(px(18.0))
                    .pt(px(14.0))
                    .pb(px(14.0))
                    .gap(px(8.0))
                    .child(widgets::btn(
                        "保存",
                        BtnKind::Success,
                        16.0,
                        5.0,
                        true,
                        true,
                        cx.listener(|this, _ev: &gpui::MouseDownEvent, _window, cx| {
                            this.save_dialog_submit(cx);
                        }),
                    ))
                    .child(widgets::btn(
                        "取消",
                        BtnKind::Secondary,
                        14.0,
                        5.0,
                        true,
                        true,
                        cx.listener(|this, _ev: &gpui::MouseDownEvent, window, cx| {
                            this.dialog_cancel(window, cx);
                        }),
                    )),
            )
            .into_any_element()
    }

    // ---------------------------------------------------------------- 预演报告导出 / 方案规则

    pub fn export_preview_report(&mut self, cx: &mut Context<Self>) {
        let content = self.last_preview_report.clone().or_else(|| match &self.dialog {
            Some(DialogState::Message(m)) => m.details.clone(),
            _ => None,
        });
        let Some(content) = content else {
            self.set_warn("没有可导出的预演报告");
            cx.notify();
            return;
        };
        let Some(path) = rfd::FileDialog::new()
            .set_file_name("preview_report.md")
            .add_filter("Markdown", &["md"])
            .save_file()
        else {
            return;
        };
        let mut p = path.to_string_lossy().into_owned();
        if !p.to_lowercase().ends_with(".md") {
            p.push_str(".md");
        }
        match std::fs::write(&p, content) {
            Ok(_) => {
                self.set_ok(format!("预演报告已导出：{p}"));
                self.show_toast(cx, format!("预演报告已导出：{p}"), StatusKind::Success, None, 4000);
            }
            Err(e) => {
                self.set_warn(format!("导出失败：{e}"));
            }
        }
        cx.notify();
    }

    pub fn open_rules_dialog(&mut self, cx: &mut Context<Self>) {
        let data = crate::core::rules::load();
        self.rules = data.rules.clone();
        self.close_menu();
        self.dialog = Some(DialogState::Rules);
        self.dialog_focused = false;
        self.aux_input.update(cx, |i, cx| {
            i.set_placeholder("扩展名（如 .srt / *.srt）或目录路径", cx);
            i.set_value(String::new(), cx);
        });
        self.focus_aux_next = true;
        cx.notify();
    }

    pub fn rules_add_current(&mut self, cx: &mut Context<Self>) {
        let pattern = self.aux_input.read(cx).content.to_string();
        let pattern = pattern.trim().to_string();
        if pattern.is_empty() {
            self.set_warn("请先在输入框填写规则匹配（扩展名或目录路径）");
            cx.notify();
            return;
        }
        let src = self.wb.src.clone();
        let dst = self.wb.dst.clone();
        match crate::core::rules::add_rule(&pattern, &src, &dst) {
            Ok(data) => {
                self.rules = data.rules.clone();
                self.recent_schemes = data.recent.clone();
                self.aux_input.update(cx, |i, cx| i.set_value(String::new(), cx));
                self.focus_aux_next = true;
                let msg = format!(
                    "已添加规则：{} → {} → {}",
                    pattern,
                    display_name(&src),
                    display_name(&dst)
                );
                crate::core::log::info("rules", &msg);
                self.set_ok(msg);
            }
            Err(e) => self.set_warn(e),
        }
        cx.notify();
    }

    pub fn rules_delete(&mut self, idx: usize, cx: &mut Context<Self>) {
        if let Ok(data) = crate::core::rules::remove_rule(idx) {
            self.rules = data.rules;
            self.set_ok("已删除规则");
        }
        cx.notify();
    }

    fn render_rules_dialog(&mut self, cx: &mut Context<Self>) -> AnyElement {
        let rules = self.rules.clone();
        let mut panel = self.dialog_panel().w(px(580.0));
        panel = panel.child(
            div()
                .flex()
                .items_center()
                .flex_none()
                .h(px(40.0))
                .px(px(18.0))
                .border_b_1()
                .border_color(BORDER_LIGHT)
                .text_size(px(F_TITLE))
                .font_weight(gpui::FontWeight::BOLD)
                .text_color(TEXT_STRONG)
                .child("方案规则（自动应用）"),
        );
        panel = panel.child(
            div()
                .px(px(18.0))
                .pt(px(12.0))
                .pb(px(8.0))
                .text_size(px(F_SMALL))
                .line_height(px(18.0))
                .text_color(TEXT_MUTED)
                .whitespace_normal()
                .child("添加路径或扫描前会按规则匹配：扩展名规则（如 .srt 或 *.srt）匹配任务中的文件名；目录规则（如 D:////Anime）匹配任务路径。命中后自动采用对应编码方案。"),
        );
        let mut list = div()
            .flex()
            .flex_col()
            .flex_none()
            .id("rules-list")
            .max_h(px(190.0))
            .overflow_y_scroll()
            .px(px(18.0))
            .gap(px(4.0));
        if rules.is_empty() {
            list = list.child(
                div()
                    .py(px(10.0))
                    .text_size(px(F_SMALL))
                    .text_color(TEXT_MUTED)
                    .child("还没有规则：在下方填写匹配并点「添加当前方案为规则」。"),
            );
        }
        for (i, r) in rules.iter().enumerate() {
            let label = format!("{}  →  {} → {}", r.pattern, display_name(&r.src), display_name(&r.dst));
            list = list.child(
                div()
                    .flex()
                    .items_center()
                    .flex_none()
                    .gap(px(8.0))
                    .px(px(10.0))
                    .py(px(6.0))
                    .rounded(px(8.0))
                    .bg(FIELD_BG)
                    .border_1()
                    .border_color(BORDER_LIGHT)
                    .child(
                        div()
                            .flex_1()
                            .min_w_0()
                            .truncate()
                            .text_size(px(F_SMALL))
                            .text_color(TEXT_PRIMARY)
                            .child(label),
                    )
                    .child(widgets::btn(
                        "删除",
                        BtnKind::Ghost,
                        8.0,
                        3.0,
                        true,
                        true,
                        cx.listener(move |this, _ev: &gpui::MouseDownEvent, _window, cx| {
                            this.rules_delete(i, cx);
                        }),
                    )),
            );
        }
        panel = panel.child(list);
        let cur = format!(
            "当前方案：{} → {}",
            display_name(&self.wb.src),
            display_name(&self.wb.dst)
        );
        let box_el = div()
            .flex()
            .items_center()
            .flex_none()
            .w_full()
            .px(px(10.0))
            .h(px(32.0))
            .rounded(px(8.0))
            .bg(FIELD_BG)
            .border_1()
            .border_color(BORDER)
            .cursor_text()
            .on_mouse_down(
                gpui::MouseButton::Left,
                cx.listener(|this, _ev: &gpui::MouseDownEvent, window, cx| {
                    let h = this.aux_input.read(cx).focus_handle(cx);
                    window.focus(&h, cx);
                    this.focus_aux_next = true;
                    this.dialog_focused = true;
                    cx.stop_propagation();
                }),
            )
            .child(self.aux_input.clone());
        panel = panel.child(
            div()
                .flex()
                .flex_col()
                .flex_none()
                .gap(px(6.0))
                .px(px(18.0))
                .pt(px(8.0))
                .child(div().text_size(px(F_SMALL)).text_color(TEXT_SECONDARY).child(cur))
                .child(box_el)
                .child(
                    div()
                        .flex()
                        .flex_none()
                        .items_center()
                        .gap(px(8.0))
                        .child(widgets::btn(
                            "添加当前方案为规则",
                            BtnKind::Primary,
                            12.0,
                            5.0,
                            true,
                            true,
                            cx.listener(|this, _ev: &gpui::MouseDownEvent, _window, cx| {
                                this.rules_add_current(cx);
                            }),
                        )),
                ),
        );
        panel = panel.child(
            div()
                .flex()
                .items_center()
                .justify_end()
                .flex_none()
                .px(px(18.0))
                .pt(px(10.0))
                .pb(px(14.0))
                .child(widgets::btn(
                    "关闭",
                    BtnKind::Secondary,
                    14.0,
                    5.0,
                    true,
                    true,
                    cx.listener(|this, _ev: &gpui::MouseDownEvent, window, cx| {
                        this.dialog_cancel(window, cx);
                    }),
                )),
        );
        panel.into_any_element()
    }

    pub fn render_dialog(&mut self, _window: &mut Window, cx: &mut Context<Self>) -> Option<AnyElement> {
        let mut state = self.dialog.take()?;
        let panel: AnyElement = match &mut state {
            DialogState::Message(m) => self.render_message_dialog(m, cx),
            DialogState::Save(s) => self.render_save_dialog(s, cx),
            DialogState::Custom(c) => self.render_custom_dialog(c, cx),
            DialogState::Rules => self.render_rules_dialog(cx),
        };
        self.dialog = Some(state);
        let overlay = div()
            .absolute()
            .top(px(0.0))
            .left(px(0.0))
            .size_full()
            .bg(SCRIM)
            .flex()
            .items_center()
            .justify_center()
            .key_context("Dialog")
            .track_focus(&self.dialog_focus)
            .on_action(cx.listener(Self::on_confirm_dialog))
            .on_action(cx.listener(Self::on_cancel_dialog))
            .on_mouse_down(
                MouseButton::Left,
                cx.listener(|_this, _ev, _window, cx| {
                    cx.stop_propagation();
                }),
            )
            .child(panel);
        Some(overlay.into_any_element())
    }
}

#[allow(dead_code)]
fn _unused(_: SharedString, _: &dyn Fn(&gpui::MouseDownEvent)) {}
