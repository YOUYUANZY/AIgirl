# 操作、用量与诊断

[English](../docs/en/api/operations.md)

[HTTP 接口](接口文档.md) / [状态与停止](#查询与停止) · [操作详情](#操作列表与详情) · [逐次账本](#按调用统计用量) · [模型调用](#单次模型调用) · [工具](#工具执行) · [事件与日志](#事件与日志) · [桌面回执](#桌面回执)

一次聊天可能包含接收输入、调用模型、执行工具、发布多条消息和桌面显示。要查“模型有输出，为什么窗口里没看到”，先定位**回复操作**。

1. 同步发送用 `operation_id`，即时聊天用 `reply_operation_id`。
2. 读取 `GET /native/operations/{operation}?view=summary`。依次看 `model_returned`、`publication.committed` 和 `publication.rendered`。
3. 已提交时按 `publication.message_id` 读取最后一条仍可访问的助手消息。没有提交时，从 `calls` 取 `owner` 和 `call_id`，检查该步的结束原因、下一步决定及工具回执。

## 查询与停止

**`GET /native/operations/{operation}/state`** 适合轮询。200 响应包含以下字段。

| 字段 | 说明 |
| --- | --- |
| `operation_id`、`session_id` | 操作编号和关联的会话。 |
| `status` | `pending` 等待或执行中，`completed` 已完成，`failed` 失败，`cancelled` 已取消。 |
| `result` | 操作结果。发布提交后即可读取已提交的结果。 |
| `latest_ordinal` | 最近的事件序号。 |
| `can_cancel`、`cancel_requested` | 当前是否可停止、是否已收到停止请求。 |

**`POST /native/operations/{operation}/cancel`** 请求聊天、插件命令或后台任务协作停止。202 响应返回当前状态。继续查询直至终态。即时聊天须使用回复操作编号，停止提交后本轮不能再接收输入或发布新气泡，已提交的气泡和用量继续保留。

以上接口找不到操作时返回 404。已结束或无法停止时，取消请求返回 409 `operation_not_cancellable`。

## 操作列表与详情

**`GET /native/operations`** 按写入顺序从新到旧返回数组。查询示例沿用[第一次对话](接口文档.md#跑通第一次对话)中的变量。

```powershell
$op = "$base/native/operations/$($sent.operation_id)"
Invoke-RestMethod "$base/native/operations?session_id=$($session.id)&view=summary&limit=10"
Invoke-RestMethod "$op/state"
```

| 查询参数 | 规则 |
| --- | --- |
| `session_id`、`status` | 任选会话 UUID 或操作状态，也可同时指定。 |
| `started_from`、`started_to` | 按发起时间过滤，使用带时区的 ISO 8601，包含起点，不含终点。 |
| `view` | 默认 `full`，可选 `summary`。 |
| `limit`、`before` | 每页 1–100，默认 100。若响应头有 `X-Next-Cursor`，将它作为下次的 `before` 操作 UUID，保留其他筛选。无此操作返回 404。 |

**`GET /native/operations/{operation}`** 读取单条记录。默认返回完整事件、按调用编号关联的 `usage` 明细及合计。普通金额为微美元整数，未知为 `null`，精确的服务商总额用字符串表示。操作缺失返回 404。

新记录中，失败事件的 `details.causes` 如含模型客户端的 `APIStatusError` 或其子类，该项的 `provider_http_status` 为服务商返回的 HTTP 状态码，`code` 为 `null`。不复制第三方错误码或正文。宿主错误码仍从外层原因或操作结果读取，旧记录不回填。

`view=summary` 可减少返回内容。

| 位置 | 字段 |
| --- | --- |
| 列表与单条 | `id`、`source`、`path`、`session`、`session_name`、`started_at`、`status`、`duration_ms` 和 `cost`。 |
| `cost` | `call_count`、`known_cost_usd`、`unknown_cost_calls`、`has_estimates`。 |
| 单条详情 | 另含 `error_code`、`calls`、`tool_count`、`model_returned` 和 `publication`。每次调用列出归属、编号、用途、模型、Token、金额和来源。 |
| `publication` | `committed`、`message_id`、`rendered`、`response_recorded`，即时回复另有 `published_count`。 |

### 还原请求目标

原生模型的 `usage[].model_call` 记录 `model`、`base_url` 和 `requests`。每个已发起的 HTTP 请求含 `model` 与 `url`。地址保留协议、主机、端口和路径，移除凭据、查询字符串与片段。本地执行或尚未发起 HTTP 时，`requests` 为空。`usage[].limits` 是该次调用的步骤与模型限制快照。旧数据可缺少这两个对象。

对 OpenRouter 的显式工具限制见 `model_call.tool_choice`。`required` 表示必须选用一个工具，`send_text` 表示用已有草稿纠正发送。

## 按调用统计用量

**`GET /native/usage`** 按最新记录优先返回 `items`、`summary` 和 `next_cursor`。支持 `session_id`、`model`、`owner`、`started_from`、`started_to`。时间范围与操作列表相同。

- `limit` 为 1–100，默认 100。翻页时将上次的正整数 `next_cursor` 传给 `before`。
- `include_summary` 默认 `true`。`summary` 合计整个筛选范围，含 `call_count`、`known_cost_usd`、`unknown_cost_calls`。翻页时传 `false` 可跳过合计，此时 `summary` 为 `null`。
- 每项含 `operation_id`、`session_id`、`started_at`、`owner`、`call_id`、`model`、`kind`、`input_tokens`、`output_tokens`、`cost_usd`、`cost_source`、`reported`，以及已有的模型诊断和限制。

本接口的美元金额是十进制字符串。`"0"` 表示已知为零，`null` 表示费用未知。OpenRouter 聊天响应中有效的 `usage.cost` 以 `provider_reported` 入账。

Claude 输入包括普通输入、缓存创建和缓存读取。Gemini 原生输入含提示与工具提示，输出含可见候选与思考。思考用量是输出中的明细。未报告的用量保留为 `null`，截断和拒绝时仍结算已报告的用量。

## 单次模型调用

**`GET /native/operations/{operation}/call`** 必填查询参数 `owner` 和 `call_id`。两者来自同一条账本记录。找不到该次调用返回 404，未记录的单值字段为 `null`。

| 字段 | 说明 |
| --- | --- |
| `operation_id`、`owner`、`call_id`、`step` | 操作、归属、调用编号和步骤。 |
| `input`、`output` | 原生消息数组。可能含私人对话，分享诊断时留意正文。 |
| `history_ranges` | 输入中的连续历史区段。`start` 从 0 开始，`count` 为项数。空数组表示已知没有历史，缺省或 `null` 表示缺少来源记录。 |
| `model`、`base_url`、`requests`、`usage`、`limits` | 模型、连接、实际请求、用量和调用限制。 |
| `tools`、`tool_executions` | 本步可用的工具名和实际执行记录。 |
| `finish_reason`、`step_decision` | 模型结束原因与宿主的后续决定。后者含 `decision`（`continue`、`finish`、`stop`）和可空的 `reason`。尚未作出决定时为 `null`。 |
| `published_messages` | 本次宿主模型调用已发布的消息 ID，按发布顺序排列。 |

`tool_executions` 按请求登记顺序列出 `id`、`tool_call_id`、`tool`、`status`、`duration_ms`、`receipt_summary`、`error_code`。缺少耗时、回执或错误时对应值为 `null`，没有工具记录时返回空数组。整条详情使用同一数据库快照，刷新可查看执行进展。

### 思考内容

单次调用及完整的 `host.model.output` 事件可带 `reasoning`。`blocks` 按返回顺序列出 `kind`（`text` 或 `summary`）与 `text`。`encrypted` 标记服务商是否返回加密推理。无可读文本时 `blocks` 为空数组，旧调用或尚无输出时 `reasoning` 为 `null`。

思考 Token 取 `usage.model_call.reasoning_tokens`。操作摘要、事件列表和日志摘要省略思考原文。

## 工具执行

**`GET /native/tool-calls`** 至少提供 `operation_id` 或 `session_id` 之一，同时提供时取交集。`limit` 为 1–100，默认 100。用返回的 `next_cursor` 作为下一页的正整数 `before`。

`items` 包含宿主 ID、模型调用 ID、模型侧的工具请求 ID、归属、工具名、参数摘要、状态、耗时、结果或错误。默认 `view=display` 提供插件派生的 `call_view` 和 `view` 卡片。`view=stored` 读取持久化字段。

状态取 `requested`、`running`、`completed`、`failed`、`rejected`、`cancelled` 或 `unknown`。`unknown` 表示宿主退出前已派发工具，执行结果待查。工具输出的媒体引用在发布事务中填充。

## 事件与日志

以下两个列表均可按 `operation_id`、`session_id` 筛选。`after_ordinal` 从 0 开始，`limit` 为 1–100，默认 100。响应含 `items`、`next_ordinal`、`has_more`。沿用筛选条件，用 `next_ordinal` 作为下一次的 `after_ordinal`。无新事件时序号保持不变。

**`GET /native/events`** 返回 `ordinal`、`operation`、`session_id`、`owner`、`name`、`at`、`details`。模型事件保留调用 ID，可按调用查原文。

**`GET /native/logs`** 返回结构化摘要。每条含 `schema_version`、`ordinal`、`at`、`operation_id`、`session_id`、`owner`、`name`、`emitter`、`kind`、`type`、`level`、`refs`、`tags`、`details`。

| 附加筛选 | 规则 |
| --- | --- |
| `kind`、`type`、`emitter`、`owner` | 按分类、事件类型、发出者或归属过滤。 |
| `level`、`min_level` | 指定级别或最低级别。 |
| `tag` | 可重复传入，最多 16 个，须全部命中。 |
| `at_from`、`at_to` | 按事件发生时间过滤，带时区，包含起点、不含终点。 |

**`GET /native/logs/tags`** 返回按 ID 排序的已用标签，每项含 `id`、`label`、`description` 和 `owner`。

**`GET /native/logs/{ordinal}`** 以正整数序号读取完整 `details`。这两个接口均可附带 `operation_id`、`session_id`。记录不存在或超出给定范围返回 404 `log_missing`。

### 按时间还原回合

1. 准备阶段依次记录 `turn_input_accepted`、`turn_model_bound`、`turn_tools_resolved`、`turn_materials_collected` 和 `turn_messages_assembled`。
2. 用 `execution_id`、`call_id` 和 `step` 关联输入、输出与 `model_step_finished`。主回合与子回合各有执行编号，在同一操作内共享步骤序号。
3. `decision=continue` 时进入下一步。最后一步记录 `finish` 或 `stop` 及原因。`turn_execution_finished` 记录 `execution_id`、`status`、`reason`。发布和 HTTP 结果另由后续事件记录。历史事件可能缺少这些字段。

## 桌面回执

**`POST /native/operations/{operation}/desktop-events`** 把事件关联到已有操作，提交 `name` 和 `item`。成功为 204，无响应体。操作不存在时返回 404。

| `name` | `item` 与记录方式 |
| --- | --- |
| `history_rendered` | 消息 UUID。同一操作、同一消息只记首次显示，重复提交也返回 204。 |
| `playback_ended`、`playback_failed` | 媒体 UUID。播放事件按次记录。 |
| `session_removed` | 伴侣 UUID。 |
