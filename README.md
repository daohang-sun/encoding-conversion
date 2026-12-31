# 编码转换工具 v4.4.0（EncodingTool · Rust + GPUI）

修复「乱码文件名 / 乱码文本」的桌面工具：把被错误编码解读的文件名与文本还原可读，并保证每一步都可预览、可撤销。
当前版本用 Rust + GPUI 重写（单 exe 约 11 MB，原生 Windows 渲染，界面与交互 1:1 对应原 Python/Tk 版本；原版已从仓库移除，可在 git 历史中查看）。

## 功能

- **工作区 01 · 文件名转换**
  自动识别乱码文件名并给出候选编码方案（评分 + 置信度），自动勾选可转换项；
  执行前先弹预演清单（原名→新名、冲突跳过原因，可导出 Markdown），确认后重命名；支持一键撤销（journal 跨启动保留）、右键行操作、冲突自动编号、单文件源编码覆盖。
- **工作区 02 · 文本诊断**
  多编码探测与候选评分、逐行预览（支持编辑）、可疑字符高亮与定位、页内查找 / `:行号` 跳转、
  另存为（严格预检 → 原子写 → 备份 → 复验 → 重探测）、导出诊断报告、把编码带回文件名转换；
  **文本内容自动修复**：检测「双重编码」乱码（如 UTF-8 被按 Latin-1/GBK 解读），支持修复预览、并排对比、另存副本或覆盖原文件（自动 `.bak`）。
- **工作区 03 · 批量文本修复**
  批量检测文本乱码 → 修复前后对比 → 预演确认 → 统一覆盖（逐文件 `.bak`）或另存目录 → 一键回滚。
- **自动化与辅助**
  编码方案规则记忆（扩展名 / 目录 → 编码方案）、最近方案快捷标签、多目录监控（发现新乱码文件名自动加入并扫描，可暂停、忽略 `.git` 等目录）、
  系统托盘图标与气泡通知、最小化到托盘、运行日志、诊断报告导出。
- **快捷键**
  `Ctrl+O` 打开、`Ctrl+1/2/3` 切换工作区、`Ctrl+Z` 撤销、`Ctrl+A` 全选、`Ctrl+D` 取消选中、`Ctrl+S` 另存为、
  `Ctrl+F` 搜索、`Ctrl+L` 日志、`Ctrl+Q` 退出、`Enter` 执行主按钮、`F1` 关于、`F5` 刷新、`Esc` 取消 / 关闭；
  输入框内支持 `Ctrl+Z/Y`、`Ctrl+←/→`、`Ctrl+Backspace/Delete`、`Shift+Home/End` 等编辑键。

## 运行

直接运行 `rust_demo/target/release/EncodingTool.exe`（或 `dist/EncodingTool-Rust-portable-4.4.0.zip` 便携包）。
用户数据位于 `%LOCALAPPDATA%\EncodingTool`（日志、最近记录、撤销日志、方案规则）。

## 构建与测试

```bash
cd rust_demo
cargo build --release      # 产物 target/release/EncodingTool.exe
cargo test                 # core 单元测试（6 项）
py package_portable.py     # 生成便携版 zip 到 ../dist/
```

要求：Rust 稳定版（`rust-toolchain.toml` 固定 `stable-x86_64-pc-windows-msvc`），Windows Kits 的 `rc.exe`（用于嵌入 exe 图标与版本信息，缺失时自动跳过）。

## 目录

- `rust_demo/` —— 全部源码（`src/core` 核心算法、`src/ui` 界面、`src/text_input.rs` 输入框、`build.rs` 资源脚本、`app.ico` 图标）；详见 `rust_demo/README.md`
- `docs/` —— 改造方案、规划与交接评审文档
- `dist/` —— 便携版压缩包（构建产物，不入库）

## 贡献者

- 作者 / 维护：[daohang-sun](https://github.com/daohang-sun)
- AI 协作开发：[DeepSeek](https://www.deepseek.com)（界面复刻、功能实现与回归测试）

## 许可证

本项目采用 [MIT](LICENSE) 许可证。
