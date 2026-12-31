# rust_demo — 编码转换工具 v4.4.0（Rust + GPUI 正式版）

由原版 Python/Tk 工程 1:1 复刻而来的正式实现（`EncodingTool` 4.4.0，窗口标题
`编码转换工具 v4.4.0`），界面设计、文案、交互与功能对齐原版。原 Python/Tk 版本已从仓库移除（可在 git 历史中查看）。

- 单 exe：`target/release/EncodingTool.exe`（约 11 MB）
- 工具链：`rust-toolchain.toml` 固定 `stable-x86_64-pc-windows-msvc`
- 依赖：`gpui 0.3.0` + `gpui_platform 0.3.0`、`encoding_rs`、`serde/serde_json`、`rfd`、
  `unicode-general-category`、`fs2`、`raw-window-handle`
- release 为 Windows GUI 子系统（`#![cfg_attr(not(debug_assertions), windows_subsystem = "windows")]`），
  启动不会弹出控制台（cmd）窗口；debug 构建保留控制台便于看日志。
- release 配置：`opt-level=3`、`lto="fat"`、`codegen-units=1`、`strip=true`、`panic="abort"`

## 运行与构建

```bash
cd rust_demo
cargo build --release
target/release/EncodingTool.exe     # 或 cargo run --release
cargo test                          # core 单测（编码探测 / 方案打分 / 自动修复 / 重命名与撤销）
```

## 源码结构

| 路径 | 说明 |
|---|---|
| `src/main.rs` | 入口：`mod core; mod text_input; mod ui; fn main() { ui::app::run(); }` |
| `src/ui/app.rs` | 主窗口：顶栏（自绘标题栏 + 菜单 + 键帽 + 窗口按钮）、左侧栏（工作区导航 / 当前任务 / 最近处理 / 运行日志）、右侧上下文栏（任务进展 / 快捷操作 / 当前文件）、状态栏、Toast、快捷键与菜单动作分发、`ET_AUTO` 调试自动化 |
| `src/ui/rename_page.rs` | 工作区 01「文件名转换」：编码方案卡（推荐方案 + 全部候选 + 自定义编码 + 编码说明）、审核表（搜索 / 分段筛选 / 全选 / 右键菜单 / 预览 / 重试 / 详情）、执行 / 撤销 / 重新扫描、结果摘要条 |
| `src/ui/preview_page.rs` | 工作区 02「文本诊断与预览」：文件信息、推荐编码、候选列表 + 筛选、可疑字符横幅与逐行高亮、内容预览（只读 / 可编辑、全文、复制、定位异常）、另存为 / 导出诊断报告 / 应用到文件名转换 / 带回编码 |
| `src/ui/dialogs.rs` | 应用内模态框：消息 / 详情、确认（有损转换、覆盖确认、全文读取）、另存为（转码保存）、自定义编码方案；转码保存全流程（严格预检 → 原子写 → 备份 → 复检 → 重探测） |
| `src/ui/menu.rs` | 弹出菜单：文件 / 工具 / 帮助、预览「更多」、审核表行右键、最近处理「查看全部」 |
| `src/ui/theme.rs` / `icons.rs` / `widgets.rs` | 主题令牌（对齐 `encoding_tool/config.py`）、内联 SVG 图标、按钮 / 复选框 / 胶囊 / 步进徽标 / 进度条等控件 |
| `src/text_input.rs` | 自绘单行输入框（`EntityInputHandler`，真实中文 IME、选区、剪贴板快捷键） |
| `src/core/*.rs` | 由原版 `encoding_tool/core` 移植：`probe`（编码探测与评分）、`renamer`（扫描 / 计划 / 执行 / 撤销 / journal）、`schemes`（文件名方案打分）、`textio`（探测读取 / 全文读取 / 原子保存与备份）、`report`（诊断报告）、`recent`、`log`、`config`、`encodings`、`codec` 等 |
| `src/core/tests.rs` | 6 个单测：规范化 / 文件名转换往返 / 探测评分 / 方案排序 / 文件名自动修复判定 / 文本双重编码修复 |
| `build.rs` / `app.ico` | 构建脚本：把 `rust_demo/app.ico`（原版图标）编译为 exe 图标资源（ID 1，经 `rc.exe`，在纯 ASCII 临时目录编译以避开中文路径）；运行时由 `apply_window_icon` 通过 `WM_SETICON` 设置大/小图标，任务栏与 Alt+Tab 显示原版图标 |

