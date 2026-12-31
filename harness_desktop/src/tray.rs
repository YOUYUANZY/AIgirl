//! 托盘和 WebView 只在桌面线程操作。后台线程只投递已解析的宿主回执或唤回信号。
use crate::{activate, Backend};
use serde_json::Value;
use std::cell::{Cell, OnceCell, RefCell};
use std::mem::size_of;
use std::path::Path;
use std::ptr::{null, null_mut};
use tauri::{Manager, WebviewWindow};
use windows_sys::core::w;
use windows_sys::Win32::{
    Foundation::*,
    Security::{Authorization::ConvertStringSecurityDescriptorToSecurityDescriptorW, SECURITY_ATTRIBUTES},
    System::Threading::{CreateEventW, WaitForSingleObject, INFINITE},
    UI::{Shell::*, WindowsAndMessaging::*},
};

const CALLBACK: u32 = WM_APP + 721;
const CHECK_ICON: usize = 0x414967;
const OPEN: usize = 0x4910;
const PAUSE: usize = 0x4911;
const QUIT: usize = 0x4912;
const VIEW_UNREAD: usize = 0x4913;

struct Desktop {
    window: WebviewWindow,
    origin: String,
    hwnd: HWND,
    taskbar_created: u32,
    resident: Cell<bool>,
    paused: Cell<bool>,
    installed: Cell<bool>,
    closing: Cell<bool>,
    hiding: Cell<bool>,
    unread: RefCell<Vec<Value>>,
    unread_icon: Cell<HICON>,
    balloon_target: RefCell<Option<Value>>,
}

thread_local! {
    static DESKTOP: OnceCell<Desktop> = const { OnceCell::new() };
}

fn desktop(action: impl FnOnce(&Desktop)) {
    DESKTOP.with(|cell| {
        if let Some(instance) = cell.get() {
            action(instance);
        }
    });
}

pub fn attach(window: WebviewWindow, data: &Path, url: &str) {
    let Ok(handle) = window.hwnd() else { return };
    let hwnd = handle.0;
    let taskbar_created = unsafe { RegisterWindowMessageW(w!("TaskbarCreated")) };
    if taskbar_created == 0 || unsafe { SetWindowSubclass(hwnd, Some(window_proc), 1, 0) } == 0 {
        let _ = window.set_title("AIgirl · 托盘不可用，关闭窗口将退出");
        return;
    }
    listen_for_activation(&window, data);
    DESKTOP.with(|cell| {
        let _ = cell.set(Desktop {
            window,
            origin: Value::from(url).to_string(),
            hwnd,
            taskbar_created,
            resident: Cell::new(false),
            paused: Cell::new(false),
            installed: Cell::new(false),
            closing: Cell::new(false),
            hiding: Cell::new(false),
            unread: RefCell::new(Vec::new()),
            unread_icon: Cell::new(null_mut()),
            balloon_target: RefCell::new(None),
        });
    });
}

fn listen_for_activation(window: &WebviewWindow, data: &Path) {
    let Some(name) = activate::name(data) else { return };
    let mut descriptor = null_mut();
    // 仅允许拥有者访问该登录会话中的事件。未能注册仍由宿主的目录锁仲裁。
    let handle = unsafe {
        if ConvertStringSecurityDescriptorToSecurityDescriptorW(w!("D:P(A;;GA;;;OW)"), 1, &mut descriptor, null_mut()) == 0 {
            return;
        }
        let security = SECURITY_ATTRIBUTES {
            nLength: size_of::<SECURITY_ATTRIBUTES>() as u32,
            lpSecurityDescriptor: descriptor,
            bInheritHandle: 0,
        };
        let handle = CreateEventW(&security, 0, 0, name.as_ptr());
        LocalFree(descriptor);
        handle
    };
    if handle.is_null() { return }
    let signal = handle as usize;
    let app = window.app_handle().clone();
    std::thread::spawn(move || unsafe {
        while WaitForSingleObject(signal as HANDLE, INFINITE) == WAIT_OBJECT_0 {
            if app.run_on_main_thread(|| desktop(|d| d.show(None))).is_err() {
                break;
            }
        }
        CloseHandle(signal as HANDLE);
    });
}

impl Desktop {
    fn event(&self, name: &str, detail: Value) {
        let _ = self.window.eval(format!(
            "if (location.origin === {}) window.dispatchEvent(new CustomEvent('harness-tray-{name}', {{detail:{detail}}}));",
            self.origin
        ));
    }

    fn show(&self, target: Option<Value>) {
        if self.closing.get() { return }
        self.hiding.set(false);
        unsafe { KillTimer(self.hwnd, CHECK_ICON); }
        let _ = self.window.show();
        let _ = self.window.unminimize();
        let _ = self.window.set_focus();
        self.event("open", target.unwrap_or(Value::Null));
    }

    fn remove(&self) {
        if self.installed.replace(false) {
            let icon = self.icon();
            unsafe { Shell_NotifyIconW(NIM_DELETE, &icon); }
        }
        self.release_unread_icon();
    }

