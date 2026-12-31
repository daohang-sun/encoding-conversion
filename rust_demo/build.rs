//! 构建脚本：把 `rust_demo/app.ico`（原版图标）作为图标资源（ID 1）编进 exe，
//! 让任务栏、Alt+Tab、资源管理器和窗口都显示「编码转换工具」自己的图标（与原版一致）。
//!
//! 注意：本工程位于中文路径下，rc.exe 无法处理含非 ASCII 字符的路径/参数，
//! 所以把 .ico 与 .rc 复制到纯 ASCII 的临时目录里编译，再把生成的 .res 交给链接器。

use std::path::{Path, PathBuf};
use std::process::Command;

fn find_rc() -> Option<PathBuf> {
    if let Ok(p) = std::env::var("RC_EXE") {
        let p = PathBuf::from(p);
        if p.is_file() {
            return Some(p);
        }
    }
    let mut roots = vec![
        PathBuf::from(r"C:\Program Files (x86)\Windows Kits\10\bin"),
        PathBuf::from(r"C:\Program Files\Windows Kits\10\bin"),
    ];
    if let Ok(sdk) = std::env::var("WindowsSdkDir") {
        roots.push(PathBuf::from(sdk).join("bin"));
    }
    let mut candidates: Vec<(Vec<u32>, PathBuf)> = Vec::new();
    for root in roots {
        let Ok(rd) = std::fs::read_dir(&root) else { continue };
        for entry in rd.flatten() {
            let name = entry.file_name().to_string_lossy().into_owned();
            let ver: Vec<u32> = name.split('.').filter_map(|s| s.parse().ok()).collect();
            if ver.is_empty() {
                continue;
            }
            for arch in ["x64", "x86", "arm64"] {
                let rc = entry.path().join(arch).join("rc.exe");
                if rc.is_file() {
                    candidates.push((ver.clone(), rc));
                }
            }
        }
    }
    candidates.sort_by(|a, b| b.0.cmp(&a.0));
    if let Some((_, p)) = candidates.into_iter().next() {
        return Some(p);
    }
    // 最后尝试 PATH 上的 rc.exe
    if Command::new("rc.exe").arg("/?").output().is_ok() {
        return Some(PathBuf::from("rc.exe"));
    }
    None
}

fn main() {
    println!("cargo:rerun-if-changed=build.rs");

    if std::env::var("CARGO_CFG_TARGET_OS").as_deref() != Ok("windows") {
        return;
    }
    let manifest = PathBuf::from(std::env::var("CARGO_MANIFEST_DIR").unwrap());
    let ico = manifest.join("app.ico");
    println!("cargo:rerun-if-changed={}", ico.display());
    if !ico.is_file() {
        println!("cargo:warning=未找到 app.ico，跳过图标资源");
        return;
    }
    let Some(rc_exe) = find_rc() else {
        println!("cargo:warning=未找到 rc.exe，跳过图标资源");
        return;
    };

    // 纯 ASCII 的临时构建目录（避免 rc.exe 在中文路径上失败）
    let ascii_ok = |p: &Path| p.to_string_lossy().is_ascii();
    let mut tmp = std::env::temp_dir().join("encoding_tool_icon_build");
    if !ascii_ok(&tmp) {
        tmp = PathBuf::from(r"C:\ProgramData\encoding_tool_icon_build");
    }
    if std::fs::create_dir_all(&tmp).is_err() {
        println!("cargo:warning=无法创建图标构建临时目录，跳过图标资源");
        return;
    }
    let ico_tmp = tmp.join("app.ico");
    if std::fs::copy(&ico, &ico_tmp).is_err() {
        println!("cargo:warning=复制 app.ico 失败，跳过图标资源");
        return;
    }
    let rc_tmp = tmp.join("app.rc");
    let ico_escaped = ico_tmp.to_string_lossy().replace('\\', "\\\\");
    // 图标（ID 1）+ VERSIONINFO（版本号 / 产品信息，资源管理器属性页可见）
    let rc_content = format!(
        "1 ICON \"{ico_escaped}\"\n\
1 VERSIONINFO\n\
FILEVERSION 4,4,0,0\n\
PRODUCTVERSION 4,4,0,0\n\
FILEFLAGSMASK 0x3fL\n\
FILEFLAGS 0x0L\n\
FILEOS 0x40004L\n\
FILETYPE 0x1L\n\
FILESUBTYPE 0x0L\n\
BEGIN\n\
  BLOCK \"StringFileInfo\"\n\
  BEGIN\n\
    BLOCK \"040904b0\"\n\
    BEGIN\n\
      VALUE \"CompanyName\", \"EncodingTool\"\n\
      VALUE \"FileDescription\", \"Encoding Converter (Rust + GPUI)\"\n\
      VALUE \"FileVersion\", \"4.4.0.0\"\n\
      VALUE \"InternalName\", \"EncodingTool\"\n\
      VALUE \"LegalCopyright\", \"MIT License\"\n\
      VALUE \"OriginalFilename\", \"EncodingTool.exe\"\n\
      VALUE \"ProductName\", \"EncodingTool\"\n\
      VALUE \"ProductVersion\", \"4.4.0\"\n\
    END\n\
  END\n\
  BLOCK \"VarFileInfo\"\n\
  BEGIN\n\
    VALUE \"Translation\", 0x409, 1200\n\
  END\n\
END\n"
    );
    if std::fs::write(&rc_tmp, rc_content).is_err() {
        println!("cargo:warning=写入 app.rc 失败，跳过图标资源");
        return;
    }
    let res_tmp = tmp.join("app.res");
    let _ = std::fs::remove_file(&res_tmp);
    let output = Command::new(&rc_exe)
        .arg("/nologo")
        .arg("/fo")
        .arg(&res_tmp)
        .arg(&rc_tmp)
        .output();
    match output {
        Ok(o) if o.status.success() && res_tmp.is_file() => {
            println!("cargo:rustc-link-arg-bins={}", res_tmp.display());
        }
        Ok(o) => {
            println!(
                "cargo:warning=图标资源编译失败（rc 退出码 {:?}）：{}",
                o.status.code(),
                String::from_utf8_lossy(&o.stdout).trim()
            );
        }
        Err(e) => {
            println!("cargo:warning=无法运行 rc.exe（{}），跳过图标资源", e);
        }
    }
}
