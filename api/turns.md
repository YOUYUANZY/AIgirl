# 回合编排与工具

[English](../docs/en/api/turns.md)

[HTTP 接口](接口文档.md) / [预览](#预览模型输入) · [编排选择](#选择编排) · [工具配置](#工具配置) · [错误处理](#错误处理)

保存预设前，可以先预览一次请求，核对模型将收到的历史消息、指令和工具。

## 预览模型输入

**`POST /native/sessions/{session}/turn-preview`**

沿用[发送字段](chat.md#发送字段)。以下请求预览当前伴侣的即时聊天，不发布用户消息。

```json
{"text":"还记得上次我们约了几点吗？","delivery":"interactive"}
```

| 可选字段 | 取值 |
| --- | --- |
| `delivery` | 默认 `synchronous` 预览基础发送。`interactive` 校验工具能力，列出宿主指令、实际消息顺序与即时工具候选。 |
| `assembly` | 省略时使用已保存的选择。传 `{}` 临时改用基础编排。指定策略时提供 `policy`、`option`。 |
| `assembly.draft` | 给指定策略临时解析的草稿对象。只对这次预览有效。 |
| `assembly.inspect`、`assembly.inspect_binding` | 指定策略后可任选一种取样方式。 |

### 阅读 200 响应

| 字段 | 读法 |
| --- | --- |
| `history_ids`、`materials` | 哪些公开历史、材料进入了这一轮。 |
| `messages` | 按预算和时间分段后的消息顺序。每项可含 `ref`、`kind`、`role`、`text`、`title`、`source`、`item_id`、`position`、`status`、`copyable`。待执行或正文限读时 `text` 为空。 |
| `model`、`limits` | 生效模型与限制。策略提供的生成参数见 `limits.generation.values`，`sources` 标出 `policy` 或 `model`。 |
| `tools`、`tool_definitions`、`tool_config_revision` | 入选工具、实际定义、配置修订。 |
| `policy`、`missing_sources` | 使用策略时可见，便于核对策略和缺失来源。 |
| `reply_delivery` | 即时预览返回 `auto` 或 `tools`。严格工具发送时，末尾有 `ref=host:reply_delivery` 的系统说明，计入输入预算。 |

即时回放可能把助手调用和紧邻的工具回执（`kind: "tool_result"`、`role: "tool"`）列成多项，或返回带发送信息的公开历史引用。每组只占一个公开历史 ID。

### 模型输入标签

`messages[].text` 展示对应步骤发给模型的正文。宿主在预算计算前给系统消息添加成对标签。各段按原来的顺序发送，模型接口合并系统消息时也能看到边界。

| 标签 | 对应内容 |
| --- | --- |
| `<system_card>`、`<tools>`、`<delivery>` | 即时聊天系统卡、可用工具名、发送要求。没有工具时省略名称列表。工具定义和回执仍按原协议传递。 |
| `<role>` | 角色自带的指令，可能为空而不产生消息。 |
| `<material source="skills.guides" title="技能">` | 一条插件材料。公开来源用 `source` 区分，未公开的材料只标标题。 |
| `<preset title="聊天语气">`、`<annotation title="时间">` | 策略生成的系统正文及随消息添加的标注。 |
| `<event>`、`<delivery_record>` | 主动会话的宿主事件、已发布消息的发送记录或继续回复记录。 |

这些标签用于标明来源。属性值按 HTML 实体转义，分区内与宿主标签冲突的起始尖括号写作 `&lt;`。真实对话的用户和助手正文、原生工具参数及回执不套这些标签。工具名随本步能力变化，首步预览仍按当时可用的工具计算。

`materials[].text` 沿用材料原文。已就绪、可读且允许复制的材料会在 `messages[]` 中额外返回 `copy_text`，值为该条目的无标签原文，复制到编辑器时优先使用它。限读和待执行材料无此字段，其消息正文仍为 `null`。

### 检查上下文预算

`context_budget` 中的 `window_tokens` 是有效窗口，`reserved_output_tokens` 是已知输出预留。先看 `over_by`，正数表示超额，`null` 表示窗口未知。

- `estimated_input_tokens` 和 `estimated_tool_tokens` 分别给出输入和工具估算。总估算考虑完整工具数组和请求封装。
- `message_tokens_by_title` 按标题汇总保留下来的材料和历史。`tool_tokens_by_name` 列出每个工具的估算。
- `first_history_id`、`first_history_at` 可定位保留下来的最早一条历史。`unknown_tool_schemas` 列出无法估算的工具定义。

### 取样检查变量

`assembly.inspect` 接收 `id`、`version`，可选 `field`、`at` 和 `slice`。`field` 可以是一个字段名或逐级路径。按位置读取的 `at` 与截取范围的 `slice` 互斥。

`assembly.inspect_binding` 由所选策略解析。预设插件可以用 `scope` 和 `key` 读取局部或全局变量，用 `path` 读取绑定字段，或用 `macro`、`helper` 和登记的示例试算宏或函数。

成功时附加 `sample`。`status` 表示取样状态，其他可选字段为 `value`、`truncated`、`count`、`reason`、`code`。`count` 是源数组项数。样本上限取自 `fact_sample_items` 与 `fact_sample_chars`。读取未公开字段返回 422 `fact_field_invalid`，必需依赖缺失返回 409 `fact_dependency_unavailable`。

## 选择编排

**`GET /native/sessions/{session}/turn-policy`** 返回当前选择。使用基础编排时响应如下。

```json
{"policy":null,"option":null,"title":"基础编排","status":"base"}
```

`ready` 表示策略可用，已解析时附 `revision` 与 `draft`。`unavailable` 保留原选项并返回错误 `code`。

**`PUT /native/sessions/{session}/turn-policy`** 提交 `policy` 和 `option`。策略 ID 采用 `插件ID.策略ID`，选项由该策略解析。将两者同时设为 `null` 切回基础编排。成功返回 `operation_id`、`model_calls: 0`、`policy`、`option` 和 `title`。解析失败时保留原选择。

### 查询可用材料

| 接口 | 查询参数与结果 |
| --- | --- |
| `GET /native/turn-catalog` | 可传 `session`（伴侣 UUID）、`role`（默认 `native`）、`delivery`（默认 `synchronous`，可选 `interactive`）。返回 `facts`、`materials`、`generation`、`delivery`。每条事实描述含 `id`、`owner`、`version`、`title`、`schema`。 |
| `GET /native/sessions/{session}/material-sources` | 可传 `role`，默认 `native`。返回该伴侣可用的材料来源数组。 |

两个接口都只列出运行中且符合查询条件的公开来源。`turn-catalog` 的 `materials` 与 `material-sources` 的数组项都含 `id`、`title`、`position`、`preview`、`readable`、`copyable`。运行包提供来源说明时，另有 `help`，含 `description` 和可选的 `usage`、`example`，均为公开纯文本。未提供时省略 `help`。

支持历史标注的来源另有 `history_projection: true`。时间等标注随已选来源进入 `messages`，保留 `source`，不占用 `materials` 的正文条目。无效标注返回 422 `turn_projection_invalid`。

目录只读取描述，不执行材料回调。`turn-catalog` 省略伴侣时可查通用结构，模型参数未知时 `generation` 为 `null`。指定的会话不存在返回 404，UUID 格式错误返回 422。

### 单独预览一种材料

`help.example` 是静态示例。要查看当前伴侣的实际内容，在预设和现实时间插件运行时，向 [`POST /native/sessions/{session}/turn-preview`](#预览模型输入) 提交以下临时编排。它不会保存预设、改变当前选择、发消息或调用模型。

```json
{
  "text": "我回来了。",
  "assembly": {
    "policy": "presets.preset",
    "option": "draft",
    "draft": {
      "name": "单独预览现实时间",
      "blocks": [{"kind": "history"}, {"kind": "source", "source": "real_time.local_time"}, {"kind": "input"}]
    }
  }
}
```

在 200 响应的 `materials` 中按 `source` 筛选原文。`preview=false` 的来源标为 `pending`，`readable=false` 的来源不返回正文。首次聊天、跨日或相隔至少 10 分钟时，默认会看到当前时间。连续聊天时 `materials` 中可能没有该来源，历史标注仍在 `messages` 中。要核对最终位置和标签，请用完整草稿预览并查看 `messages`。

## 工具配置

### 1. 读取基线

**`GET /native/tool-catalog`** 可传 `session_id`、`role` 和 `delivery`。角色默认 `native`，交付方式默认 `interactive`，也可选 `synchronous`。编辑全局默认时可以省略伴侣。

| 返回字段 | 用途 |
| --- | --- |
| `base` | `global`、`session`、`catalog` 共同标识读取时的配置和目录。预览与保存时原样交回。 |
| `providers`、`tools`、`offered` | 提供方运行状态、工具详情和入选名称。 |
| `estimated_tool_tokens`、`estimated_tool_and_instruction_tokens` | 工具估算，以及工具加有效即时聊天指令的小计。 |
| `unconfirmed` | 待执行确认的项目。 |

查看 `tools` 时，可将默认声明 `default` 与实际发给模型的 `wire` 对照。`editable`、`sources`、`overrides` 和 `stale` 表示可编辑字段、来源、分层覆盖和过期待复核项。`requires`、`available`、`code`、`reason` 用来判断依赖与可用性。

### 2. 预览修改

**`POST /native/tool-config/preview`** 返回 `before`、`after` 与 `changed`。以下示例只预览全局的文字工具说明，沿用[第一次对话](接口文档.md#跑通第一次对话)中的 `$base` 和 `$json`。

```powershell
$catalog = Invoke-RestMethod "$base/native/tool-catalog"
$change = @{
    scope = 'global'
    base = $catalog.base
    changes = @(@{ tool = 'send_text'; set = @{ description = '发一条文字消息' } })
} | ConvertTo-Json -Depth 8
Invoke-RestMethod "$base/native/tool-config/preview" -Method Post -ContentType $json -Body $change
```

`scope` 为 `global` 或 `session`，后者须附 `session_id`。`role` 和 `delivery` 可选。`changes` 最多 128 项。每项指定 `tool`，用 `set` 覆盖可写字段（如 `enabled`、`description`、`param.text`），用 `clear` 列出要恢复继承的本层已有字段。两者各最多 128 个字段，每段说明 1–8000 字。

### 3. 提交并核对

**`POST /native/tool-config`** 使用同一请求体，在一个事务中保存一个范围的全部修改。返回 `operation_id`、`base`、`changed` 和 `model_calls: 0`。相同编号和请求可重取已提交的结果。提供方下线后仍可清理旧覆盖，当前工具能否执行取决于宿主运行的版本。

若基线过期或同一编号对应不同请求，返回 409。保留编辑内容，重新读取目录后再比对。未知设置、不可编辑字段或结构错误返回 422。回看已执行的聊天时，查[事件](operations.md#按时间还原回合) `turn_tools_resolved` 中的 `definitions` 和 `revision`。

## 错误处理

| 状态与错误码 | 处理 |
| --- | --- |
| 404、422 | 检查会话是否存在、参数格式和策略返回的业务错误码。 |
| 409 `turn_policy_unavailable` | 检查所选编排插件是否正在运行。 |
| 409 `turn_policy_invalid`、`turn_assembly_invalid` | 核对策略解析结果、材料或消息引用。 |
| 409 `generation_unsupported` | 去掉当前模型不支持的生成参数。 |
| 409 `tool_capability_required`、`reply_delivery_unavailable` | 检查模型工具能力和严格发送需要的文字工具。 |
| 422 `context_window_exceeded` | 固定输入加已知输出预留已超窗。预览显示超额值，同步发送返回此错误，即时聊天通过后台回复操作报告。本步不会调用模型。 |
