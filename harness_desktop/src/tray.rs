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
    target: RefCell<Option<Value>>,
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
            target: RefCell::new(None),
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
            if app.run_on_main_thread(|| desktop(|d| d.show(false))).is_err() {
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

    fn show(&self, locate: bool) {
        if self.closing.get() { return }
        self.hiding.set(false);
        unsafe { KillTimer(self.hwnd, CHECK_ICON); }
        let _ = self.window.show();
        let _ = self.window.unminimize();
        let _ = self.window.set_focus();
        let next = if locate { self.target.borrow().clone() } else { None };
        self.event("open", next.unwrap_or(Value::Null));
    }

    fn remove(&self) {
        if self.installed.replace(false) {
            let icon = self.icon();
            unsafe { Shell_NotifyIconW(NIM_DELETE, &icon); }
        }
    }

    fn fail(&self, message: &str) {
        if self.closing.get() { return }
        self.remove();
        self.resident.set(false);
        self.show(false);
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

    fn ensure_icon(&self) -> bool {
        let mut icon = self.icon();
        icon.uFlags = NIF_TIP;
        let tip = if self.paused.get() { "AIgirl · 主动会话已暂停" } else { "AIgirl" };
        for (slot, unit) in icon.szTip.iter_mut().zip(tip.encode_utf16()) { *slot = unit; }
        unsafe {
            if self.installed.get() && Shell_NotifyIconW(NIM_MODIFY, &icon) != 0 {
                return true;
            }
            icon.uFlags |= NIF_MESSAGE | NIF_ICON;
            icon.uCallbackMessage = CALLBACK;
            icon.hIcon = SendMessageW(self.hwnd, WM_GETICON, ICON_SMALL as usize, 0) as HICON;
            if icon.hIcon.is_null() { icon.hIcon = LoadIconW(null_mut(), IDI_APPLICATION); }
            if Shell_NotifyIconW(NIM_ADD, &icon) == 0 {
                self.fail("托盘不可用，关闭窗口将退出");
                return false;
            }
        }
        self.installed.set(true);
        true
    }

    fn notify(&self, target: Value) {
        self.event("message", target.clone());
        if target["first"] != true { return }
        if !self.ensure_icon() { return }
        let mut icon = self.icon();
        icon.uFlags = NIF_INFO;
        icon.dwInfoFlags = NIIF_NOSOUND;
        for (slot, unit) in icon.szInfo.iter_mut().zip("AIgirl 有新消息".encode_utf16()) { *slot = unit; }
        if unsafe { Shell_NotifyIconW(NIM_MODIFY, &icon) } != 0 {
            *self.target.borrow_mut() = Some(target);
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
            OPEN => self.show(false),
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
        if let (Some(resident), Some(paused)) = (data["resident"].as_bool(), data["paused"].as_bool()) {
            d.paused.set(paused);
            d.resident.set(resident);
            if resident {
                d.ensure_icon();
            } else {
                if unsafe { IsWindowVisible(d.hwnd) } == 0 { d.show(false); }
                d.remove();
            }
            d.event("settings", data);
        } else if data["session_id"].is_string() && data["message_id"].is_string() {
            d.notify(data);
        } else if data["error"].is_string() {
            d.show(false);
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
            WM_LBUTTONUP => d.show(false),
            NIN_BALLOONUSERCLICK => d.show(true),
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
