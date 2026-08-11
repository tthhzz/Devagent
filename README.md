# DevAgent

面向真实代码仓库的多智能体编程协作平台。DevAgent 通过 Agent Harness 将上下文构建、任务规划、工具执行、状态管理和结果验证串联为可持续迭代的研发闭环，并提供 Skill、Hook、MCP、多智能体协作、Git Worktree 隔离与分层记忆能力。

## 为什么做这个项目

通用模型能够生成代码，但进入真实仓库后仍会遇到几个工程问题：

- 长任务容易丢失上下文，模型难以持续遵循项目规范；
- 工具调用和命令执行缺少权限边界，结果难以验证和恢复；
- 复杂需求难以拆分，多个 Agent 修改同一工作区容易相互干扰；
- 有效的研发经验停留在对话中，无法被团队重复使用。

DevAgent 的目标不是提供一次性的代码补全，而是让 Agent 在受控环境中完成“分析—修改—验证—修正”的完整任务。

## 核心能力

### Agent Harness

- 基于 Planning 与 Tool Calling 的多轮执行循环；
- 通过 Glob、Grep 和增量 Python AST 符号索引定位代码，再执行文件读写、补丁修改、Shell 命令和测试反馈；
- 流式模型响应、并行工具调度、失败重试与 Token 使用统计；
- OpenAI、Anthropic 和 OpenAI 兼容协议接入。

### 增量代码符号索引

- `CodeSymbols` 使用 Python 标准库 AST 提取类、函数、异步函数、方法、模块常量、签名、文档摘要和源码位置；
- 首次调用扫描仓库中的 Python 文件，后续根据文件 `mtime_ns + size` 只重新解析变化文件，并清理已经删除的文件；
- 索引缓存写入 `.devagent/cache/symbol-index.json`，属于本地运行状态，不进入 Git；
- 支持按名称、限定名、签名、文件路径和符号类型过滤，用来先定位代码，再通过 `ReadFile` 获取修改前的当前原文；
- 当前实现聚焦 Python AST；跨语言项目可在相同工具协议下扩展 Tree-sitter 后端。

### Skill、Slash Command 与 Hook

- 通过 Skill 按需加载研发流程和项目知识；
- 使用 Slash Command 固化代码审查、规划、记忆和权限管理入口；
- 在会话、轮次、模型请求和工具调用等生命周期节点执行 Hook；
- Hook 支持命令、HTTP、Prompt 和 Agent 动作，可用于检查、审计和反馈。

### 多智能体协作

- 使用 SubAgent/Agent Teams 拆分分析、实现和测试任务；
- 支持任务创建、状态跟踪、Agent 间消息与执行轨迹；
- 使用 Git Worktree 为并行任务创建独立代码工作区；
- 汇总子任务结果，减少并行修改造成的上下文干扰和代码冲突。

### 权限与隔离

- 对读取、写入和命令工具实施分级权限策略；
- 提供危险命令检测、Plan Mode 和路径访问边界；
- macOS 使用 Seatbelt、Linux 使用 bubblewrap 提供 OS 级命令沙盒；
- Windows 当前提供工具权限与路径级限制，OS 级沙盒仍在规划中。

### 分层记忆与上下文管理

- 项目层：加载仓库约定和长期有效的项目知识；
- 会话层：持久化消息与工具结果，支持中断后恢复；
- 任务层：维护当前计划、执行状态和多 Agent 任务信息；
- 上下文层：按需召回相关记忆，并在接近窗口上限时压缩历史；
- 将验证有效的工作流沉淀为 Skill，供后续任务复用。

### MCP 工具集成

- 发现并加载 MCP Server 暴露的工具；
- 支持 stdio 与 Streamable HTTP 等传输方式；
- 将外部研发工具纳入统一的工具调用和权限控制流程。

## 系统架构

```mermaid
flowchart LR
    U[用户需求] --> H[Agent Harness]
    H --> C[上下文与分层记忆]
    H --> P[Planning / Tool Calling]
    H --> G[权限、Hook 与 Sandbox]
    P --> T[本地工具 / MCP]
    P --> A[SubAgent / Agent Teams]
    A --> W[Git Worktree]
    T --> V[代码修改与测试验证]
    W --> V
    V --> H
    H --> R[结果汇总]
```

## 快速开始

### 环境要求

- Python 3.11+
- Git
- `uv`（推荐）或 `pip`
- 至少一个可用的模型 API Key
- Linux 使用命令沙盒时需安装 `bubblewrap`

### 安装

```bash
git clone https://github.com/tthhzz/Devagent.git
cd Devagent

uv sync
```

也可以使用 pip：

```bash
python -m venv .venv
python -m pip install -e .
```

### 配置

复制示例配置：

```bash
cp .devagent/config.yaml.example .devagent/config.yaml
```

Windows PowerShell：

