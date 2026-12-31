//! 跨进程文件锁：独占锁 + 超时（对齐 core/fslock.py）。

use std::fs::{self, File, OpenOptions};
use std::io::Write;
use std::path::{Path, PathBuf};
use std::time::{Duration, Instant};

use fs2::FileExt;

#[derive(Debug, Clone)]
pub struct LockError {
    pub message: String,
    pub is_timeout: bool,
}

pub struct LockGuard {
    file: File,
    _lock_path: PathBuf,
}

impl Drop for LockGuard {
    fn drop(&mut self) {
        let _ = FileExt::unlock(&self.file);
    }
}

/// 获取目标文件对应的 `<target>.lock` 独占锁。
pub fn acquire_lock(target: &Path, timeout: Duration) -> Result<LockGuard, LockError> {
    let abs = if target.is_absolute() {
        target.to_path_buf()
    } else {
        std::env::current_dir().unwrap_or_default().join(target)
    };
    if let Some(parent) = abs.parent() {
        let _ = fs::create_dir_all(parent);
    }
    let lock_path = PathBuf::from(format!("{}.lock", abs.to_string_lossy()));
    if lock_path.is_dir() {
        return Err(LockError {
            message: format!("锁文件路径被同名目录占用，无法加锁: {}（请删除该目录后重试）", lock_path.display()),
            is_timeout: false,
        });
    }
    let mut file = OpenOptions::new()
        .read(true)
        .write(true)
        .create(true)
        .open(&lock_path)
        .map_err(|e| LockError { message: e.to_string(), is_timeout: false })?;
    if file.metadata().map(|m| m.len() == 0).unwrap_or(false) {
        let _ = file.write_all(&[0u8]);
        let _ = file.flush();
    }
    let deadline = Instant::now() + timeout;
    loop {
        match file.try_lock_exclusive() {
            Ok(()) => return Ok(LockGuard { file, _lock_path: lock_path }),
            Err(_) => {
                if Instant::now() >= deadline {
                    return Err(LockError {
                        message: format!(
                            "获取文件锁超时（{}s）: {}，另一实例正在操作同一文件",
                            timeout.as_secs_f32(),
                            lock_path.display()
                        ),
                        is_timeout: true,
                    });
                }
                std::thread::sleep(Duration::from_millis(20));
            }
        }
    }
}
