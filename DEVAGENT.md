# DevAgent 项目约定

## 技术约定

- 使用 Python 3.11 及以上版本。
- 变量与函数采用 `snake_case`，类采用 `PascalCase`。
- 异步 I/O 优先使用 `async` / `await`，避免阻塞 Agent 事件循环。
- 新增工具必须声明输入模型、权限类别和清晰的错误返回。
- 涉及 Agent 状态、工具调用或权限策略的修改必须补充测试。

## 提交约定

- Commit message 使用英文。
- 每个提交聚焦一个可验证的变更。
- 提交前运行 `uv run pytest -q`。
