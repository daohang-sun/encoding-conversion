//! 编码转换工具 v4.4.0 —— Rust + GPUI 实现入口。

// Release 构建使用 Windows GUI 子系统，避免多弹出一个控制台（cmd）窗口。
#![cfg_attr(not(debug_assertions), windows_subsystem = "windows")]
// 部分核心 API 供后续功能使用，暂时允许未被界面直接引用。
#![allow(dead_code)]

mod core;
mod text_input;
mod tray;
mod ui;

fn main() {
    // 崩溃日志：panic 信息写入应用日志，便于用户反馈定位
    std::panic::set_hook(Box::new(|info| {
        crate::core::log::error("panic", &format!("程序异常：{info}"));
    }));
    ui::app::run();
}
