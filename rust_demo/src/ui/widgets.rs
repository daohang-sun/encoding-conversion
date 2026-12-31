//! 通用小组件：卡片、按钮、复选框、胶囊、进度条、步骤徽标、分隔线。

use gpui::prelude::*;
use gpui::{
    BoxShadow, Div, Rgba, SharedString, Svg, Window, div, px, relative, svg,
};

use super::icons;
use super::theme::*;

/// 白卡片：圆角 16、细边、底部 2px 微阴影。
pub fn card() -> Div {
    div()
        .bg(BG_CARD)
        .rounded(px(CARD_RADIUS))
        .border_1()
        .border_color(BORDER)
        .shadow(vec![BoxShadow::new(px(0.), px(2.), SHADOW.into())])
}

/// 线性图标（按 text_color 着色）。
pub fn icon(data: &'static str, size: f32, color: Rgba) -> Svg {
    svg()
        .data(data.as_bytes())
        .size(px(size))
        .text_color(color)
        .flex_none()
}

/// 圆角胶囊标签。
pub fn pill(
    text: impl Into<SharedString>,
    bg: Rgba,
    fg: Rgba,
    font_size: f32,
    bold: bool,
    pad_x: f32,
    pad_y: f32,
) -> Div {
    let mut el = div()
        .flex()
        .items_center()
        .justify_center()
        .flex_none()
        .rounded_full()
        .bg(bg)
        .px(px(pad_x))
        .py(px(pad_y))
        .text_size(px(font_size))
        .line_height(px((font_size * 1.35).ceil()))
        .text_color(fg);
    if bold {
        el = el.font_weight(gpui::FontWeight::BOLD);
    }
    el.child(text.into())
}

/// 键帽（Ctrl O）。
pub fn kbd(text: impl Into<SharedString>) -> Div {
    pill(text, BG_SUBTLE, TEXT_SECONDARY, F_SMALL, true, 9.0, 4.0)
}

pub fn step_badge(n: u32) -> Div {
    div()
        .flex()
        .items_center()
        .justify_center()
        .flex_none()
        .size(px(26.))
        .rounded_full()
        .bg(PRIMARY)
        .text_color(FG_ON_ACCENT)
        .text_size(px(F_SMALL))
        .line_height(px(16.))
        .font_weight(gpui::FontWeight::BOLD)
        .child(SharedString::from(n.to_string()))
}

/// 竖向 1px 分隔线。
pub fn vline() -> Div {
    div().w(px(1.)).h_full().flex_none().bg(BORDER)
}

/// 横向 1px 分隔线。
pub fn hline(color: Rgba) -> Div {
    div().w_full().h(px(1.)).flex_none().bg(color)
}

#[derive(Clone, Copy, PartialEq, Eq)]
pub enum BtnKind {
    Primary,
    Secondary,
    Ghost,
    GhostPrimary,
    Soft,
    Success,
    Danger,
}

fn darken(c: Rgba, factor: f32) -> Rgba {
    Rgba {
        r: c.r * factor,
        g: c.g * factor,
        b: c.b * factor,
        a: c.a,
    }
}

/// 胶囊按钮（最小高度 30，自动按内边距计算）。
pub fn btn(
    label: impl Into<SharedString>,
    kind: BtnKind,
    pad_x: f32,
    pad_y: f32,
    enabled: bool,
    bold: bool,
    on_click: impl Fn(&gpui::MouseDownEvent, &mut Window, &mut gpui::App) + 'static,
) -> Div {
    let has_border = !matches!(kind, BtnKind::Ghost | BtnKind::GhostPrimary);
    let h = (17.0 + 2.0 * pad_y + if has_border { 2.0 } else { 0.0 }).max(30.0);
    let (bg, fg, hover, border): (Option<Rgba>, Rgba, Rgba, Option<Rgba>) = match kind {
        BtnKind::Primary => (
            Some(PRIMARY),
            FG_HEADER,
            PRIMARY_HOVER,
            Some(PRIMARY),
        ),
        BtnKind::Secondary => (
            Some(BG_CARD),
            TEXT_PRIMARY,
            BG_SUBTLE,
            Some(BORDER_STRONG),
        ),
        BtnKind::Ghost => (None, TEXT_SECONDARY, BG_SUBTLE, None),
        BtnKind::GhostPrimary => (None, PRIMARY_SOFT_FG, PRIMARY_SOFT, None),
        BtnKind::Soft => (
            Some(PRIMARY_SOFT),
            PRIMARY_SOFT_FG,
            PRIMARY_SOFT_BORDER,
            Some(PRIMARY_SOFT_BORDER),
        ),
        BtnKind::Success => (
            Some(SUCCESS),
            FG_HEADER,
            darken(SUCCESS, 0.86),
            Some(SUCCESS),
        ),
        BtnKind::Danger => (
            Some(DANGER),
            FG_HEADER,
            darken(DANGER, 0.86),
            Some(DANGER),
        ),
    };

    let mut el = div()
        .flex()
        .items_center()
        .justify_center()
        .flex_none()
        .h(px(h))
        .px(px(pad_x))
        .rounded_full()
        .text_size(px(F_SMALL))
        .line_height(px(17.))
        .text_color(fg);
    if bold {
        el = el.font_weight(gpui::FontWeight::BOLD);
    }
    if !enabled {
        return el
            .bg(DISABLED_BG)
            .text_color(DISABLED_FG)
            .child(label.into());
    }
    if let Some(bg) = bg {
        el = el.bg(bg);
    }
    if let Some(bc) = border {
        el = el.border_1().border_color(bc);
    }
    el = el.cursor_pointer().hover(move |s| s.bg(hover));
    el.on_mouse_down(gpui::MouseButton::Left, on_click).child(label.into())
}