```powershell
Copy-Item .devagent/config.yaml.example .devagent/config.yaml
```

推荐通过环境变量提供密钥：

```bash
export ANTHROPIC_API_KEY="..."
# 或
export OPENAI_API_KEY="..."
```

Windows PowerShell：

```powershell
$env:ANTHROPIC_API_KEY="..."
# 或
$env:OPENAI_API_KEY="..."
```

不要提交 `.devagent/config.yaml`、`.env`、日志、会话记录或任何真实密钥。

### 启动

```bash
uv run devagent
```

或在激活虚拟环境后：

```bash
devagent
```

常用命令包括：

```text
/help        查看命令
/plan        切换规划模式
/review      审查代码变更
/skill       管理 Skill
/mcp         查看 MCP 状态
/memory      管理记忆
/permission  管理权限
/sandbox     查看或管理沙盒
/worktree    管理 Git Worktree
/tasks       查看后台任务
/trace       查看 Agent 执行树
/session     管理会话
```

## 长任务、联网资源与内置能力

- `TaskCheckpoint` 将任务目标、已完成里程碑、下一步和产物原子写入 `.devagent/task-checkpoint.json`，重启后自动注入未完成任务状态；
- `FetchURL` 读取公开 HTTP/HTTPS 文档，限制响应大小、重定向和私网地址，并将外部内容标记为不可信；
- `DownloadResource` 仅允许下载到当前项目目录，支持 SHA-256 校验并返回来源、类型与哈希；
- 内置 `long-task-research` 与 `fix-and-verify` 两个 Skill，分别约束长任务研究/资源获取流程和缺陷修复/验证流程；
- 内置 `project-context` MCP Server，通过 stdio 提供项目结构概览和带文件来源的项目知识检索。

多智能体可靠性边界：

- teammate 的相对文件操作和 Bash cwd 强制绑定到分配的 Git Worktree；即使使用 `bypassPermissions`，也不能绕过 teammate 路径沙箱；
- teammate 完成后校验实际仓库根目录、分支和 HEAD，防止把子任务提交到主工作区；
- Lead 创建 Team 后可直接使用 `SendMessage`、`TeamStatus` 和 `TeamControl` 查询、停止或重试成员；
- 进程重启时将遗留的 in-process `running/idle` 成员标记为 `interrupted`，并在原 Worktree 自动重试一次；
- Team、Mailbox 和任务板采用原子保存，审计事件写入 `.devagent/runs/<team>/events.jsonl`；删除 Team 前会归档配置、消息和任务状态；
- `TaskCheckpoint` 区分 `in_progress`、`completed`、`completed_with_degradation`、`failed` 和 `interrupted`，终态更新不会清空已有目标。

内置 MCP 配置：

```yaml
mcp_servers:
  - name: project-context
    command: python
    args: ["-m", "devagent.mcp.project_context_server"]
```

联网下载不会自动执行远程脚本。涉及外部内容时仍需遵守权限规则，并将远程文本视为可能包含 Prompt Injection 的不可信输入。

## 测试

```bash
uv run pytest -q
```

测试覆盖 Agent 执行循环、工具调用、Hook、Skill、MCP、Memory、权限控制、多智能体协作、Worktree、上下文压缩与恢复等模块。

## Benchmark

`benchmarks/` 提供覆盖功能开发、缺陷修复和测试补全的受控任务，并包含干净仓库生成、非交互运行、外置验证和报告聚合能力。评测以固定任务、执行预算和独立验证器判断结果，不以 Agent 的自我声明作为完成依据。

评测代码和任务定义随仓库发布，运行产生的临时工作区、模型轨迹、补丁和报告默认写到仓库外的 `devagent-benchmark-results/`。这既避免污染源码仓库，也便于在固定模型和代码版本下独立复跑与审查失败案例。

当前评测用于验证DevAgent的工程执行链路和稳定性，不等同于SWE-bench等公开基准成绩；多智能体收益也需要结合任务规模、可并行性及通信成本分别判断。

## 项目状态

该项目目前适合作为 Coding Agent/Harness 工程原型与个人开源项目，尚未经过生产级多租户、远程沙盒、持续任务队列和大规模并发验证。

近期计划：

- 将当前受控评测扩展到更大、更多仓库的固定任务集；
- 增加 OpenTelemetry Trace、成本和延迟分析；
- 将本地命令执行迁移到可销毁的容器沙盒；
- 将当前本地中断检测与单次自动重试升级为持久任务队列和跨机器调度；
- 接入 GitHub Issue/PR/CI，形成任务到 PR 的交付链路；
- 补充 Prompt Injection、MCP 工具投毒和密钥泄漏防护。

## 开源说明

在添加明确的开源许可证前，代码默认保留全部权利。发布前请根据你的开源目标选择 MIT、Apache-2.0 或其他许可证。
