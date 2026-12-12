<p align="center">
  <img src="./assets/logo.svg" alt="MC Mod Auto-Updater Logo" width="120" />
</p>

<h1 align="center">MC Mod Auto-Updater</h1>

<p align="center">
  <a href="./README.md">English</a> | <strong>简体中文</strong>
</p>

<p align="center">
  <img src="https://img.shields.io/badge/Agent%20Skill-Compatible-blue" alt="Agent Skill Compatible" />
  <img src="https://img.shields.io/badge/Platform-Windows%2010%2F11-0078D6" alt="Windows 10/11" />
  <img src="https://img.shields.io/badge/Python-3.10%2B%20(stdlib%20only)-3776AB" alt="Python 3.10+ 仅标准库" />
  <img src="https://img.shields.io/badge/License-MIT-green" alt="MIT License" />
</p>

一个专为 **AI Agent**（Antigravity、Claude Code、Cursor、OpenAI Codex、Gemini CLI 等支持 Agent Skills 的智能体）打造的 Minecraft 模组自动更新技能。它能够脱离任何启动器，自动扫描、分析依赖、分批更新模组，并在**独立的静音 Windows 隐藏桌面**中启动游戏完成真机验证——全程不弹窗、不抢占键鼠焦点、不发出任何背景音效。

> **纯 AI Agent 技能定位**：你只需将该技能安装到 AI Agent 中，通过 `/mc-mod-auto-updater` 或自然语言触发即可。`skills/mc-mod-auto-updater/scripts/` 下的 Python 脚本均由 AI 在后台自动调用，无需人工手动执行命令行。

---

## 核心特性