/// 圆角复选框（18px 方框 + 勾 + 文案）。
pub fn checkbox(
    label: impl Into<SharedString>,
    checked: bool,
    enabled: bool,
    on_toggle: impl Fn(&gpui::MouseDownEvent, &mut Window, &mut gpui::App) + 'static,
) -> Div {
    let fg = if enabled { TEXT_PRIMARY } else { DISABLED_FG };
    let box_el = if checked {
        div()
            .flex()
            .items_center()
            .justify_center()
            .flex_none()
            .size(px(18.))
            .rounded(px(5.))
            .bg(if enabled { PRIMARY } else { TEXT_FAINT })
            .child(icon(icons::CHECK, 10.0, FG_ON_ACCENT))
    } else {
        div()
            .flex()
            .items_center()
            .justify_center()
            .flex_none()
            .size(px(18.))
            .rounded(px(5.))
            .bg(if enabled { BG_CARD } else { FIELD_BG })
            .border_1()
            .border_color(if enabled { BORDER_STRONG } else { BORDER })
    };
    let mut el = div()
        .flex()
        .items_center()
        .flex_none()
        .gap(px(7.))
        .text_size(px(F_SMALL))
        .line_height(px(18.))
        .text_color(fg)
        .child(box_el)
        .child(label.into());
    if enabled {
        el = el.cursor_pointer().on_mouse_down(gpui::MouseButton::Left, on_toggle);
    }
    el
}

/// 细进度条轨道 + 填充（fill 宽度按比例）。
pub fn meter(ratio: f32, fill: Rgba, track: Rgba, height: f32) -> Div {
    let r = ratio.clamp(0.0, 1.0);
    let mut track_el = div()
        .h(px(height))
        .w_full()
        .rounded(px(height / 2.0))
        .bg(track)
        .overflow_hidden();
    if r > 0.0 {
        track_el = track_el.child(
            div()
                .h_full()
                .w(relative(r.max(0.02)))
                .rounded(px(height / 2.0))
                .bg(fill),
        );
    }
    track_el
}

/// 固定宽度的进度条（如候选行评分条、推荐置信度条）。
pub fn meter_fixed(width: f32, height: f32, ratio: f32, fill: Rgba, track: Rgba) -> Div {
    let r = ratio.clamp(0.0, 1.0);
    let mut track_el = div()
        .flex_none()
        .w(px(width))
        .h(px(height))
        .rounded(px(height / 2.0))
        .bg(track)
        .overflow_hidden();
    if r > 0.0 {
        let fw = (width * r).max(height);
        track_el = track_el.child(
            div()
                .h_full()
                .w(px(fw.min(width)))
                .rounded(px(height / 2.0))
                .bg(fill),
        );
    }
    track_el
}

/// 小圆点（状态栏、步骤指示）。
pub fn dot(size: f32, color: Rgba) -> Div {
    div().flex_none().size(px(size)).rounded_full().bg(color)
}

/// 右对齐圆形步骤状态点：done=勾、current=粗环、pending=细环。
pub fn step_dot(state: u8) -> Div {
    match state {
        0 => div() // done
            .flex()
            .items_center()
            .justify_center()
            .flex_none()
            .size(px(15.))
            .rounded_full()
            .bg(SUCCESS_BG)
            .border_1()
            .border_color(SUCCESS)
            .child(icon(icons::CHECK, 8.0, SUCCESS)),
        1 => div()
            .flex_none()
            .size(px(15.))
            .rounded_full()
            .border_2()
            .border_color(PRIMARY),
        _ => div()
            .flex_none()
            .size(px(15.))
            .rounded_full()
            .border_1()
            .border_color(BORDER_STRONG),
    }
}