    fn release_unread_icon(&self) {
        // 只回收自行生成的图标，窗口和系统提供的 HICON 由各自的所有者管理。
        let handle = self.unread_icon.replace(null_mut());
        if !handle.is_null() { unsafe { DestroyIcon(handle); } }
    }

    fn fail(&self, message: &str) {
        if self.closing.get() { return }
        self.remove();
        self.resident.set(false);
        self.show(None);
        let _ = self.window.set_title(&format!("AIgirl · {message}"));
        self.event("error", message.into());
    }

    fn icon(&self) -> NOTIFYICONDATAW {
        NOTIFYICONDATAW {
            cbSize: size_of::<NOTIFYICONDATAW>() as u32,
            hWnd: self.hwnd,
            uID: 1,
            ..Default::default()
        }
    }

    fn create_unread_icon(&self) -> HICON {
        let Some(image) = self.window.app_handle().default_window_icon() else { return null_mut() };
        let (width, height) = (image.width() as usize, image.height() as usize);
        let radius = width.min(height) as f32 / 4.;
        let mut bgra = image.rgba().to_vec();
        // CreateIcon 的单色透明掩码按 16 位对齐，色彩图按 BGRA 排列。
        let stride = width.div_ceil(16) * 2;
        let mut mask = vec![0u8; stride * height];
        for (index, pixel) in bgra.chunks_exact_mut(4).enumerate() {
            let (x, y) = (index % width, index / width);
            let dx = (width - x) as f32 - 0.5 - radius;
            let dy = y as f32 + 0.5 - radius;
            let distance = dx.hypot(dy);
            if distance <= radius * 0.77 {
                pixel.copy_from_slice(&[57, 51, 246, 255]);
            } else if distance <= radius {
                pixel.fill(255);
            } else {
                pixel.swap(0, 2);
                if pixel[3] == 0 { mask[y * stride + x / 8] |= 0x80 >> (x % 8); }
            }
        }
        unsafe { CreateIcon(null_mut(), width as i32, height as i32, 1, 32, mask.as_ptr(), bgra.as_ptr()) }
    }

    fn update_indicators(&self) -> bool {
        let count = self.unread.borrow().len();
        let title = if count > 0 {
            format!("AIgirl Harness（{count} 位伴侣有新消息）")
        } else {
            "AIgirl Harness".to_owned()
        };
        let _ = self.window.set_title(&title);
        if !self.resident.get() && count == 0 {
            self.remove();
            return false;
        }
        self.ensure_icon()
    }

    fn ensure_icon(&self) -> bool {
        let mut icon = self.icon();
        icon.uFlags = NIF_TIP;
        let count = self.unread.borrow().len();
        let mut tip = "AIgirl".to_owned();
        if count > 0 { tip.push_str(&format!(" · {count} 位伴侣有新消息")); }
        if self.paused.get() { tip.push_str(" · 主动会话已暂停"); }
        for (slot, unit) in icon.szTip.iter_mut().zip(tip.encode_utf16()) { *slot = unit; }
        // 后台定时检查只更新提示，红点变化或 Explorer 重启时才传图标。
        let has_badge = !self.unread_icon.get().is_null();
        let changed = (count > 0) != has_badge;
        unsafe {
            if self.installed.get() && !changed && Shell_NotifyIconW(NIM_MODIFY, &icon) != 0 {
                return true;
            }
            if count > 0 && !has_badge {
                self.unread_icon.set(self.create_unread_icon());
            }
            icon.uFlags |= NIF_MESSAGE | NIF_ICON;
            icon.uCallbackMessage = CALLBACK;
            if count > 0 { icon.hIcon = self.unread_icon.get(); }
            if icon.hIcon.is_null() {
                icon.hIcon = SendMessageW(self.hwnd, WM_GETICON, ICON_SMALL as usize, 0) as HICON;
            }
            if icon.hIcon.is_null() { icon.hIcon = LoadIconW(null_mut(), IDI_APPLICATION); }
            let updated = changed && self.installed.get() && Shell_NotifyIconW(NIM_MODIFY, &icon) != 0;
            if !updated && Shell_NotifyIconW(NIM_ADD, &icon) == 0 {
                self.fail("托盘不可用，关闭窗口将退出");
                return false;
            }
        }
        if count == 0 { self.release_unread_icon(); }
        self.installed.set(true);
        true
    }

    fn notify(&self, target: Value) {
        self.event("message", target.clone());
        if !self.update_indicators() || target["first"] != true { return }
        let mut icon = self.icon();
        icon.uFlags = NIF_INFO;
        icon.dwInfoFlags = NIIF_NOSOUND;
        for (slot, unit) in icon.szInfo.iter_mut().zip("AIgirl 有新消息".encode_utf16()) { *slot = unit; }
        if unsafe { Shell_NotifyIconW(NIM_MODIFY, &icon) } != 0 {
            *self.balloon_target.borrow_mut() = Some(target);
        } else {
            self.event("error", "新消息已保存，系统通知发送失败".into());
        }
    }

