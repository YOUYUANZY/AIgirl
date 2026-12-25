//! 启动器由 rustc 独立编译。它只可向同一登录会话的桌面发出无参数唤回信号。
use std::{ffi::c_void, path::Path};

#[link(name = "kernel32")]
extern "system" {
    fn OpenEventW(access: u32, inherit: i32, name: *const u16) -> *mut c_void;
    fn SetEvent(handle: *mut c_void) -> i32;
    fn CloseHandle(handle: *mut c_void) -> i32;
}

pub fn name(data: &Path) -> Option<Vec<u16>> {
    use std::os::windows::ffi::OsStrExt;
    let mut key = 0xcbf29ce484222325u64;
    // 保持不同版本的启动器与桌面之间的命名稳定。权限由事件的 ACL 判定。
    for unit in data.canonicalize().ok()?.as_os_str().encode_wide() {
        key = (key ^ u64::from(unit)).wrapping_mul(0x100000001b3);
    }
    Some(format!("Local\\AIgirl-restore-{key:016x}\0").encode_utf16().collect())
}

pub fn existing(data: &Path) -> bool {
    let Some(name) = name(data) else { return false };
    unsafe {
        let signal = OpenEventW(0x0002, 0, name.as_ptr()); // EVENT_MODIFY_STATE
        if signal.is_null() {
            return false;
        }
        let restored = SetEvent(signal) != 0;
        CloseHandle(signal);
        restored
    }
}
