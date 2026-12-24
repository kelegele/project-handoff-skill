# project-handoff-skill

跨客户端（Codex / ZCode / Claude Code / QwenWork / Pi / Kimi / DSH）的项目交接 Skill：共享工件只依赖 AGENTS.md 约定，自动记录走各家钩子喂给共享 `agent_hook.py`。

## 多 Agent 交接

- 开始时读取 HANDOVER.md 与对应任务记录，沿用原任务编号，登记负责人、目标和状态。
- 有进展、阻塞或用户新决定时更新任务记录；结束前补齐产物、证据、未完成项和下一步，在 HANDOVER.md 同步摘要和入口。
- 自动记录只反映会话状态。Agent 核对并填写业务结果；最终回复附记录路径，无法写入时标记「待同步」。

## 协作流程

- 非平凡改动先展示完整方案（含代码）并经确认，再动手写文件或接线。

## Dev Environment Tips

- 本机安全钩子拦 Bash 直写 `agent_hook.py`、AGENTS.md、钩子配置：文件内容一律用 Write/Edit 工具落盘，Bash 只做读取、git、向 `~/agent-project-handoff/` 的 cp
- 测试脚本给 Windows Python 传路径先 `cygpath -m` 转换（Git Bash 的 `/tmp` 会被解析成 `C:\tmp`，静默得到错误结果）
- 改 `assets/` 后同步本机运行时安装：`cp -r project-handoff/assets/templates/. ~/agent-project-handoff/templates/ && cp project-handoff/assets/STARTUP.md ~/agent-project-handoff/`，再 `diff -rq` 校验

## Build & Test Commands

- 本机跑测试：`python -m venv .venv && .venv/Scripts/python -m pip install pytest && .venv/Scripts/python -m pytest tests/ -q`（系统 Python 受 PEP 668 管控，不能直接 pip）
- 非 Windows 本机：改 `agent_hook.py` 后必跑 `python3 -m pytest tests/ -q` 全量回归
- TS 扩展语法冒烟直接 `node --experimental-strip-types <file>.ts`，无需 tsc
- CI 为 macOS + Linux + Windows × Python 3.10/3.13；提交前三平台意识都要保持

## Code Style

- 平台模块不进顶层 import：`fcntl` 用 try/except 降级 `msvcrt`（顶层导入会让 Windows 连脚本都加载不了）
- 钩子失败永不阻断业务：journal 异常只打 stderr 并输出 `{}`，`__main__` 的兜底 except 是红线

## Testing Instructions

- 测试子进程一律 `sys.executable`，不硬编码 `python3`
- 沙箱 home 用 conftest `_sandbox_env`（Windows 须同时设 `HOME` 与 `USERPROFILE`，后者才是 expanduser 真读的）
- 断言写跨平台形式：配置内路径经 JSON 落盘，比对用 `json_escaped()`；`0o600` 权限位仅非 Windows 断言
- 验证钩子事件用 /tmp 沙箱目录（建 `.agent-handoff.json` 后 echo stdin 事件喂 `--agent <名>`），勿在本项目实跑污染 `docs/execution/` 运行记录

## Project-Specific Gotchas

- 中央副本契约：`agent_hook.py` 按事件 cwd 解析项目根、可放项目外运行，别假设必须有项目内 `scripts/` 副本
- 新增客户端清单：`--agent` choices → `HOOK_CONFIGS`（JSON 配置同时进 `JSON_HOOK_CONFIGS`）→ `templates/<dir>` 模板（`__COMMAND__` 占位）→ SKILL/STARTUP/双语 README/CHANGELOG → 回放测试；**先查该客户端真实钩子事件表**（Claude Code 无 Interrupt，靠心跳回收兜底）
- README 客户端矩阵的 ✅ 只在真实会话验证后标注，模板就绪写「验收中」，诚实标注是红线
- 钩子验收分两层：headless（`claude -p`，不弹审批）与交互式（首次可能弹钩子审批），结论分别记录
- pi 无 Claude 式 hooks.json，接线是项目级 TS 扩展；pi 事件映射与注入语义见 `.pi/extensions/project-handoff.ts` 头注释，改钩子协议时扩展与 `agent_hook.py` 须同步
- 模板与仓库根的 dogfood 接线副本（`scripts/`、`.pi/`、`.codex/`）改任一侧必须核对另一侧同步；2026-11-12 根 `scripts/agent_hook.py` 仍为旧版待同步
- `HANDOVER.md` 在 `.gitignore`，只存本地不入库，发布筛选产物时注意
- 本机私有文件走 gitignore（`HANDOVER.md`、`.agent-handoff.json`、`scripts/`、各客户端钩子配置）：拉取前对照 `git status --ignored` 与远端新增文件，同名本机文件会被快进静默覆盖（2026-12-23 本机 AGENTS.md 实例）
- 经 stdin FIFO 驱动长驻 CLI（如 SkillHub 发布会话）时，bash 工具中断 ≠ 命令未送达——写入可能已生效，断言状态前必须回读进程 out/err 核实

## Release Workflow

- 发版：CHANGELOG 的 Unreleased 定版 `vX.Y.Z - 日期` → `git commit -m "Release vX.Y.Z"` → push → `gh release create vX.Y.Z --target <完整40位SHA>`（短 SHA 报 422）；commit 与 tag 一起推
- 版本号：MINOR=新功能、PATCH=修订、MAJOR=架构级（CHANGELOG 头部有自述）
- `project-handoff.skill` 包不在 git 内，tag 不自动含新包；发 Release 需单独重打包上传
- SkillHub 发布：平台白名单拒 LICENSE/.ts/.toml，__pycache__/*.pyc 一并剔除；Skill ID project-handoff 已被占用，现用 project-handoff-skill
