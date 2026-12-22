# 项目会话启动检查

模板位于本文件同目录的 `templates/`。每次新会话在执行项目任务之前做一次以下检查。使用会话所选项目的根目录，不把主目录、临时目录或项目子目录当作新项目。根目录无法确定时先核对工作区；无项目上下文时跳过。

1. 检查项目根目录的 `.agent-handoff.json`。合法格式为 `{"version":1|2,"enabled":true|false}`；v1 永远有效，v2 只是多了可选字段。
2. 文件存在且有效时，不再询问。关闭则直接进行原任务；开启则按项目的 AGENTS.md 和 HANDOVER.md 工作。配置损坏或启用后钩子缺失时报告具体问题，不把它当成首次询问，也不要擅自覆盖。
3. 文件不存在时，询问「是否为这个项目开启多 Agent 交接和自动运行记录？开启 / 关闭 / 稍后决定」。项目已有交接或钩子时仍询问，并说明检测到的内容。等用户作出选择后再改配置；稍后决定或未回答时不写文件。用户可继续原任务，下个新会话再检查。
4. 选择关闭时，将模板 `disabled.json` 复制为项目根目录的 `.agent-handoff.json`。关闭此模式不移除已有历史记录；若发现独立旧钩子仍在执行，说明并仅停用属于本模式的钩子。
5. 选择开启时，先检查已有配置，保留已有规则、交接记录及其他钩子。把脚本模板复制到项目的 `scripts/agent_hook.py`（遇同名不同内容先核对），将规则合并到 AGENTS.md，只在 HANDOVER.md 不存在时复制模板。钩子接线一律运行安装副本的 `--hooks enable`，不手抄模板：命令探测本机已安装客户端（家目录在位才生成），用运行时解释器与脚本绝对路径生成命令（Windows cmd 双引号 / POSIX shlex），幂等合并进各客户端项目配置——只增删指向 `agent_hook.py` 的条目，用户自有钩子与 permissions 等无关键一字不动，配置损坏即中止零写入。Claude Code 写 `.claude/settings.local.json` 本地层（无 Interrupt 事件，中断 run 由心跳超时回收），首次触发走各客户端自己的钩子信任确认；`.pi` 扩展由同一命令渲染。enable 同时把钩子配置路径并进项目 `.gitignore` 受管块：钩子配置是机器本地的，永不入库，换机器各自重新 enable；发现钩子配置已被 git 跟踪时输出 `git rm --cached` 提示，交由用户执行。完成文件准备后，将 `enabled.json` 复制为项目根目录的 `.agent-handoff.json`。Kimi Code CLI 的用户级 Hooks 不随项目开关自动修改；只有用户明确要求启用 Kimi 自动记录时，才运行安装副本的 `--kimi-hooks enable`。Kimi Work 尚未完成生命周期验证，不得假定它复用 CLI Hooks。DeepSeek Harness 的自动记录走用户级桥插件（official experimental 包 `@deepseek-ai/dsh-hooks-codex`，其 `configPath` 指向用户级 `dsh-hooks.json`，命令带 `--agent DSH`），同样不随项目开关自动修改；只有用户明确要求时才安装、接线或修改，改动只限该用户级配置与 profile patch 行。其他未验证客户端仍可启用文件交接，并说明自动记录尚未接入。
6. 报告启用状态和实际验证结果。通过新的真实会话检查 `docs/execution/agent-runs/`；已写入配置、已加载和已触发要分别报告。如果旧进程未加载，保存工作后再重新打开客户端。业务任务的完成情况由 Agent 核对和记录。
7. 后续用户可明确要求切换模式。重新读取项目配置，按上面的开启或关闭流程处理；只有用户明确要求时才改已有选择。

## 项目根解析契约

从会话当前目录逐级向上，每级先查 `.agent-handoff.json`（文件存在即命中）再查 `.git`（目录或文件均可）；先命中者即为项目根。用户主目录（`$HOME`）与文件系统根（`/`）本身永不检查、也不被当作项目；向上到边界仍未命中即无项目上下文，静默跳过且不询问。该规则与钩子脚本 `resolve_project_root` 的实现逐字一致。

## 服务手册（用户请求 → 命令 → 验证）

对交接系统本身的任何请求，一律走命令，不手抄、不手改模板：

| 用户请求 | 命令（脚本为安装副本的绝对路径） | 验证 |
| --- | --- | --- |
| 为本项目开启交接 | `<脚本> --enable` | `<脚本> --doctor` 无 FAIL |
| 关闭（保留全部记录） | `<脚本> --disable` | `<脚本> --status` 显示关闭 |
| 本机钩子接线（自动生成，不入库） | `<脚本> --hooks enable` | `<脚本> --hooks status` 显示已接线；新会话检查运行记录 |
| 看钩子接线与环境探测 | `<脚本> --hooks status` | 只读矩阵：客户端在位、接线状态、gitignore 受管块、存量警告 |
| 停用项目级钩子接线 | `<脚本> --hooks disable` | 仅移除本系统条目，用户自有钩子保留 |
| 启用 Kimi CLI 自动记录 | `<脚本> --kimi-hooks enable` | `<脚本> --kimi-hooks status` 显示已接线；新会话检查运行记录 |
| 查看 Kimi CLI 接线 | `<脚本> --kimi-hooks status` | 只读报告，不输出其他配置 |
| 停用 Kimi CLI 自动记录 | `<脚本> --kimi-hooks disable` | 受管块移除，其他 TOML 内容保留 |
| 体检（钩子/配置/权限） | `<脚本> --doctor` | 按 PASS/FAIL/WARN 逐条处理 |
| 运行记录与 HANDOVER 瘦身 | `<脚本> --gc` | 输出的前后占用对比 |
| 看状态/这是什么/怎么卸载 | `<脚本> --status` | 报告本身 |

命令幂等可重入；配置存在但无效时命令会点名问题并退出非零，不修改任何文件。Kimi Hooks 写入 `$KIMI_CODE_HOME/config.toml`（未设置时为 `~/.kimi-code/config.toml`），只增删 `project-handoff:kimi-hooks:v1` 受管块，不重写其他配置。
