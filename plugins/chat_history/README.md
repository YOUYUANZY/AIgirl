# 查聊天记录

[English](../../docs/en/plugins/chat_history.md)

「工具管理」可为各伴侣单独停用查记录，或修改模型看到的工具与参数说明。

项目版在「插件」中启用，发行版安装 ZIP 后重开应用。支持工具的聊天模型会看到 `chat_history__search`。询问以前提过的细节时，模型可按关键词、本机日期范围或两者组合翻查本位伴侣的聊天原话。工具从本地 SQLite 读取，以最新命中优先，按时间顺序返回匹配及紧邻的一句上下文。工具结果带消息 ID、本地时间、角色和匹配标志。

`config.toml` 的 `max_matches` 默认为 3，`excerpt_chars` 默认为每条 240 字，过长时在命中词附近取节选并标出省略。关键词按字面片段匹配，SQLite 对 ASCII 大小写不敏感。没有可靠时间的旧消息可以通过关键词命中。空结果由模型据实处理。查询零模型调用，无私有存储；读回执后的下一次主模型调用按实际用量结算。在操作记录中可查看入参与回执，卸载插件从工具列表移除入口。

在插件目录打包。

```powershell
python -m zipfile -c ../../runtime/plugin-packages/chat_history-1.1.1.zip plugin.json plugin.py config.toml
```