## 界面要点（与原版对齐）

- 窗口初始 1324×784 逻辑 px（200% DPI 下约 2649×1567 物理像素），最小 760×480；无系统标题栏，自绘 34px 顶栏。
- 自绘标题栏的拖动区用 `WindowControlArea::Drag`（Windows 命中测试返回 `HTCAPTION`），由系统原生处理
  拖动、贴边分屏和双击最大化/还原；最小化 / 最大化·还原 / 关闭按钮自行处理，最大化后图标切换为「还原」。
- 左侧栏 216px：绿色 ⇄ 徽标 +「编码转换工具 / 桌面版 v4.4.0」、「工作区」导航（文件名转换 / 文本诊断）、
  「当前任务」+ 路径列表 +「清空全部（N）」、「最近处理」+ 最近 3 条 +「查看全部（N）」、底部「运行日志」。
- 右侧栏 170px：任务进展（3 步 / 4 步）、快捷操作（按页面 4 项）、当前文件；可折叠，窗口宽 < 1200 自动隐藏、≥ 1280 自动显示（手动折叠后不再自动切换）。
- 工作区 02：左列文件信息 + 推荐编码卡 + 全部候选（可筛选），右侧可疑字符横幅 + 工具栏 + 内容预览（行号、异常字符着色、跳转行高亮）+ 底部提示。
- 运行日志面板（高 170）：刷新 / 清空 / 打开日志目录 / 关闭；状态栏含忙碌进度条、上次扫描信息与「运行日志」开关。
- 配色、字号（8pt–17pt 折算 px）与圆角、间距均按 `config.py` / `theme.py` 原值。

## 复刻范围

- 文件名转换：添加文件 / 文件夹（+ 菜单与拖拽）、递归开关、方案打分与推荐、候选点选、自定义编码方案与预设、编码说明、
  扫描、分段筛选（全部 / 可转换 / 需确认 / 失败）、搜索过滤、全选 / 取消选中、行内「预览 / 重试 / 详情」、
  行右键菜单（预览诊断 / 自动编号避让 / 重试执行 / 查看详情 / 恢复跟随全局源编码）、批量执行、撤销上次（journal 持久化，
  跨启动可撤销，撤销后自动重扫）、冲突自动编号、失败重试、单文件源编码覆盖（从文本诊断带回）、结果摘要与「打开所在目录」。
- 文本诊断：打开文件 / 最近文件 / 拖入、候选编码探测与自动选择、推荐与歧义提示（西里尔歧义）、候选筛选、
  可疑字符统计与「定位到第 N 行」、编辑区着色、可编辑切换、显示全文（含软 / 硬上限保护）、复制全文、
  另存为（全文件严格预检 → 有损确认 → 编码 / 换行 / BOM / 备份选项 → 覆盖确认 → 原子保存 → 复检 → 重探测）、
  在默认程序 / 记事本打开、导出诊断报告（Markdown）、应用到文件名转换 / 带回编码并返回（区分全局与单文件覆盖语义）。
- 全局：文件 / 工具 / 帮助菜单、最近记录（文件菜单、侧栏「查看全部」、清除记录）、运行日志面板与日志文件、
  用户数据目录、关于对话框、状态栏、Toast（含「撤销」动作）、快捷键（Ctrl+O / Ctrl+1 / Ctrl+2 / Ctrl+L / Ctrl+Q / F1 / F5 /
  Esc / Alt+F / Alt+T / Alt+H / 对话框 Enter / Esc）、文件与文件夹拖入分发。

## 验证方式

