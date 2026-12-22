# project-handoff-skill

跨客户端（Codex / ZCode / Claude Code / QwenWork / Pi / Kimi / DSH）的项目交接 Skill：共享工件只依赖 AGENTS.md 约定，自动记录走各家钩子喂给共享 `agent_hook.py`。

## Dev Environment Tips

- 本机安全钩子拦 Bash 直写 `agent_hook.py`、AGENTS.md、钩子配置：文件内容一律用 Write/Edit 工具落盘，Bash 只做读取、git、向 `~/agent-project-handoff/` 的 cp
- 测试脚本给 Windows Python 传路径先 `cygpath -m` 转换（Git Bash 的 `/tmp` 会被解析成 `C:\tmp`，静默得到错误结果）
- 改 `assets/` 后同步本机运行时安装：`cp -r project-handoff/assets/templates/. ~/agent-project-handoff/templates/ && cp project-handoff/assets/STARTUP.md ~/agent-project-handoff/`，再 `diff -rq` 校验

## Build & Test Commands

- 本机跑测试：`python -m venv .venv && .venv/Scripts/python -m pip install pytest && .venv/Scripts/python -m pytest tests/ -q`（系统 Python 受 PEP 668 管控，不能直接 pip）
- CI 为 macOS + Linux + Windows × Python 3.10/3.13；提交前三平台意识都要保持

## Code Style

- 平台模块不进顶层 import：`fcntl` 用 try/except 降级 `msvcrt`（顶层导入会让 Windows 连脚本都加载不了）
- 钩子失败永不阻断业务：journal 异常只打 stderr 并输出 `{}`，`__main__` 的兜底 except 是红线

## Testing Instructions

- 测试子进程一律 `sys.executable`，不硬编码 `python3`
- 沙箱 home 用 conftest `_sandbox_env`（Windows 须同时设 `HOME` 与 `USERPROFILE`，后者才是 expanduser 真读的）
- 断言写跨平台形式：配置内路径经 JSON 落盘，比对用 `json_escaped()`；`0o600` 权限位仅非 Windows 断言

## Project-Specific Gotchas

- 中央副本契约：`agent_hook.py` 按事件 cwd 解析项目根、可放项目外运行，别假设必须有项目内 `scripts/` 副本
- 新增客户端清单：`--agent` choices → `HOOK_CONFIGS`（JSON 配置同时进 `JSON_HOOK_CONFIGS`）→ `templates/<dir>` 模板（`__COMMAND__` 占位）→ SKILL/STARTUP/双语 README/CHANGELOG → 回放测试；**先查该客户端真实钩子事件表**（Claude Code 无 Interrupt，靠心跳回收兜底）
- README 客户端矩阵的 ✅ 只在真实会话验证后标注，模板就绪写「验收中」，诚实标注是红线
- 钩子验收分两层：headless（`claude -p`，不弹审批）与交互式（首次可能弹钩子审批），结论分别记录

## Release Workflow

- 发版：CHANGELOG 的 Unreleased 定版 `vX.Y.Z - 日期` → `git commit -m "Release vX.Y.Z"` → push → `gh release create vX.Y.Z --target <完整40位SHA>`（短 SHA 报 422）
- 版本号：MINOR=新功能、PATCH=修订、MAJOR=架构级（CHANGELOG 头部有自述）
