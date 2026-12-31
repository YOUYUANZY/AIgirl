# 会话与聊天

[English](../docs/en/api/chat.md)

[HTTP 接口](接口文档.md) / [管理会话](#管理会话) · [同步发送](#同步发送) · [即时聊天](#即时聊天) · [读取消息](#读取消息) · [引用](#引用一条消息)

脚本只需一条完整回复时，可以用同步发送。聊天窗口需要中途补充、停止或逐条显示气泡时，先读[伴侣模型](models.md#伴侣的聊天模型)的 `current.interactive`。即时聊天要求模型支持工具。两种发送方式共用时间线。

## 管理会话

| 方法与路径 | 请求 | 成功响应 |
| --- | --- | --- |
| `GET /native/sessions` | 无 | 200，数组元素含 `id` 和 `name`。 |
| `POST /native/sessions` | `{"name":"小夏"}`，名称不能为空 | 201，含 `id`、`name`、`operation_id`。同一已完成操作可重取原结果。 |
| `PATCH /native/sessions/{session}` | `{"name":"夏夏"}` | 200，含 `id`、`name`、`operation_id`。 |
| `DELETE /native/sessions/{session}` | 无请求体 | 200，含 `session_id`、`operation_id`、`model_calls: 0`。可用原编号重取结果。 |

会话不存在时返回 404。

**永久删除**会一并移除该伴侣的头像、专属背景、整条时间线、宿主持有的历史媒体和回复关联。提交删除时，在途回复同时失去发布资格。全局背景、用户及其他伴侣的头像与背景、费用记录、诊断和插件私有数据保留。

## 发送字段

下列字段适用于同步发送、即时输入和[回合预览](turns.md#预览模型输入)。

| 字段 | 类型 | 说明 |
| --- | --- | --- |
| `text` | 字符串 | 无图时必须包含非空白正文。有图时可省略。 |
| `role` | 字符串 | 角色 ID。新回合默认 `native`，向活动回复补充输入时默认沿用当前角色。 |
| `reply_to_message_id` | UUID | 可选，指向一条[已发布消息](#引用一条消息)。 |
| `photo`、`image` | 字符串、对象 | 可任选其一，分别表示[原图或图库素材](media.md#发送图片)。 |

## 同步发送

**`POST /native/sessions/{session}/messages`**

提交 `{"text":"你好"}`，等待回合执行并提交。200 响应包含 `operation_id`、`user_id` 和 `assistant_id`。后两项都是消息 ID，可用来读取原文。每个模型步骤分别记账。请求示例见[第一次对话](接口文档.md#跑通第一次对话)。

客户端若只想使用基础文字模型，附加 `"expect_basic":true`。当生效模型已支持即时聊天时，宿主在执行前返回 409 `chat_delivery_changed`。若基础模型遇到要求工具发送的预设，返回 409 `reply_delivery_unavailable`。

同路径已完成的操作编号可重取原结果。找不到会话或角色返回 404。会话正忙返回 409 `session_busy`，配置缺失或操作冲突也返回 409。空回复返回 502，执行异常或步骤耗尽返回 500。

## 即时聊天

**`POST /native/sessions/{session}/inputs`**

每个请求提交一条输入。例如在等待回答时再补充一句。

```json
{"text":"对了，周六我只有下午有空。","expect_interactive":true}
```

**202 Accepted** 表示用户消息已保存。以下为一条接收回执示例。

```json
{
  "operation_id": "9c5b5005875644708dea0422ac5e291e",
  "message_id": "a9d08402eb5b442eafe2eb0f8840b85e",
  "reply_operation_id": "07183cdbfa8d474c81f0aa76b42f8ec3",
  "ordinal": 3
}
```

1. 用 `operation_id` 确认这次输入，用 `message_id` 和 `ordinal` 定位新消息。
2. 宿主会把新输入交给可接收的活动回复，或按当前选择启动后台回复。多次输入可能共用一个 `reply_operation_id`。用它[查进度、费用或请求停止](operations.md#查询与停止)。
3. 取 `messages?after=` 加上客户端已读的最后一条消息 ID，按顺序追加新气泡。同一次 `send_text(messages=[...])` 可以产生多条独立消息。补充输入和下一条气泡按数据库提交的先后顺序生效。

`expect_interactive` 默认 `false`。设为 `true` 时，若新回复已切换为基础文字模型，会在写入消息前返回 409 `chat_delivery_changed`。同步发送占用会话时返回 409 `session_busy`，活动回复角色不符为 409 `active_role_conflict`。会话或角色缺失为 404，参数错误为 422，模型不可用或缺少工具能力为 409。

**重试输入或恢复请求**时，保留操作编号、接口、会话与有效载荷。正文按完整原文比较。重放省略角色时沿用首次接受的角色。匹配时返回原接受回执，改变目标或内容返回 409 `operation_conflict`。

### 轮询与恢复

**`GET /native/sessions/{session}/reply-state`**

回复状态带有 `trigger: "event"` 时，`last_seen_input_id` 为 null。有效的新输入会终止该回合剩余动作并启动普通回复。已提交的助手消息保留，读取时标记 `event_turn: true`。主动回合失败或停止后回到 idle，不提供继续回复。详见[事件回合授权](plugins.md#事件回合授权)。

| `phase` | 客户端处理 |
| --- | --- |
| `idle` | 检查 `synchronous_operation_id` 判断有无同步占用，空闲时可降低刷新频率。 |
| `running` | `queued=true` 表示仍在排队。收到停止请求后，结算期间也会保持此状态。 |
| `needs_action` | 检查 `error_code`，显示已提交的消息，并提供继续回复入口。 |

`reply_operation_id` 和 `role_id` 标明当前回复与角色。`cancel_requested` 表示收到停止请求。`last_message_id` 是最新消息，`last_seen_input_id` 是即时主模型定稿时已包含的最后一条用户消息。`active_model` 保存本轮的 `operation_id`、`id`、`name`、`interactive` 和 `reasoning` 快照。尚无值的 ID、错误和快照为 `null`。会话缺失返回 404。

**`POST /native/sessions/{session}/reply-resumptions`**

```json
{"previous_reply_operation_id":"07183cdbfa8d474c81f0aa76b42f8ec3"}
```

从最近可恢复的终态和已提交的时间线重新开始。新执行采用当前选择，文字模型以无工具方式续答。202 响应给出新的 `operation_id` 和 `reply_operation_id`。会话缺失或回复不属于该会话为 404。已有执行、目标过时或无法恢复为 409 `reply_not_resumable`，所选模型或思考档位不可用也返回 409。

### 判断回复是否送达

[即时预览](turns.md#预览模型输入)的 `reply_delivery` 决定交付方式。`auto` 下，模型正常结束且仅返回普通正文时，宿主将整段非空白正文作为一条候选气泡。通过序号、停止和会话校验后，气泡与完成结果一起提交。

`tools` 要求通过工具发送。工具模型上若禁用了文字发送工具，预览和新输入返回 409 `reply_delivery_unavailable`。已启动的回复沿用原快照。步骤允许时，宿主可为当前输入纠正一次，前一步的续步原因为 `reply_delivery_correction`。纠正请求单独记账。

| `error_code` | 含义 |
| --- | --- |
| `reply_action_missing` | 最新输入仍无公开回应。 |
| `reply_output_limit` | 开启思考后达到输出上限，缺少正文。 |
| `reply_delivery_missing` | 已接收输入，未按要求通过工具发送。 |
| `model_service_unavailable` | 模型服务返回 HTTP 503。稍后可手动继续，或先切换可用模型。 |
| `model_rate_limit` | 模型服务返回 HTTP 429。检查请求频率、Token 用量和项目额度。 |
| `model_authentication` | 模型服务返回 HTTP 401 或 403。检查凭据与访问权限。 |
| `model_rejected` | 其他模型请求拒绝。旧记录可能缺少具体 HTTP 状态。 |

上述错误在同步聊天时返回 502 和对应的 `code`。附图请求沿用 `visual_provider_http_<状态码>`。模型服务暂不可用时宿主不会自动重试或切换模型。已保存的输入无需重新提交，确认继续会按当前选择发起新请求，可能消耗额度或产生费用。

回复[操作结果](operations.md#查询与停止)包含 `user_id`、`user_ids`、`assistant_id`、`assistant_ids` 和 `published_count`。失败时查看 `code`，步骤耗尽后若有 `successor_reply_operation_id`，可跟踪后续回复。工具记录中的 `sent`、`total` 和 `delivery_status` 分别说明已提交数、拟发数和终止原因。

## 读取消息

**`GET /native/sessions/{session}/messages`** 按发布时间返回数组。建议从 `?limit=20` 开始，避免一次取回全部历史。

| 查询参数 | 作用 |
| --- | --- |
| `limit` | 1–100。单独传入取最近一页。有游标时默认 20。全部省略时取完整历史。 |
| `before`、`after` | 二选一，分别取指定消息 UUID 之前、之后的消息。有续页时响应头 `X-Next-Cursor` 给出下一次同方向查询的游标。 |
| `view` | 默认 `stored` 返回发布部件。`display` 派生展示正文和 `needs_display_receipt`。 |

**`GET /native/sessions/{session}/messages/{message}`** 返回单条消息，另支持 `view=speech` 派生朗读正文。会话、消息缺失或游标不属于本会话时返回 404。

```json
{
  "ordinal": 2,
  "id": "09cba8322bc84d7eb7795effd55ecaf5",
  "session": "e91cd57a51974f0683232c9c4ef91e88",
  "operation": "6ae4af50870b418d938ec133f578df92",
  "role": "assistant",
  "original": "收到：你好",
  "parts": [{"kind":"text","content":"收到：你好"}],
  "created_at": "2026-12-19T09:55:38.569+00:00"
}
```

`created_at` 使用 UTC。用户消息取接收时间，助手消息取逐条发布时间，历史数据可能为空。媒体部件另带 `media_id`。仅未收到[显示回执](operations.md#桌面回执)的助手消息会返回 `needs_display_receipt: true`。普通用户照片可带[首次请求回执](media.md#确认照片是否随请求发出)。

桌面按相邻消息的本地 `created_at` 显示日期或时分。相邻助手消息只有在 `operation` 相同且非空时共用头像。主动联系、时间分隔和消息类型都不改变这一规则。用户的每次发送单独显示头像。翻页时按合并后的相邻消息重新判断。

## 引用一条消息

```json
{"text":"你说的是这天吗？","reply_to_message_id":"09cba8322bc84d7eb7795effd55ecaf5"}
```

目标须已在本会话发布。发送回执附实际目标 ID。未启用引用为 409 `quote_unavailable`，目标缺失或属于其他会话为 404 `quote_target_missing`，格式错误为 422。复用原操作编号更换目标为 409 `operation_conflict`。

列表和单条消息以 `reply_to` 返回一层目标，含 `id`、`role`、`parts`，部件含 `kind`、`content`。`display` 按目标自己的上下文转换文字。无引用时省略该字段。引用关系随会话保存和删除。

预览保留普通对话正文和一层引文。投影为系统消息或工具回放时，引文可单列为用户资料。Claude、Gemini 及思考未关闭的 DeepSeek、Kimi 在工具模式下按公开历史格式显示早先气泡。模型主动引用时，目标有歧义会得到工具回执，成功定位后才发布并保存关系。