    fn quit(&self) {
        self.closing.set(true);
        self.remove();
        self.window.state::<Backend>().request_shutdown();
        self.window.app_handle().exit(0);
    }

    fn menu(&self) {
        let paused = self.paused.get();
        let label = if paused { w!("恢复主动会话") } else { w!("暂停主动会话") };
        unsafe {
            let mut point = POINT::default();
            let menu = CreatePopupMenu();
            if menu.is_null() { self.fail("托盘菜单不可用，关闭窗口将退出"); return }
            GetCursorPos(&mut point);
            AppendMenuW(menu, MF_STRING, OPEN, w!("打开 AIgirl"));
            if !self.unread.borrow().is_empty() {
                AppendMenuW(menu, MF_STRING, VIEW_UNREAD, w!("查看新消息"));
            }
            AppendMenuW(menu, MF_STRING, PAUSE, label);
            AppendMenuW(menu, MF_SEPARATOR, 0, null());
            AppendMenuW(menu, MF_STRING, QUIT, w!("彻底退出"));
            SetForegroundWindow(self.hwnd);
            TrackPopupMenu(menu, TPM_RIGHTBUTTON, point.x, point.y, 0, self.hwnd, null());
            DestroyMenu(menu);
            PostMessageW(self.hwnd, WM_NULL, 0, 0);
        }
    }

    fn menu_command(&self, selected: usize) {
        match selected {
            OPEN => self.show(None),
            VIEW_UNREAD => {
                let target = self.unread.borrow().last().cloned();
                self.show(target);
            }
            PAUSE => {
                let cmd: &[u8] = if self.paused.get() { b"resume\n" } else { b"pause\n" };
                if !self.window.state::<Backend>().command(cmd) {
                    self.fail("宿主连接已断开，关闭窗口后请重新启动");
                }
            }
            QUIT => self.quit(),
            _ => {}
        }
    }
}

pub fn receive(data: Value) {
    desktop(|d| {
        if d.closing.get() { return }
        if let Some(unread) = data["unread"].as_array() {
            // 宿主按每位伴侣最新未读的发布时间升序排列。
            d.unread.borrow_mut().clone_from(unread);
            let mut balloon = d.balloon_target.borrow_mut();
            if balloon.as_ref().is_some_and(|target|
                !unread.iter().any(|item| item["session_id"] == target["session_id"])) {
                *balloon = None;
            }
        }
        if let (Some(resident), Some(paused)) = (data["resident"].as_bool(), data["paused"].as_bool()) {
            d.paused.set(paused);
            d.resident.set(resident);
            if !resident && unsafe { IsWindowVisible(d.hwnd) } == 0 { d.show(None); }
            d.update_indicators();
            d.event("settings", data);
        } else if data["session_id"].is_string() && data["message_id"].is_string() {
            d.notify(data);
        } else if data["error"].is_string() {
            d.show(None);
            d.event("error", data["error"].clone());
        }
    })
}

pub fn disconnected() {
    desktop(|d| d.fail("后台已停止，关闭窗口后请重新启动"));
}

pub fn hide_on_close() -> bool {
    let mut prevented = false;
    desktop(|d| {
        if !d.resident.get() || d.closing.get() || d.hiding.get() {
            d.closing.set(true);
            return;
        }
        prevented = true;
        if !d.ensure_icon() { return }
        d.hiding.set(true);
        let script = format!("location.origin === {} && window.harnessPrepareHide?.() === true", d.origin);
        let app = d.window.app_handle().clone();
        if d.window.eval_with_callback(script, move |result| {
            let _ = app.run_on_main_thread(move || desktop(|d| {
                if !d.hiding.replace(false) || d.closing.get() || !d.resident.get() { return }
                if result != "true" || unsafe { SetTimer(d.hwnd, CHECK_ICON, 5000, None) } == 0 || d.window.hide().is_err() {
                    d.fail("无法安全留在后台，关闭窗口将退出");
                }
            }));
        }).is_err() {
            d.fail("无法清理窗口，关闭窗口将退出");
        }
    });
    prevented
}

unsafe extern "system" fn window_proc(hwnd: HWND, msg: u32, wp: WPARAM, lp: LPARAM, _: usize, _: usize) -> LRESULT {
    desktop(|d| match msg {
        CALLBACK if wp == 1 => match lp as u32 {
            WM_LBUTTONUP => d.show(None),
            NIN_BALLOONUSERCLICK => {
                let target = d.balloon_target.borrow().clone();
                d.show(target);
            }
            WM_RBUTTONUP => d.menu(),
            _ => {}
        },
        WM_TIMER if wp == CHECK_ICON => { d.ensure_icon(); }
        WM_COMMAND if lp == 0 && d.installed.get() => d.menu_command(wp),
        WM_ENDSESSION if wp != 0 => d.quit(),
        WM_DESTROY => { d.closing.set(true); d.remove(); }
        _ if msg == d.taskbar_created && d.installed.get() => { d.ensure_icon(); }
        _ => {}
    });
    DefSubclassProc(hwnd, msg, wp, lp)
}