- **美西螈启动器（Axolotl Launcher）原生 MCP 优先 + 全启动器通用兜底**：自动识别 **Axolotl Launcher** 实例（`axolotl_config.json` / `.axolotl/`）。若检测到本机已配置配套的 [`axolotl` Skill 与 MCP](https://github.com/HadesScience/axolotl-launcher-skill) 且启动器在线，所有模组安装、更新、版本切换、禁用、移除与回滚均自动通过 Axolotl 原生 MCP 执行，确保启动器数据库与本地 `.old` 回滚备份 100% 同步（避免产生 `missing` 幽灵条目）；对于 Prism/MultiMC、Modrinth App、PCL2、标准 `.minecraft` 或未开启 MCP 的环境，则自动无缝回退为脱离启动器的纯磁盘模式。若检测到多个实例，AI 会先列出清单让你确认目标。
- **真正的 Windows 隐藏桌面启动测试（`CreateDesktopW`）**：通过 Win32 `CreateDesktopW` 创建独立不可见桌面（`STARTUPINFO.lpDesktop` + `SW_HIDE`）启动 Minecraft。与普通最小化（会导致 OpenGL 帧缓冲变为 `0x0`）不同，独立隐藏桌面保留完整的硬件 OpenGL/WGL 加速——**Sodium、Iris、Veil、Distant Horizons** 等渲染/光影模组均可正常初始化，同时完全不打扰你的前台工作。
- **全程静音验证（`ALSOFT_DRIVERS=null`）**：在不修改 `options.txt` 的前提下，将 OpenAL Soft 切换至 `No Output` 静音驱动。主菜单音乐与音效事件（`PlaySoundEvent`、`MusicManager`）仍会正常触发并暴露潜在崩溃，但扬声器全程无声。
- **三层更新扫描机制**：
  1. **Modrinth 批量 SHA-1 API**：零配置自动扫描。
  2. **CurseForge MurmurHash2 指纹批量 API**：检测到本地配置了 `CURSEFORGE_API_KEY` 时自动启用。
  3. **智能提示 + 联网搜索 / 内置浏览器兜底**：若未检测到 CurseForge Key 且存在非 Modrinth 模组，AI 会先向你提示，再按你的选择使用自定义环境变量名、配置 Key，或自动降级为联网搜索 / 内置浏览器检索。
- **静态依赖与 Jar-in-Jar 审计**：解析 `neoforge.mods.toml`、`mods.toml`、`fabric.mod.json` 以及嵌套的 `META-INF/jarjar/`，在启动前即可识别重复 Mod ID、反向依赖版本上限以及内嵌库冲突。
- **原子备份、崩溃解析与自动回滚**：替换任何 `.jar` 前先自动备份；分批测试时实时监控 `logs/latest.log` 与 `crash-reports/`；一旦出错自动定位根因（必要时二分排查），回滚不兼容模组，并在全部处理完成后执行一次最终洁净启动验证。
- **可选的临时新世界进图深度测试**：在 12 秒主菜单洁净测试通过后，AI 会询问你是否需要进一步执行**进世界深度验证**（通过 Minecraft 原生 `--quickPlaySingleplayer` 捕获区块/实体 Tick、服务端配置与进图渲染崩溃）。**绝不读取、列出或触碰任何现有存档**——脚本会在当前对话的临时目录中凭空生成一个轻量超平坦测试世界，测试期间通过临时 NTFS 目录联接挂载，并启用后台 Win32 `ClipCursor` 守护（退出时无条件调用 `ClipCursor(None)` 兜底释放）防止进图锁鼠标影响主桌面，测试结束后自动卸载联接并彻底删除临时世界。

---

## 工作流程

```mermaid
flowchart TD
    A["1. 发现实例与运行环境<br/>(mods、logs、版本 JSON、依赖库、Java)"] --> B["2. 三层扫描与静态依赖审计<br/>Modrinth SHA-1 + CurseForge / 浏览器兜底<br/>依赖上限与 Jar-in-Jar 冲突分析"]
    B --> C["3. 分批应用变更<br/>(检测到美西螈启动器时走原生 MCP 计划/执行<br/>否则走 SHA-1 校验 + 自动备份替换)"]
    C --> D["4. Windows 隐藏桌面静音启动<br/>(CreateDesktopW + ALSOFT_DRIVERS=null)"]
    D --> E{"成功到达主菜单<br/>并通过稳定期?"}
    E -- "崩溃 / 报错" --> F["自动解析崩溃日志与 latest.log<br/>补齐前置或二分隔离并回滚"]
    F --> D
    E -- "通过" --> G{"还有下一批?"}
    G -- "是" --> C
    G -- "否" --> H["5. 最终重复 Mod 检查<br/>与 12 秒主菜单洁净复测"]
    H --> I{"玩家选择执行<br/>临时新世界进图深度测试?"}
    I -- "是" --> J["在对话临时目录生成全新测试世界<br/>NTFS 联接 + --quickPlaySingleplayer<br/>测试后自动清理并输出报告"]
    I -- "否" --> K["输出最终验证报告"]
```

---

## 支持的加载器与目录结构

| 类别 | 支持范围 |
| :--- | :--- |
| **模组加载器** | NeoForge、Forge、Fabric |
| **实例目录格式** | Axolotl Launcher（检测到时优先走原生 MCP）、Prism Launcher / MultiMC、Modrinth App、PCL2、标准 `.minecraft` |
| **更新源** | Modrinth（API）、CurseForge（Core API / 联网搜索 / 内置浏览器）、GitHub Releases（兜底） |

---

## 安装方式

### 方式一：复制提示词让 AI Agent 自动安装（推荐，零命令行）

直接将下面这段提示词复制发送给你的 AI Agent（Antigravity、Claude Code、Cursor、OpenAI Codex、OpenCode 等）即可自动完成安装：

```text
请帮我从 https://github.com/HadesScience/mc-mod-auto-updater 安装「mc-mod-auto-updater」Agent Skill 到你对应的全局技能目录中：
1. 如果本机可用 `npx`，可以直接执行 `npx skills add HadesScience/mc-mod-auto-updater -g`；否则请将仓库克隆或下载到临时目录，把其中的 `skills/mc-mod-auto-updater/` 完整复制到你的全局技能目录（例如 `~/.gemini/config/skills/mc-mod-auto-updater/`、`~/.claude/skills/mc-mod-auto-updater/`、`~/.cursor/skills/mc-mod-auto-updater/`、`~/.codex/skills/mc-mod-auto-updater/` 或 `~/.config/opencode/skills/mc-mod-auto-updater/`）。
2. 安装完成后清理临时下载/克隆文件。
3. 校验 `SKILL.md`、`references/workflow-details.md` 以及 `scripts/` 下的 5 个 Python 脚本均已就位，并告诉我 `/mc-mod-auto-updater` 已可正常使用。
```

### 方式二：使用 `npx skills` 一键安装

```bash
npx skills add HadesScience/mc-mod-auto-updater -g
```

### 方式三：手动安装

将 `skills/mc-mod-auto-updater/` 目录复制到对应 AI Agent 的全局技能目录中：

| AI Agent | 全局技能目录 |
| :--- | :--- |
| **Antigravity** | `~/.gemini/config/skills/mc-mod-auto-updater/` |
| **Claude Code** | `~/.claude/skills/mc-mod-auto-updater/` |
| **Cursor** | `~/.cursor/skills/mc-mod-auto-updater/` |
| **OpenAI Codex** | `~/.codex/skills/mc-mod-auto-updater/` |
| **OpenCode** | `~/.config/opencode/skills/mc-mod-auto-updater/` |

---

## 使用方式

在你的 AI Agent 中打开 Minecraft 实例目录（或直接提供路径），输入斜杠命令即可启动：

```text
/mc-mod-auto-updater
```

*（OpenAI Codex 中请使用 `$mc-mod-auto-updater`。）*

也可以直接用自然语言描述需求，例如：

- *"帮我更新这个整合包的模组，静音隐藏桌面测试，直到所有兼容模组都更到最新。"*
- *"先只更新安全补丁版本，有风险的大版本更新列出来给我看。"*
- *"把 beta/alpha 版本也一起在后台测一遍，不兼容的自动回滚。"*

任务完成后，AI 会输出结构化报告，包含：
1. **已更新并通过验证的模组**（`旧版本 -> 新版本`，以及新补齐的前置模组）。
2. **已回滚或跳过的模组**，附带从 `logs/latest.log` / `crash-reports/` 提取的确切崩溃原因。
3. **备份目录路径**，方便你随时手动恢复任意旧版 `.jar`。

---

## 可选配置：CurseForge API Key

Modrinth 模组**零配置开箱即用**。如果你希望极速批量扫描 CurseForge 独占模组，可以申请免费的 **CurseForge Core API Key**：

1. 访问 [CurseForge Developer Console](https://console.curseforge.com/)，在左侧菜单进入 **API Keys**。
2. 复制你的 **Core API Key**（格式通常以 `$2a$10$...` 开头）。
   > **注意**：请勿使用 *设置 → 轮廓（Profile）* 中的个人访问令牌（`cfc_pat_...`）。批量指纹查询接口（`api.curseforge.com/v1/fingerprints/432`）需要的是 `x-api-key` Core API Key。
3. 在本地环境变量中将其保存为 `CURSEFORGE_API_KEY`：

```powershell
# Windows PowerShell —— 务必使用单引号 ('...')，防止 Key 中的 '$' 被当成变量解析
[Environment]::SetEnvironmentVariable('CURSEFORGE_API_KEY', '把你的Core_API_Key粘贴在这里', 'User')

# 在新终端中安全验证（不会打印密钥内容）
[bool][Environment]::GetEnvironmentVariable('CURSEFORGE_API_KEY', 'User')
```

- **隐私保护**：Key 仅保存在你的本机环境中，AI **绝不会打印、记录到日志或提交到仓库**。
- **如果你用了其他环境变量名或系统（Machine）变量？** 没关系。当 AI 未检测到 `CURSEFORGE_API_KEY` 且存在非 Modrinth 模组时会主动提示你——届时直接告诉 AI 你使用的变量名，或让它改用联网搜索 / 内置浏览器兜底即可。

---

## 仓库结构

```text
mc-mod-auto-updater/
├── README.md                                  # 英文文档
├── README.zh-CN.md                            # 简体中文文档
├── LICENSE                                    # MIT 开源协议
└── skills/
    └── mc-mod-auto-updater/
        ├── SKILL.md                           # Agent Skill 主指令与完整工作流
        ├── references/
        │   └── workflow-details.md            # 风险分级标准、分批二分策略与常见崩溃模式
        └── scripts/                           # 由 AI 自动调用的内部辅助脚本
            ├── discover_instances.py          # 脱离启动器的实例与 Java 自动发现
            ├── scan_updates.py                # Modrinth + CurseForge 双源扫描与静态依赖审计
            ├── swap_mods.py                   # SHA-1 下载校验、原子备份、替换与回滚
            ├── launch_hidden_test.py          # Win32 CreateDesktopW 隐藏桌面静音测试引擎
            └── parse_crash.py                 # 崩溃报告与 latest.log 根因提取器
```

---

## 运行要求与注意事项

- **AI Agent**：任意支持 Agent Skills 且具备本地终端执行能力的 AI Agent（无 Key 时若具备内置浏览器则可进一步兜底 CurseForge 页面）。
- **Python**：Python 3.10+（**仅依赖标准库**，无需 `pip install` 任何第三方包）。
- **操作系统**：Windows 10/11（用于 Win32 `CreateDesktopW` 独立隐藏桌面隔离）。
  - 若当前运行环境本身已处于受限沙箱桌面导致 `CreateDesktopW` 返回 `ERROR_ACCESS_DENIED`，`launch_hidden_test.py` 会自动回退为在当前隔离桌面直接启动。
- **自带更新器的模组**：部分模组（如 Distant Horizons）启动时可能自行下载新版 `.jar` 导致双份冲突，第 5 步会在最终验证前自动执行重复 Mod ID 检查。
- **人机验证 / CAPTCHA**：在无 Key 浏览器兜底模式下，若页面弹出人机验证，AI 会暂停并提示你手动完成（或切换为 `CURSEFORGE_API_KEY`），绝不绕过安全校验。

---

## 开源协议

[MIT](./LICENSE) © 2026 HadesScience
