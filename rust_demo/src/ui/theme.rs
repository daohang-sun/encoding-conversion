//! 界面主题常量：颜色、字号、字体、尺寸 —— 对齐原版 encoding_tool/config.py。

use gpui::Rgba;

/// 把 0xRRGGBB 转成 Rgba（const，便于定义颜色常量）。
pub const fn c(hex: u32) -> Rgba {
    Rgba {
        r: ((hex >> 16) & 0xff) as f32 / 255.0,
        g: ((hex >> 8) & 0xff) as f32 / 255.0,
        b: (hex & 0xff) as f32 / 255.0,
        a: 1.0,
    }
}

/// 带透明度的 RGBA（0xRRGGBBAA）。
pub const fn ca(hex: u32) -> Rgba {
    Rgba {
        r: ((hex >> 24) & 0xff) as f32 / 255.0,
        g: ((hex >> 16) & 0xff) as f32 / 255.0,
        b: ((hex >> 8) & 0xff) as f32 / 255.0,
        a: (hex & 0xff) as f32 / 255.0,
    }
}

pub const BG_MAIN: Rgba = c(0xF5F5F7);
pub const BG_CARD: Rgba = c(0xFFFFFF);
pub const BG_SIDEBAR: Rgba = c(0xECECEE);
pub const BG_SUBTLE: Rgba = c(0xF5F5F7);
pub const BG_HOVER: Rgba = c(0xE8E8ED);
pub const BG_HEADER: Rgba = c(0x1C3B33);
pub const FG_HEADER: Rgba = c(0xF7F7F8);
pub const FG_ON_ACCENT: Rgba = c(0xFFFFFF);
pub const HEADER_TEXT: Rgba = c(0xC7D7D0);
pub const HEADER_MUTED: Rgba = c(0x93A9A1);
pub const HEADER_TRACK: Rgba = c(0x33544B);
pub const FIELD_BG: Rgba = c(0xF5F5F7);
pub const SHADOW: Rgba = c(0xE4E4E8);
pub const BORDER: Rgba = c(0xE3E3E6);
pub const BORDER_LIGHT: Rgba = c(0xEDEDF0);
pub const BORDER_STRONG: Rgba = c(0xD1D1D6);
pub const TEXT_STRONG: Rgba = c(0x1D1D1F);
pub const TEXT_PRIMARY: Rgba = c(0x333336);
pub const TEXT_SECONDARY: Rgba = c(0x6E6E73);
pub const TEXT_MUTED: Rgba = c(0x86868B);
pub const TEXT_FAINT: Rgba = c(0xAEAEB2);
pub const PRIMARY: Rgba = c(0x236152);
pub const PRIMARY_HOVER: Rgba = c(0x1A4A3F);
pub const PRIMARY_SOFT: Rgba = c(0xE7F1EC);
pub const PRIMARY_SOFT_FG: Rgba = c(0x1C5143);
pub const PRIMARY_SOFT_BORDER: Rgba = c(0xC3DCCF);
pub const GOLD: Rgba = c(0xB0854A);
pub const GOLD_BRIGHT: Rgba = c(0xE2BF7E);
pub const GOLD_50: Rgba = c(0xF8F1E3);
pub const GOLD_100: Rgba = c(0xEBDAB9);
pub const SUCCESS: Rgba = c(0x2A7256);
pub const SUCCESS_BG: Rgba = c(0xE9F4EE);
pub const SUCCESS_BORDER: Rgba = c(0xC2DFD0);
pub const WARNING: Rgba = c(0x93661F);
pub const WARNING_BG: Rgba = c(0xFBF4E4);
pub const WARNING_BORDER: Rgba = c(0xEDD9AE);
pub const DANGER: Rgba = c(0xA63E3A);
pub const DANGER_BG: Rgba = c(0xFBEDEA);
pub const DANGER_BORDER: Rgba = c(0xEDC8C4);
pub const DISABLED_BG: Rgba = c(0xECECEF);
pub const DISABLED_FG: Rgba = c(0xAEAEB2);
pub const TREE_SELECT: Rgba = c(0xE5E5EA);
pub const ANOMALY_REPLACEMENT: Rgba = c(0xD64545);
pub const ANOMALY_CONTROL: Rgba = c(0xC25A24);
pub const ANOMALY_C1: Rgba = c(0xD18A2E);
pub const ANOMALY_PUA: Rgba = c(0x7A54B8);
pub const ANOMALY_UNASSIGNED: Rgba = c(0xB33A3A);
pub const ANOMALY_INVISIBLE: Rgba = c(0x98A1AA);
pub const ANOMALY_MOJIBAKE: Rgba = c(0xB33A3A);
pub const ANOMALY_MOJIBAKE_BG: Rgba = c(0xFBE5E1);
pub const JUMP_LINE_BG: Rgba = c(0xFCEFC7);

pub const CAPTION_GLYPH: Rgba = c(0x1D1D1F);
pub const CAPTION_HOVER: Rgba = c(0xE5E5E5);
pub const CAPTION_PRESS: Rgba = c(0xD9D9D9);
pub const CLOSE_HOVER: Rgba = c(0xC42B1C);
pub const CLOSE_PRESS: Rgba = c(0xB22A1A);

/// 遮罩（对话框背景）。
pub const SCRIM: Rgba = ca(0x00000059);

pub const FONT_UI: &str = "Microsoft YaHei UI";
pub const FONT_MONO: &str = "Consolas";

// 字号（px，按 96 DPI 折算 pt：1pt = 1.333px）
pub const F_EYEBROW: f32 = 10.67;
pub const F_SMALL: f32 = 12.0;
pub const F_BODY: f32 = 13.33;
pub const F_TITLE: f32 = 14.67;
pub const F_HERO: f32 = 22.67;
pub const F_MONO: f32 = 13.33;
pub const F_MONO_SMALL: f32 = 12.0;

// 尺寸
pub const SIDEBAR_W: f32 = 216.0;
pub const RAIL_W: f32 = 170.0;
pub const TOPBAR_H: f32 = 34.0;
pub const STATUSBAR_H: f32 = 34.0;
pub const NAV_ITEM_H: f32 = 38.0;
pub const ROW_H: f32 = 38.0;
pub const CARD_RADIUS: f32 = 16.0;
pub const CAPTION_W: f32 = 46.0;

/// 状态栏/状态圆点颜色：返回 (圆点色, 文字色)。
pub fn status_colors(kind: crate::ui::app::StatusKind) -> (Rgba, Rgba) {
    use crate::ui::app::StatusKind::*;
    match kind {
        Idle => (TEXT_FAINT, TEXT_SECONDARY),
        Busy => (PRIMARY, TEXT_PRIMARY),
        Warning => (WARNING, WARNING),
        Error => (DANGER, DANGER),
        Success => (SUCCESS, SUCCESS),
    }
}