- `cargo test`：4 项 core 单测通过（含 `probe_parity_with_python`）。
- 界面走查：开发期用工程外临时脚本启动 exe，通过环境变量 `ET_AUTO` 驱动脚本化操作
  （如 `1500:paths=<路径>;2200:scan;3600:undo`、`probe=<文件>`、`saveas`、`savedlg=<路径>`、`saveapply`、
  `opencustom`、`menu0/1/2`、`more`、`about` 等，命令格式 `毫秒:命令;毫秒:命令`），再用 Win32 `PrintWindow`
  截图与原版逐页对比。`ET_AUTO` 仅在设置了该环境变量时生效，平时无副作用。
- 已知与原版的差异：另存为 / 自定义编码 / 消息对话框为应用内模态框（原版为独立 Tk 窗口）；
  单文件选择、保存位置选择使用原生系统对话框（`rfd`）；长任务为同步执行（原版为后台线程 + 不定进度动画，本版忙碌态为静态进度条）。

## 自动检测 / 自动修复 与 快捷键（2026-12-31 新增）

- 自动检测（`core/autofix.rs`）：
  - 文件名：方案打分后按阈值判定 `Confident / Suggested / Ambiguous`（score ≥ 70、与不同编码家族的第二名分差 ≥ 8、覆盖率 ≥ 45%、可读性 ≥ 60%；分差 < 3 视为歧义）。
    文件名转换页编码方案卡显示「自动检测」提示条：高置信度显示「一键修复」，中等置信度显示「采用推荐并全选」，就绪时提示点「执行重命名」；
    只自动选方案 / 勾选，实际重命名仍需人工点执行（可撤销）。
  - 目录监控：方案卡头部「监控目录 / ■ 停止监控」，每 2 秒比对目录快照，新增/改名的疑似乱码文件名会自动加入任务、自动扫描并 Toast 提示。
  - 文本内容：检测「双重编码」乱码（如 UTF-8 被按 Latin-1 / GBK 解读后保存的文本），在可疑字符条下方显示「自动检测到文本乱码」：
    [修复预览]（仅内存显示）/ [另存为修复结果…] / [覆盖原文件（备份 .bak）]；保存沿用严格预检 + 备份 + 原子写 + 复验流程。
- 快捷键：
  - 应用级：`Ctrl+O` 打开、`Ctrl+1/2` 切页、`Ctrl+L` 日志、`Ctrl+Q` 退出、`F1` 关于、`F5` 重新扫描/探测、`Esc`、`Alt+F/T/H`；
    新增 `Ctrl+Z` 撤销上次重命名（预览页为退出修复预览）、`Ctrl+A` 全选可转换、`Ctrl+D` 取消选中、`Ctrl+S` 另存为…、
    `Ctrl+F` 聚焦搜索、`Enter` 执行主按钮（扫描/执行重命名）。
  - 输入框内（TextInput 上下文，优先于页面快捷键）：`←/→ Home End Backspace Delete`、`Shift+←/→`、`Shift+Home/End`、
    `Ctrl+←/→` 按词移动、`Ctrl+Backspace/Ctrl+Delete` 按词删除、`Ctrl+A/C/V/X`、`Ctrl+Z` 撤销、`Ctrl+Y` / `Ctrl+Shift+Z` 重做、`Enter`。
  - 按键绑定集中在 `src/text_input.rs::bind_keys`（`TextInput` 上下文）与 `src/ui/app.rs::bind_app_keys`（`!TextInput` 上下文）。

## 改进版功能（2026-12-31，第二轮）

- **工作区 03 批量文本修复**（侧栏第三项 / `Ctrl+3`）：添加文件或文件夹 → 自动检测双重编码乱码（先按 UTF-8 尝试，再探测）+ 前后对比预览 →
  「开始批量修复」先弹预演确认（可导出 Markdown 报告）→ 覆盖原文件（每个文件自动 `.bak`）或另存到目录；支持「回滚上次批量修复」（按 `.bak` 清单恢复）。
- **执行前预演（dry-run）**：文件名转换点「执行重命名」/ Enter 先弹预演对话框（清单：原名→新名、单文件覆盖、冲突跳过原因），
  可复制/导出报告，确认后才真正执行；执行日志仍写入可撤销 journal。
