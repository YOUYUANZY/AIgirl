# Python 接口参考

[English](../../docs/en/sdk/python.md)

[插件 API v2](../插件接口.md) / Python · [聊天与模型](chat.md) · [页面消息](pages.md) · [工作进程](workers.md)

[注册与执行](#注册与执行) · [命令](#命令与按钮) · [存储](#插件数据) · [历史](#历史查询) · [事件](#事件订阅) · [后台任务](#后台任务) · [模型](#模型与用途) · [子回合](#工具子回合) · [操作](#操作与用量查询) · [日志](#结构化日志)

## 注册与执行

入口函数的参数是 [`Registrar`](../sdk.py)。在 `activate(registry)` 内注册回调，宿主在执行时将一份 `Context` 交给回调。下面用 `ctx` 表示该参数。不要跨操作保存它，下一次调用可能属于另一位伴侣。

命令、消息动作、转写和普通后台任务的正式执行各自绑定本次操作的模型和计量。回调返回或抛出异常后，旧上下文不能再通过 `run_model` 或 `report_usage` 追加调用或用量。需要以后接着做的工作请保存进度，在下一次回调中使用新的上下文。

聊天准备失败或执行结束也会收回这两项权限。耗时操作在可停止的位置调用 `ctx.check_cancelled()`，收到停止请求时抛出 409 `operation_cancelled`，可传入简短提示文字。没有操作编号时直接返回。如果需要自行决定如何收尾，可读取布尔值 `ctx.cancel_requested`。

具名扩展在本插件的同类登记中必须唯一，重名抛出 `ValueError`。注册方法返回可重复调用的撤销函数。`registry.python_worker(name)` 是查找已有组件的接口，返回[工作进程句柄](workers.md)。管理资源时可用 `registry.on_dispose(handler)`，宿主在释放时无参调用 `handler()`。

| 回调 | 允许的工作 |
| --- | --- |
| `activate`、工具工厂 | 登记扩展或构造工具。把需要模型和计费的工作放进实际处理函数。 |
| 页面数据、预览材料、可用性检查、编排、任务检查、展示和朗读转换 | 只读。写入私有数据或事件会被拒绝。 |
| 正式材料、已派发的工具、普通命令、消息动作、语音转写、普通后台任务 | 可在操作预算内运行模型、报告用量、写入数据。 |
| 存储前转换、发布与终态监听 | 可记录事件、维护本地状态。无法在这些回调里发起新的模型请求或结算用量。 |

`ctx.mode` 表示当前阶段。`ctx.operation_id`、`ctx.session_id`、`ctx.message_id` 只在相应目标存在时有值。`ctx.turn` 在聊天或预览时提供[只读回合快照](chat.md#回合快照)，其他操作可能为 `None`。耗时操作可检查 `ctx.cancel_requested`，在下一个安全位置停止。

## 命令与按钮

```text
registry.command(name, scope, handler, *, input_schema=None, control=False)
registry.placement(placement, name, label, command, *, arguments=None)
registry.action(name, title, invoke)
```

`handler(ctx, arguments)` 接收一个 JSON 对象。用 `input_schema` 提供 JSON Schema Draft 2020-12 时，参数验证在进入函数前完成。`placement` 的 `command` 是本插件命令短名，`arguments` 是按钮提交的固定对象，默认 `{}`。宿主激活时检查命令是否存在、范围是否匹配、按钮参数是否符合 schema。

| `scope` | HTTP 请求携带的目标 | 可放置按钮的位置 |
| --- | --- | --- |
| `global` | 省略会话和消息 ID | 以下所有位置以及 `settings.entries`（管理插件） |
| `session` | `session_id` | `composer.actions`（输入框更多工具）、`session.panel`（伴侣侧栏） |
| `message` | `session_id` 和 `message_id` | `message.actions`（消息更多操作） |

只想为消息上的一项操作取到目标 ID 时，可以用 `action`。宿主检查消息属于当前会话后调用 `invoke(ctx, message_id)`，回调返回 JSON 值。需要用户填写额外参数时，可从[独立页面](pages.md)提交命令。

### 返回值与发布

命令可返回任意 JSON 值。宿主用 `{"operation_id": "...", "result": ...}` 封装它。会话和消息命令可以在返回的字典中加 `publish`。以下代码可放入命令处理函数，返回的图片文件应在插件包内。

```python
def send_photo(ctx, arguments):
    photo = ctx.media("assets/lake.png", "image", "湖边日落", "image/png")
    return {"publish": {"parts": [photo]}}
```

宿主校验 `parts` 后将部件作为一条消息提交。响应里的 `result.publish` 变成 `{message_id, media_ids}`。发布采用命令给出的正文，跳过聊天转换。插件自行写入的数据和外部请求独立于这次消息提交，发布失败时要单独核对这些操作的结果。

| 部件 | 构造方式 |
| --- | --- |
| 正文 | `PartDraft("text", "正文")`，从 `harness_host.sdk` 导入 `PartDraft`。 |
| 包内媒体 | `ctx.media(filename, kind, content, mime)`。`filename` 是插件根目录内的相对路径。 |
| 生成的媒体 | `ctx.media_from_bytes(kind, content, mime, data)`。`data` 必须是非空 `bytes`。 |

媒体的 `content` 是非空白的可读说明。`image` 支持 `image/png`、`image/jpeg`、`image/webp`、`image/gif`，`audio` 支持 `audio/wav`、`audio/mpeg`、`audio/ogg`。发布后，宿主持有媒体和永久 ID。

### 命令错误

| HTTP | 错误码 | 检查项 |
| --- | --- | --- |
| 400 | `command_target_invalid` | 会话与消息 ID 是否符合命令范围 |
| 400 | `invalid_publication` | 是否有会话、非空部件和可读内容 |
| 404 | `command_missing` | 插件是否已激活，路径是否为 `插件ID.命令名` |
| 404 | `session_missing`、`message_missing` | 目标是否还存在，消息是否属于该会话 |
| 409 | `operation_cancelled` | 用户已请求停止，检查已执行的工作 |
| 422 | `command_arguments_invalid` | 参数对象是否符合已登记的 schema |

预计用户能处理的业务错误可用 `from harness_host.sdk import PluginError`，例如 `raise PluginError("entry_missing", "条目已删除，请刷新列表", 404)`。使用稳定的错误码和可以在界面展示的短消息。不要把服务商的原始异常、凭据或响应全文交给用户。

## 插件数据

在清单的 `requires` 里声明 `plugin_storage`，否则访问 `ctx.storage` 会得到 403 `capability_missing`。每个实例按插件 ID 分配一个目录。小型 JSON 在首次写入时创建的 `plugin_files/<ID>/settings.sqlite3` 中保存。把设置键写成非空字符串。需要按伴侣隔离时，在键中加上 `ctx.session_id`。[页面上下文](pages.md#页面数据)读取 `page:<session_id>`，未声明存储能力时返回空值。

| 方法 | 行为 |
| --- | --- |
| `ctx.storage.get(key)` | 取回值。键不存在时返回 `None`。 |
| `ctx.storage.get_many(keys)` | 传一组键，在同一数据库快照中读取并返回字典。缺失键对应 `None`，空字符串、零和 `False` 原样返回。 |
| `ctx.storage.set(key, value)` | 保存 JSON，覆盖旧值。 |
| `ctx.storage.compare_set(key, expected, value)` | 原子比较后写入，返回布尔值。首次创建时 `expected` 可为 `None`。 |
| `ctx.storage.readonly` | 当前上下文是否只读。只读时调用写方法会抛出 `PermissionError`。 |

例如两个窗口同时修改同一份笔记，可把打开时的旧值连同修订号一起带回命令处理器。

```python
from harness_host.sdk import PluginError


def save_note(ctx, arguments):
    key = f"note:{ctx.session_id}"
    original = arguments["original"]
    revision = original["revision"] if original else 0
    updated = {"revision": revision + 1, "text": arguments["text"]}
    if not ctx.storage.compare_set(key, original, updated):
        raise PluginError("note_conflict", "笔记已更新，请重新打开", 409)
    return updated
```

`ctx.storage.data_dir` 存放业务数据库、文稿和素材，`ctx.storage.cache_dir` 存放可重建缓存。可写上下文只创建本次访问的目录。只读回调取得的路径可能还不存在。插件自行维护业务格式、版本迁移和清理规则。

- 在同一个实例中，私有值和目录跟随插件 ID。插件更新可以替换整个安装目录，业务数据请放在上述位置。更换同 ID 的兼容代码无需改写数据，卸载后重装也可读回。更换 ID 会得到独立空间。
- 例如[技能](https://github.com/YOUYUANZY/AIgirl-plugins/tree/main/plugins/skills)和[预设](https://github.com/YOUYUANZY/AIgirl-plugins/tree/main/plugins/presets)可以各用一个 `library` 键。需要多个记录一致更新时，可把小记录放在同一个值里做条件写，或由插件在自己的数据库里开事务。`compare_set` 只覆盖一个键，不能同时提交文件、私有库和聊天消息。
- 页面查询和预览中不创建或迁移私有库。宿主会拒绝只读上下文的键值写入，文件由受信任的插件自行按只读方式打开。路径分配不提供操作系统级隔离。

## 历史查询

下列接口以当前伴侣为范围。回合中的读取还受本轮可见历史上界限制。

| 接口 | 返回值 |
| --- | --- |
| `ctx.companion_name` | 当前伴侣名称，无会话时为 `None`。 |
| `ctx.history(message_id=None)` | 消息列表，含消息 ID、原文、已发布部件和可空的 UTC 时间 `created_at`。指定 ID 时仍返回列表。 |
| `ctx.history_page(*, before=None, after=None, limit=20)` | 正序 `{items, next_cursor}`。游标为消息 UUID，前后游标二选一，省略取最近一页。 |
| `ctx.search_history(*, keyword=None, start=None, end=None, limit=3)` | 声明 `history_search`。按时间线正序返回 `{more, items}`，包含命中和相邻上下文。每项有 `id, role, created_at, content, match`。 |

检索至少提供一个 1 至 200 字符的非空关键词或带时区的时间边界。`start` 包含在范围内，`end` 排除在外。`limit` 限制命中数，可取 1 到 10。要区分命中和附带的相邻消息，检查每项的 `match`。

## 事件订阅

`registry.on(event_name, listener)` 的回调签名为 `listener(ctx, event)`。每个事件包含 `operation_id` 和 `session_id`。监听器失败会被单独记录，已经提交的消息仍然有效。

| 事件 | 时机和额外字段 |
| --- | --- |
| `message_published` | 每条消息提交后。包含 `reply_operation_id, message_id, role, ordinal`。命令单独发布的消息没有回复操作 ID。 |
| `reply_published` | 正常结束且已发出消息的聊天回复只通知一次。`user_id` 为起始输入，`assistant_id` 为最后一条回复，`user_ids` 和 `assistant_ids` 按时间线排列。 |
| `operation_finished` | 操作进入终态。检查 `status` 和 `duration_ms`。 |
| `session_deleted` | 伴侣已经删除。使用 `session_id` 查找插件自己维护的关联数据。 |

`registry.on_published(name, listener)` 兼容只需要 `user_id` 和 `assistant_id` 的回调，事件对象仅含这两个字段。即时回复可能在中途被打断。若要逐条建立索引，订阅 `message_published`，按消息 ID 去重，必要时在重启后从历史补读。

## 后台任务

声明 `session_job` 后，在 `activate` 中调用 `registry.session_job("maintain", next_due, run)`。任务随宿主运行，关闭应用后停止。没有任何注册任务时，宿主不会启动调度线程。

1. 宿主为每位伴侣调用 `next_due(ctx, now)`。`ctx.mode` 为只读的 `job_check`，`now` 是有时区的 UTC 时间。返回带时区的下次执行时刻，或返回 `None` 暂停。
2. 到期时，`run(ctx)` 获得独立的 `session_job` 操作、模型快照、用量记录和停止信号。每次处理一项工作，返回简短 JSON，不能返回 `publish`。
3. 工作完成、消息发布、操作结束、删除伴侣或任务到期时，宿主重新检查时间。结束前要保存进度和下次时间。若一直返回过去的时间，任务会反复执行。

进度、授权和重试间隔由插件维护。前台聊天优先，已发出的后台请求可以返回，后续模型步骤等前台空闲。退出应用或删除伴侣时会请求停止相关任务。写入前检查 `ctx.cancel_requested` 和数据版本。已发请求的费用以实际用量为准。

同时声明 `cancellation` 时，会话命令可用 `ctx.cancel_job("maintain", operation_id)` 请求停止本插件、本伴侣正在执行的任务。目标不符或已结束返回 409 `job_inactive`。以目标操作的终态为准。

### 提议事件回合

同时声明 `session_job` 和 `event_turn`。插件在自己的库中管理计划。宿主只接受到期回调返回的 `TurnRequest` 对象。下例中 `due` 和 `run` 为插件提供的函数。

```python
from harness_host.sdk import TurnOffer, TurnRequest

registry.session_job("remind", due, run, turn=TurnOffer("一次约定", "user_action"))

# run(ctx) 已读取私有计划并保存本次 ctx.operation_id、请求编号和参数。
return TurnRequest(request_id, valid_from, valid_until, expected_last_message_id,
                   ctx.turn_grants()["remind"]["revision"], basis_id=basis_id)
```

- 持续许可用 `standing`，不传依据。每次需用户依据用 `user_action`。任务名、运行来源、伴侣和角色共同限定授权。检查阶段仍为只读 `job_check`。正式 `turn_job` 可读写本插件数据、检查停止和查询回执，也可只返回普通 JSON。没有模型、计量、直接发布权限。普通任务返回同形 JSON 不会启动聊天。
- 开始与截止均传带时区的 datetime，含开始、不含截止。请求和消息编号用 UUID.hex。末条为 None 要求空历史。相同插件、任务、伴侣和请求号只认领一次。同参取原回执，异参报 `request_conflict`。换号前先查清旧请求结果。
- `ctx.turn_grants()` 按本插件任务短名给出已授权项的 enabled、paused、reason、grant_id、revision、role、limits、tools。未授权项缺省。暂停或恢复时 revision 改变。关闭、停用、换来源或重新授权使旧许可失效。工具筛选和预览时 `ctx.turn_jobs` 为本插件候选任务元组，其他插件为空。正式回合的发起方可读 `ctx.turn_request` 的 job 和 request_id。
- `registry.command(..., "session", handler, control=True)` 使用 `control` 上下文，绕开模型执行位，允许私有写入和撤销，不能调用模型、报告用量或发布。用私有条件写处理并发。已获宿主确认的控制命令或能通过 `dispatch_input()` 核对本步真实输入的工具可用 `ctx.issue_basis(job, intent_id, valid_until)`。工具还须声明 `dispatch_input`。同一意图编号、来源及时限重复取回原编号，依据只能受理一次。拒绝或忙碌不会消费依据。改约签发新依据。
- 正式提议、控制命令或本插件工具可用 `ctx.revoke_turn(job, request_id=None, basis_id=None)` 指定至少一项。先撤销后到期也能拦住。提议操作的 result 给出 decision 和 reply_operation_id。请用 `ctx.operation` 分别读取[任务和回复回执](../../api/plugins.md#事件回合授权)，按消息顺序结算。普通发布订阅仍可用，事件回合不触发需要 user_id 的 `reply_published`。
- 工具、材料、事实、编排及入库转换按登记逐项设置 `event=True`。外发工具在只读可用性回调中调用 `ctx.declare_external(target)`，在实际外发前调用 `ctx.authorize_external(target, call_id)`。宿主检查具体工具、接收方、调用编号和当前资格。真实用量仍按原接口上报。事件的模型子调用限于同一授权模型。

## 模型与用途

模型用途让用户为整理笔记、生成摘要等工作单独选模型。声明 `model_use`，在 `activate` 中登记 `registry.model_use("summary", "摘要模型")`。命令处理器可调用 `ctx.run_model(messages, use="summary")`。该调用可能产生费用。

| 接口 | 行为 |
| --- | --- |
| `registry.model_use(name, title, *, capabilities=())` | 宿主生成 `插件ID.用途名`，按所需能力筛选模型。停用或卸载后保留绑定。 |
| `registry.role(name, Role(title, model=None, system="", model_use=None))` | 角色可以指定本插件登记的直接模型或用途。省略两者使用默认聊天绑定 `configured`。 |
| `ctx.list_models()` | 列出宿主配置模型及本插件模型的标识、可用状态。 |
| `ctx.model_use_status(use)` | 另需 `model_use_status`。只查本插件已登记用途，返回 `use_id, model_id, status, max_steps, step_source, model_name, limits`。不创建客户端。 |
| `ctx.estimate_tokens(text)` | 用宿主离线词表估算 Token，实际用量以账本为准。 |
| `ctx.run_model(messages, *, model_id=None, use=None, tools=None, max_steps=None)` | 接收 LangChain 消息并返回新增消息。`model_id` 可选 `configured` 或本插件模型。`use` 取本插件用途短名。两者互斥，均省略时使用本轮选定的模型。 |

操作开始时宿主固定模型选择。不存在的用途返回 `model_use_missing`，未配置的用途需要先完成绑定。`limits.sources` 给出限制来源，未知值为 `None`。账本的 `limits.model` 记录实际 `model_id` 和适用的 `use_id`。

### 提供自己的模型

```text
registry.model(name, factory, *, available=True, limits=None, capabilities=None,
               shared=False, title=None, generation=())
```

无参 `factory()` 返回 LangChain 聊天模型。`shared=True` 时用户可在用途绑定目录里选择该模型，`title` 是显示名。`limits` 可包含 `input_token_budget`、`max_output_tokens` 和 `context_window_tokens`，取正整数或 `None`。`generation` 列出适配器实际支持的[生成参数](chat.md#生成参数)。

即时聊天要求 `capabilities` 包含 `tools`。显式空数组代表不支持工具。省略时同步聊天保留旧版插件的工具行为。自定义适配器可在真正发送时调用 SDK 的 `record_model_request(model, request_url=...)` 记录模型和地址，进程内模型只填模型名即可。宿主自带的模型适配器都会记录实际请求。

### 工具子回合

声明 `tool_subturn` 后，命令、后台任务或正在派发的本插件聊天工具可以运行专用工具。先登记一个需要 `tools` 能力的用途。下面的 `read` 和 `edit` 是名称互不重复的 LangChain 工具实例。

```python
result = ctx.run_model(messages, use="organize", tools=[read, edit], max_steps=4)
```

`use` 和正整数 `max_steps` 必填，不能传 `model_id`。该调用有独立的上下文窗口，工具只对本次调用可见，工具内部不得再次调用模型。实际步骤受本操作剩余额度、主回复预留量和传入上限共同约束。最后一步已有工具回执时直接返回回执。判断文件是否写成应检查实际保存结果。

不允许的调用位置返回 `subturn_unavailable`，工具名冲突返回 `invalid_subturn_tools`。

## 操作与用量查询

| 接口 | 范围和结果 |
| --- | --- |
| `ctx.operation(operation_id)` | 当前会话的操作事件、用量与合计，缺失返回 `None`。 |
| `ctx.read_call(operation_id, *, owner, call_id)` | 单次调用的载荷、模型和费用。默认限当前会话，缺失或越界返回 `None`。 |
| `ctx.list_tool_calls(*, operation_id=None, session_id=None, before=None, limit=None)` | 分页读取工具调用与卡片，默认当前会话。 |
| `ctx.read_operation(operation_id)` | 需 `operation_read`。可查任意操作，缺失返回 `None`。`usage[].call_id` 对应模型输入输出事件，连接信息在 `usage[].model_call`。 |
| `ctx.list_operations(**filters)` | 需 `operation_read`。按 `session_id, status, started_from, started_to, before, limit` 过滤，返回 `{items, next_cursor}`。游标不存在抛出 `LookupError`。 |
| `ctx.list_usage(**filters)` | 需 `operation_read`。按 `session_id, model, owner, started_from, started_to, before, limit` 查询逐次调用与全部命中的汇总。 |

跨会话读取调用和工具记录也需要 `operation_read`。通过宿主执行的模型调用已由宿主计量。插件直接使用外部服务时，在有执行权限的上下文中调用下列接口。

```text
ctx.report_usage(call_id, *, kind, cost_usd=None, reported=False,
                 input_tokens=None, output_tokens=None)
```

`kind` 可取 `chat`、`embedding` 或 `external`。已知的美元费用用十进制字符串，未知保留 `None`。同一操作、插件和 `call_id` 只保留第一次结算。重复上报返回原记录。

## 结构化日志

普通事件可用 `ctx.event(name, details)`。需要按等级、标签和摘要字段检索时，在清单声明 `structured_logs` 与 `event`，在 `activate` 里登记标签与事件类型。

```python
registry.log_tag("index", label="索引", description="查询本地索引的维护进度")
registry.log_event(
    "rebuilt",
    level="INFO",
    details_schema={
        "type": "object",
        "properties": {"count": {"type": "integer", "minimum": 0}},
        "required": ["count"],
        "additionalProperties": False,
    },
    tags=["index"],
    summary_fields=["count"],
)
```

在正式操作中执行 `ctx.log("rebuilt", {"count": 12}, tags=["index"])`。日志类型的完整名称为 `plugin.<插件ID>.rebuilt`，标签为 `plugin.<插件ID>.index`。

- `level` 取 `DEBUG`、`INFO`、`WARN` 或 `ERROR`。`details_schema` 必须描述对象。`summary_fields` 最多列出 16 个已在 `properties` 声明的字段，作为标量摘要。
- 写入时的标签必须属于该类型的已登记标签。记录业务状态和数量即可，避免写入认证信息、原始音频或第三方异常全文。
- 检查写入回执中的 `recorded`。成功时有 `ordinal`，失败时有错误 `code`，例如 `log_invalid`。日志写入结果与业务操作的提交结果分别判断。

查询使用 `ctx.list_logs(**filters)`、`ctx.read_log(ordinal, **scope)` 和 `ctx.list_log_tags(**scope)`。默认只读当前会话，声明 `operation_read` 可跨会话。缺失或超出范围的详情返回 `None`。过滤字段见 [HTTP 接口](../../api/接口文档.md)，前端调用见[操作记录与日志](pages.md#操作记录与日志)。
