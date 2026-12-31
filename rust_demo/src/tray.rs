//! 系统托盘图标：气泡通知（Shell_NotifyIconW）+ 点击托盘图标恢复窗口（独立 message-only 窗口接收回调）。

#[cfg(target_os = "windows")]
mod imp {
    use core::ffi::c_void;

    #[repr(C)]
    struct NotifyIconData {
        cb_size: u32,
        hwnd: *mut c_void,
        u_id: u32,
        u_flags: u32,
        u_callback_message: u32,
        h_icon: *mut c_void,
        sz_tip: [u16; 128],
        dw_state: u32,
        dw_state_mask: u32,
        sz_info: [u16; 256],
        u_timeout_or_version: u32,
        sz_info_title: [u16; 64],
        dw_info_flags: u32,
        guid_item: [u8; 16],
        h_balloon_icon: *mut c_void,
    }

    #[repr(C)]
    struct WndClassW {
        style: u32,
        lpfn_wnd_proc: Option<unsafe extern "system" fn(*mut c_void, u32, usize, isize) -> isize>,
        cb_cls_extra: i32,
        cb_wnd_extra: i32,
        h_instance: *mut c_void,
        h_icon: *mut c_void,
        h_cursor: *mut c_void,
        hbr_background: *mut c_void,
        lpsz_menu_name: *const u16,
        lpsz_class_name: *const u16,
    }

    #[link(name = "shell32")]
    unsafe extern "system" {
        fn Shell_NotifyIconW(message: u32, data: *mut NotifyIconData) -> i32;
    }
    #[link(name = "user32")]
    unsafe extern "system" {
        fn LoadImageW(h_inst: *mut c_void, name: *const u16, typ: u32, cx: i32, cy: i32, flags: u32) -> *mut c_void;
        fn GetSystemMetrics(idx: i32) -> i32;
        fn RegisterClassW(class: *const WndClassW) -> u16;
        fn CreateWindowExW(
            ex_style: u32, class: *const u16, title: *const u16, style: u32,
            x: i32, y: i32, w: i32, h: i32, parent: *mut c_void, menu: *mut c_void,
            inst: *mut c_void, param: *mut c_void,
        ) -> *mut c_void;
        fn DefWindowProcW(hwnd: *mut c_void, msg: u32, wparam: usize, lparam: isize) -> isize;
        fn ShowWindow(hwnd: *mut c_void, cmd: i32) -> i32;
        fn SetForegroundWindow(hwnd: *mut c_void) -> i32;
        fn IsIconic(hwnd: *mut c_void) -> i32;
        fn IsWindowVisible(hwnd: *mut c_void) -> i32;
    }
    #[link(name = "kernel32")]
    unsafe extern "system" {
        fn GetModuleHandleW(name: *const u16) -> *mut c_void;
    }

    const NIM_ADD: u32 = 0;
    const NIM_MODIFY: u32 = 1;
    const NIM_DELETE: u32 = 2;
    const NIF_ICON: u32 = 0x2;
    const NIF_TIP: u32 = 0x4;
    const NIF_INFO: u32 = 0x10;
    const NIIF_INFO: u32 = 0x1;
    const WM_APP: u32 = 0x8000;
    const CALLBACK_MSG: u32 = WM_APP + 1;

    fn wide(s: &str, cap: usize) -> Vec<u16> {
        let mut v: Vec<u16> = s.encode_utf16().take(cap.saturating_sub(1)).collect();
        v.push(0);
        v
    }

    /// 托盘回调：左键点击托盘图标恢复主窗口。
    unsafe extern "system" fn tray_wnd_proc(hwnd: *mut c_void, msg: u32, _wparam: usize, lparam: isize) -> isize {
        if msg == CALLBACK_MSG {
            if (lparam & 0xFFFF) == 0x0202 {
                let main = unsafe { GetPropW(hwnd, wide("ET_MAIN", 16).as_ptr()) } as *mut c_void;
                if !main.is_null() {
                    unsafe {
                        ShowWindow(main, 5); // SW_SHOW
                        ShowWindow(main, 9); // SW_RESTORE
                        SetForegroundWindow(main);
                    }
                }
            }
            return 0;
        }
        unsafe { DefWindowProcW(hwnd, msg, _wparam, lparam) }
    }

    #[link(name = "user32")]
    unsafe extern "system" {
        fn SetPropW(hwnd: *mut c_void, name: *const u16, data: *mut c_void) -> i32;
        fn GetPropW(hwnd: *mut c_void, name: *const u16) -> *mut c_void;
    }

    pub struct Tray {
        main_hwnd: usize,
        msg_hwnd: usize,
        hicon: usize,
        added: bool,
    }

    unsafe impl Send for Tray {}