- **方案规则记忆**：编码方案卡「方案规则」管理扩展名（`.srt` / `*.srt`）或目录路径规则 → 自动采用对应编码；「最近方案」快捷标签置顶在方案卡内。
- **文本诊断增强**：页内查找（`Ctrl+F` 聚焦、回车搜索、上一处/下一处、跳转行高亮）、输入 `:行号` 回车跳转指定行、
  修复前后「并排对比」、剪贴板文本直接诊断（工具栏「剪贴板诊断」）。
- **目录监控增强**：多目录监控、暂停 / 恢复、忽略目录（.git/node_modules/$RECYCLE.BIN/__pycache__）、
  托盘图标（点击恢复窗口）、最小化自动隐藏到托盘、发现乱码文件时托盘气泡通知。
- **性能**：重命名扫描与文本探测改为后台线程（UI 不卡顿，Esc 取消丢弃结果，状态栏动画进度条）；审核表按视口窗口化渲染（固定行高 38px）。
- **工程化**：0 编译警告；panic 写入应用日志；exe 带 VERSIONINFO（资源管理器属性可见 4.4.0.0）；
  `rust_demo/package_portable.py` 生成便携版 zip（`dist/EncodingTool-Rust-portable-4.4.0.zip`）。

## 附录：性能切片阶段的实测（2026-12-29，本机 200% DPI，2880×1800 屏）

> 正式版已替换切片入口；`bench_resize.py`、`ime_check.py`、`screenshot.png`、`ime_*.png` 为切片阶段的基准/验证脚本与截图，
> 其中脚本依赖切片专用的 `RUST_DEMO_BENCH` / `RUST_DEMO_TRACE` 输出，现仅作历史参考。

| 指标 | Tk 绿色版 4.4.0 | Rust + GPUI 切片 |
|---|---|---|
| 拖边缩放 | 190–320 ms/步（约 3 fps） | 139–140 帧 / 2241 ms → 等效 62 fps；帧间隔 avg 15.9–16.0 / p95 16.9–17.1 / max 17.6–18.8 ms |
| exe / 包体 | 28 MB（PyInstaller one-dir） | 7.97 MB 单 exe（加输入框 8.46 MB） |
| 常驻内存（WorkingSet） | ~42 MB | 52–54 MB |
| 私有提交 | — | 空闲 ~56 MB；放大后 ~305 MB 不回落；小尺寸循环 3 轮 92–105 MB，不随次数累积 |
| 冷启动到窗口出现 | — | 首次 1.16 s，之后 0.17–0.20 s |

三轮基准帧数 139 / 140 / 139。

中文 IME 验证（切片阶段 `ime_check.py`，真实 Win+Space + `SendInput`）6 项全过：

| # | 断言 | 证据 |
|---|---|---|
| 1 | Win+Space 切中文后进入组合态 | `INPUT mark content="n" marked=Some(0..1)` |
| 2 | 组合串经 `WM_IME_COMPOSITION` 到达输入框 | `INPUT mark content="ni'hao" marked=Some(0..6)` |
| 3 | 空格上屏「你好」，标记清除，UTF-16 光标正确 | `INPUT commit content="你好" marked=None selected=6..6` |
| 4 | 退格按字符删 | `commit content="你"` → `commit content=""` |
| 5 | 英文布局 ASCII 直输 | `INPUT commit content="txt" marked=None` |
| 6 | 实时过滤联动 | `FILTER count=34 query="txt" segment=0` |

- 切片阶段的说明（保留备查）：GPUI Windows 后端走 IMM32（`ImmSetCompositionWindow` / `ImmSetCandidateWindow` +
  `bounds_for_range`）；未处理 `WM_IME_ENDCOMPOSITION`；ChsIME 切换后偶发 >0.5 s 冷启动；组合期间不要抢前台焦点；
  Tk 卡顿根因是每个控件是独立子窗口、resize 时整窗逐子窗口重绘，而 GPUI 整窗一张 GPU surface 一帧重绘；
  工具链必须 MSVC（gnu 的 ld 会把中文路径写乱、gpui 的 windows-manifest 需要 windres）。
