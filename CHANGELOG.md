# Changelog

版本号：vMAJOR.MINOR.PATCH。MINOR 功能新增、PATCH 修订、MAJOR 架构级变更。

## v0.6.0 - 2026-12-23

### Added

- 项目级钩子接线生成器：新增 `--hooks status|enable|disable`。enable 探测本机已安装客户端（家目录标记在位才生成），用运行时解释器与脚本绝对路径生成命令（Windows cmd 双引号 / POSIX shlex），幂等合并进各客户端项目配置：只更新指向本系统脚本的条目、补缺失事件，用户自有钩子与 permissions 等无关键一字不动，配置损坏即中止零写入；Claude Code 写本地层 `.claude/settings.local.json`（无 Interrupt，中断 run 心跳回收）；`.pi` 扩展自动渲染 `__HOOK_SCRIPT__`
- enable 同时合并 `.gitignore` 受管块（`project-handoff:hook-configs:v1`）：钩子配置是机器本地的、永不入库，换机器各自重新接线；发现配置已被 git 跟踪时输出 `git rm --cached` 提示，不代改 git 索引（回应 issue #1）
- `--status` / `--doctor` 入口链识别 `.claude/settings.local.json`；STARTUP 接线流程改为一律走 `--hooks enable`，不再手抄 `__COMMAND__`；新增 9 个接线测试（探测过滤、幂等、保留用户钩子、损坏中止、disable 清理、Pi 冲突中止、存量警告、gitignore 保护、状态矩阵），套件 109 用例

## v0.5.0 - 2026-12-22

### Added

- Claude Code 支持：新增项目级钩子模板 `.claude/settings.json`（SessionStart / UserPromptSubmit / Stop / SessionEnd 四事件、`__COMMAND__` 占位；Claude Code 无 Interrupt 事件，中断 run 由心跳超时回收）；`--agent` 新增 `ClaudeCode`，指令入口 `~/.claude/CLAUDE.md`，事件走 Claude 风格 `hookSpecificOutput` / `systemMessage` 协议；真实 `claude -p` 会话实证四事件全触发、会话正常关闭
- `--status` / `--doctor` 接线报告更诚实：`.claude/settings.json`、`.zcode/config.json`、`.codex/hooks.json` 已存在但属其他用途（如仅有 permissions）时报告「未接线（文件已有其他配置，未改动）」，不再误报「未指向本系统脚本」
- 测试矩阵新增 Claude Code 模板、事件契约、隐私与状态诚实性用例（100 个）；CI 新增 Windows

### Changed

- 锁兼容 Windows：`fcntl` 缺失时降级为 `msvcrt` 字节锁，钩子脚本可在 Windows（Python 3.9+）运行；测试基建改用 `sys.executable` 并在 Windows 同步沙箱 `USERPROFILE`

## v0.4.0 - 2026-12-15

### Added

- HANDOVER 瘦身启动提示：SessionStart / UserPromptSubmit 注入时若项目 HANDOVER.md 超过瘦身阈值（8KB/300 行），追加一句引导——征得用户同意后运行 `<脚本> --gc` 瘦身归档（旧项目无需事先知道 --gc 即可被引导）；阈值提升为共享常量，提示与 `--gc` 改一处同步，Kimi 纯文本注入自动覆盖

## v0.3.0 - 2026-11-22

### Added

- Kimi Code CLI：新增 `--agent Kimi` 五类生命周期事件记录，提示词事件使用纯文本注入交接路径；既有 Agent 输出协议不变
- 新增 `--kimi-hooks enable|status|disable`：独立管理 `$KIMI_CODE_HOME/config.toml` 中的五类 Hooks，只修改受管块，支持幂等、冲突零写入与回滚
- 新增 Kimi 事件、现有 Agent 回归和用户级配置测试；Kimi Work 生命周期支持仍待真实验证，不作兼容承诺
- DeepSeek Harness（DSH）：`--agent` 新增 `DSH`；新增官方实验性桥接线模板 `templates/dsh-hooks.json`（SessionStart / UserPromptSubmit / Stop 三事件、`__COMMAND__` 占位，经 `@deepseek-ai/dsh-hooks-codex` 桥喂给共享脚本）；DSH 指令入口为 `<agentsHome>/AGENTS.md`（默认 `~/.agents/AGENTS.md`）。桥暂不映射 Interrupt / SessionEnd（孤儿 run 由心跳超时回收），systemMessage 提醒暂不透出

## v0.2.0 - 2026-11-12

### Added

- pi 客户端支持：新增薄适配扩展模板 `.pi/extensions/project-handoff.ts`，把 pi 生命周期事件（session_start / before_agent_start / agent_settled / session_shutdown）转成 Claude 风格钩子协议喂给共享 `agent_hook.py`，记录逻辑零重写；additionalContext 仅在会话启动注入一次，systemMessage 走 UI 通知
- `--agent` 新增 `Pi`；`HOOK_CONFIGS` 新增 `.pi` 接线项，`--status` / `--doctor` 可报 pi 接线状态
- SKILL.md 客户端表新增 Pi（`~/.pi/AGENTS.md`）及扩展接线说明

## v0.1.0 - 2026-11-08

首个公开发布。

### Added

- 可安装 Skill：新会话启动检查（一次询问、沿用选择）、用户级安装流程、项目开关 `.agent-handoff.json`、HANDOVER.md 交接模板与 AGENTS.md 规则段
- 可选钩子模板：Codex / ZCode / Qwen Code 三客户端；Codex 钩子已在真实会话实证（SessionEnd 事件）
- cwd 根解析契约：向上查找 `.agent-handoff.json`（优先）与 `.git`，$HOME 与文件系统根永不算项目；monorepo 子目录正确归属
- 配置 schema v1/v2 宽容读写：v1 永远有效；损坏配置「不记录、不崩溃、doctor 点名」
- 心跳锁与孤儿回收：超时（>30 分钟）且未正常关闭的运行标记「已中断，待接手」并清锁
- 幂等命令：`--enable` / `--disable` / `--gc` / `--status` / `--doctor`——坏配置中止不碰文件，disable 零删除
- 运行记录轮转：每 agent 保留最近 20 个 run，更旧压入归档索引单行（含中断标记、git HEAD、一句话摘要）
- HANDOVER 瘦身：超 8KB / 300 行时只保留最近 3 个会话小节，其余移入归档并留指针；无小节结构的遗留内容一字不动
- STARTUP 服务手册：用户请求 → 命令 → 验证对照表，agent 变更一律走命令不手抄
- 隐私承诺：钩子白名单只记事件元数据，提示词正文不落盘（测试钉住）
- 回放测试矩阵 45 例 + GitHub Actions CI（macOS / Linux × Python 3.10 / 3.13）