    impl Tray {
        pub fn new(main_hwnd: usize) -> Option<Self> {
            if main_hwnd == 0 {
                return None;
            }
            let hinst = unsafe { GetModuleHandleW(core::ptr::null()) };
            let hicon = unsafe {
                let cx = GetSystemMetrics(49);
                let cy = GetSystemMetrics(50);
                LoadImageW(hinst, 1usize as *const u16, 1, cx, cy, 0) as usize
            };
            // 创建 message-only 窗口接收托盘回调
            let class_name = wide("EncodingToolTrayWnd", 64);
            let wc = WndClassW {
                style: 0,
                lpfn_wnd_proc: Some(tray_wnd_proc),
                cb_cls_extra: 0,
                cb_wnd_extra: 0,
                h_instance: hinst,
                h_icon: hicon as *mut c_void,
                h_cursor: core::ptr::null_mut(),
                hbr_background: core::ptr::null_mut(),
                lpsz_menu_name: core::ptr::null(),
                lpsz_class_name: class_name.as_ptr(),
            };
            unsafe {
                RegisterClassW(&wc);
            }
            let title = wide("EncodingToolTray", 32);
            let msg_hwnd = unsafe {
                CreateWindowExW(
                    0,
                    class_name.as_ptr(),
                    title.as_ptr(),
                    0,
                    0, 0, 0, 0,
                    (-3isize) as *mut c_void, // HWND_MESSAGE
                    core::ptr::null_mut(),
                    hinst,
                    core::ptr::null_mut(),
                )
            } as usize;
            if msg_hwnd == 0 {
                return None;
            }
            let prop = wide("ET_MAIN", 16);
            unsafe {
                SetPropW(msg_hwnd as *mut c_void, prop.as_ptr(), main_hwnd as *mut c_void);
            }
            let mut data = Self::zeroed(msg_hwnd, hicon as *mut c_void);
            let tip = wide("编码转换工具 v4.4.0", 128);
            data.sz_tip[..tip.len()].copy_from_slice(&tip);
            data.u_flags = NIF_ICON | NIF_TIP;
            let ok = unsafe { Shell_NotifyIconW(NIM_ADD, &mut data) } != 0;
            if !ok {
                return None;
            }
            Some(Self { main_hwnd, msg_hwnd, hicon, added: true })
        }

        fn zeroed(msg_hwnd: usize, hicon: *mut c_void) -> NotifyIconData {
            NotifyIconData {
                cb_size: core::mem::size_of::<NotifyIconData>() as u32,
                hwnd: msg_hwnd as *mut c_void,
                u_id: 0x4554,
                u_flags: 0,
                u_callback_message: CALLBACK_MSG,
                h_icon: hicon,
                sz_tip: [0; 128],
                dw_state: 0,
                dw_state_mask: 0,
                sz_info: [0; 256],
                u_timeout_or_version: 0,
                sz_info_title: [0; 64],
                dw_info_flags: 0,
                guid_item: [0; 16],
                h_balloon_icon: core::ptr::null_mut(),
            }
        }

        pub fn balloon(&self, title: &str, text: &str) {
            if !self.added {
                return;
            }
            let mut data = Self::zeroed(self.msg_hwnd, self.hicon as *mut c_void);
            let t = wide(title, 64);
            let b = wide(text, 256);
            data.sz_info_title[..t.len()].copy_from_slice(&t);
            data.sz_info[..b.len()].copy_from_slice(&b);
            data.u_flags = NIF_INFO | NIF_ICON;
            data.dw_info_flags = NIIF_INFO;
            unsafe {
                Shell_NotifyIconW(NIM_MODIFY, &mut data);
            }
        }

        /// 窗口是否已最小化（供「最小化到托盘」检测）。
        pub fn main_minimized(&self) -> bool {
            unsafe { IsIconic(self.main_hwnd as *mut c_void) != 0 }
        }

        pub fn main_hwnd(&self) -> usize {
            self.main_hwnd
        }

        /// 隐藏到托盘（从任务栏移除，保留托盘图标）。
        pub fn hide_to_tray(&self) {
            unsafe {
                ShowWindow(self.main_hwnd as *mut c_void, 0); // SW_HIDE
            }
            let _ = unsafe { IsWindowVisible(self.main_hwnd as *mut c_void) };
        }
    }

    impl Drop for Tray {
        fn drop(&mut self) {
            if self.added {
                let mut data = Self::zeroed(self.msg_hwnd, self.hicon as *mut c_void);
                data.u_flags = 0;
                unsafe {
                    Shell_NotifyIconW(NIM_DELETE, &mut data);
                }
                self.added = false;
            }
        }
    }
}

#[cfg(not(target_os = "windows"))]
mod imp {
    pub struct Tray;
    impl Tray {
        pub fn new(_hwnd: usize) -> Option<Self> {
            None
        }
        pub fn balloon(&self, _title: &str, _text: &str) {}
        pub fn main_minimized(&self) -> bool {
            false
        }
        pub fn main_hwnd(&self) -> usize {
            0
        }
        pub fn hide_to_tray(&self) {}
    }
}

pub use imp::Tray;

/// 取 GPUI 窗口的 HWND。
pub fn window_hwnd(window: &gpui::Window) -> Option<usize> {
    use raw_window_handle::RawWindowHandle;
    if let Ok(h) = raw_window_handle::HasWindowHandle::window_handle(window) {
        if let RawWindowHandle::Win32(w) = h.as_raw() {
            return Some(w.hwnd.get() as usize);
        }
    }
    None
}
