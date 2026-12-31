# 聊天扩展与回合编排

[English](../../docs/en/sdk/chat.md)

[插件 API v2](../插件接口.md) / 聊天 · [Python 接口](python.md) · [页面消息](pages.md)

[工具示例](#创建一个聊天工具) · [工具选项](#工具的选择与构造) · [即时聊天](#即时聊天) · [引用](#消息引用) · [图片](#图片素材库) · [转写](#语音转写) · [材料](#材料提供方) · [编排](#回合编排) · [事实](#结构化回合事实) · [窗口](#上下文窗口)

## 创建一个聊天工具

[掷骰子按钮](../插件接口.md#给聊天窗口加一个掷骰子按钮)由用户点击触发。这里换成一个由模型调用的工具。它会在操作记录中写入 `greeted` 事件，把一句问候语交给模型。

在 `plugins/sample/` 新建 `plugin.json`。

```json
{
  "id": "sample",
  "title": "本地示例",
  "version": "1.0.0",
  "host_api": 2,
  "requires": ["tool", "event", "interactive_reply"],
  "backend": "plugin.py"
}
```

同一目录新建 `plugin.py`。工具说明在工厂和预览里共用。较长的角色指令或成组示例可以另存为 UTF-8 Markdown，和插件一起打包。

```python
from langchain_core.tools import tool


def activate(registry):
    description = "取一句问候语供本轮聊天使用。工具回执中的文字可用 send_text 发给对方。"

    def greeting(context):
        @tool(description=description)
        def greet() -> str:
            context.event("greeted", {})
            return "你好"
        return greet

    registry.tool("greet", greeting, description=description,
                  interactive=True, produces_media=False)
```

按[源码调试步骤](../插件接口.md#3-安装并试用)用 `--fake` 启动宿主，选择测试伴侣并发送下列消息。

```text
!tool sample__greet {}
```

本地假模型会指定调用一次 `sample__greet`。打开「操作记录」查看该次发送，能看到 `greeted` 事件和工具回执“你好”。聊天里显示的是假模型的回复“工具执行完成。”。实际聊天时，由模型选择是否调用工具以及怎样使用回执。`!tool` 只用于本地假模型测试。

## 工具的选择与构造

```text
registry.tool(name, factory, *, when=None, description=None, interactive=False,
              available=None, args_schema=None, title=None, definition_mode="factory",
              requires_tools=None, produces_media=None, event=False)
```

1. 宿主按启停状态、聊天模式、`when` 及工具依赖筛选。
2. 如有 `available`，宿主用只读上下文检查条件。工具管理、预览和正式选择都可能执行这一步。
3. 正式回复才会调用 `factory(ctx)` 构造 LangChain `BaseTool`。工厂只构造工具，需要模型和计费的操作放在工具函数里。
4. 模型使用 `插件ID__工具名` 调用工具。普通结果供模型阅读，媒体可以随工具结果一起交付。

| 参数 | 作用 |
| --- | --- |
| `when` | 可含 `session_ids`、`role_ids`、`modes` 数组。所有指定条件都要满足，空数组不匹配任何内容。 |
| `interactive` | 设为 `True` 才会进入即时聊天候选，需要声明 `interactive_reply`。 |
| `available(ctx)` | 返回布尔值，或 `{"code":"voice_missing","reason":"未给当前伴侣选择音色"}`。此时 `ctx.mode` 为 `tool_selection` 或 `interactive_tool_selection`，`ctx.turn` 为空。 |
| `description`、`args_schema` | 预览读取描述和参数模型，省略描述时为 `null`。默认 `factory` 模式下，正式描述由工厂提供，已保存的覆盖优先。 |
| `title`、`definition_mode` | 自定义标题或使用 `"declared"` 时声明 `tool_definitions`。声明式定义需要描述和 Pydantic v2 参数类型，宿主将全局与伴侣覆盖应用在本轮副本上，并保留参数验证。 |
| `requires_tools` | 需 `tool_definitions`。按 `interactive` 或 `synchronous` 声明工具依赖，例如 `{"interactive": ["send_media"]}`。 |
| `produces_media` | 能返回可发送媒体时填 `True`，纯文本工具填 `False`。省略按可能产生媒体处理。 |

即时聊天在选择后检查 `send_media` 是否有媒体来源，显式启用或存在依赖时保留发送入口。工厂构造的参数结构与登记不一致时，宿主记录 `tool_definition_mismatch`，本轮排除该工具及其依赖方。发送说明使用最终成功绑定的工具。

`ctx.list_tools()` 返回本轮有效工具与模型描述。`host.tools` v1 事实按项提供 `id`、`owner`、`name`。页面可用[工具配置消息](pages.md#工具和模型设置)预览或修改配置。

### 工具卡片和输入

- `registry.tool_view(tool_id, present_call, present_result)` 为本插件工具登记两种展示函数。各接收持久调用记录，返回可覆盖 `title, summary, fields` 的 JSON 对象。插件停用或回调失败时显示通用卡片。
- 声明 `dispatch_input` 后，即时聊天工具执行中可调用 `ctx.dispatch_input()`。能从本步实际输入核对最近用户发言时，返回 `message_id, ordinal, text, created_at, reply_to_message_id`，否则为 `None`。插话以本步可见消息为准。判断用户意图要核对原话，工具参数和引用都可能来自模型推断。

## 即时聊天

主回合使用宿主工具 `send_text` 和 `send_media`。每次发送独占一个模型步骤。两个工具的 `finish` 默认都是 `true`，表示发送成功后结束回复。要继续行动时显式传 `false`。早期版本已保存的省略值按当时的 `false` 回放。

| 调用 | 发布结果 |
| --- | --- |
| `send_text(text="晚安")` | 一条消息。即使界面按换行拆开显示，仍有同一份原文、一个 ID 和一个发布事件。 |
| `send_text(messages=["稍等", "找到了"])` | 按顺序独立转换和提交两条消息。`messages` 与 `text` 互斥，须为非空数组，每项是非空白字符串，条数不限。组级 `reply_to` 只作用于第一项。 |
| `send_media(ref="…")` | 使用该次回复中的临时媒体引用，提交后生成永久媒体 ID，并关联准备工具和发送调用。 |

一组文字的成功回执按送达顺序列出 `message_ids`。转换改变正文时，`changed` 按消息 ID 返回实际发布内容。没有改写时，回执只需给出消息标识。

用户连发或伴侣续发时，宿主根据实例设置等待，并在发送前再次检查插话。用户插话后，已派发的工具继续结算，尚未派发的旧请求收到 `input_advanced`。已提交的消息保留，后续请求只读取成功送达的部分。

即时输入使用接收操作 ID，助手气泡使用回复操作 ID。同步聊天的两条消息共享发送操作和回复 ID。需要在消息提交后更新索引时，使用[发布事件](python.md#事件订阅)。

### 事件回合

获准的会话任务可以提议一次没有新用户消息的即时聊天。其他插件参与这种聊天时，在清单中声明 `event_turn`，并按需为每个 `tool`、`context`、`fact`、`turn_policy` 或 `transform` 登记传入 `event=True`。默认值为 `False`。提供工具或材料本身不授予提议资格。任务接口见[后台任务](python.md#后台任务)。

- 在工具筛选和编排解析时就能读取 `ctx.trigger`。普通聊天为 `"normal"`，事件回合为 `"event"`。工具及正文转换还需支持即时聊天。宿主按声明、任务授权和当前配置筛选工具，再核对依赖。未授权 `send_media` 时，依赖它的准备工具不会进入 `ctx.list_tools()`。
- 需要外发的工具在 `available(ctx)` 中对每个实际目标调用 `ctx.declare_external(target)`。在事件回合准备发出请求时，用同一个目标和本次调用的唯一编号调用 `ctx.authorize_external(target, call_id)`。检查失败须停止外发。实际派发后用同一编号报告用量。用户更换服务时要重新核对当前选择和授权。
- 事件回合中 `ctx.turn.input`、`ctx.turn.input_created_at` 和 `ctx.dispatch_input()` 都为 `None`。历史以本轮受理时确认的末条为界。可引用可见历史，不能引用 `current`。有效新消息会开启普通用户回合，已发布的内容保留。
- 首条消息发布前，模型可用空参数单独调用宿主工具 `stay_silent` 结束本轮。即使预设要求工具发送也可选择安静。仅显式选择安静能以零气泡成功收尾。已派发的模型和外部服务请求仍按实际用量结算。

### 正文转换

`registry.transform(name, handler, *, stage="before_store", interactive=False, event=False)` 的回调 `handler(ctx, text)` 返回新字符串。

| 阶段 | 调用时机 |
| --- | --- |
| `before_store` | 同步聊天在执行结束后转换正文。即时聊天还需设置 `interactive=True` 并声明 `interactive_reply`。最终普通正文和 `send_text` 每条正文在提交前分别转换。 |
| `display` | 用只读上下文生成展示副本。 |
| `speech` | 用只读上下文生成朗读副本。 |

逐条转换使用独立上下文，可查看回合和记录诊断。抛错或返回空白时，该条消息发布失败，此前已提交的气泡不受影响。命令发布直接采用命令返回的内容。

## 消息引用

声明 `message_quote`，在 `activate` 中调用 `registry.message_quote("引用")`。多个插件同时登记时按插件 ID 排序取第一项，`GET /native/status` 的 `message_quote` 返回 `{owner, title}`。引用关系随消息保存，卸载后仍能查看。

手动引用在 HTTP 请求里传 `reply_to_message_id`。即时文字工具使用可选字符串 `reply_to`。

| 值 | 选择规则 |
| --- | --- |
| `current` | 本步最新的可辨识输入。 |
| `text:片段` | 非空、连续、逐字匹配可见原文。唯一命中才发送。 |
| `pick:组:序号` | 按同组候选快照的呈现顺序选择，序号从 1 开始。 |
| `id:消息ID` | 选择本轮发送回执中的 `message_id`。 |

多条匹配时工具返回 `quote_target_ambiguous` 和含 `count, first, last` 的 `choices`。目标移出可见窗口后原编号失效，返回 `quote_target_unavailable`。

## 图片素材库

普通聊天照片由宿主输入框接收。支持图片和工具的模型可用 `read_chat_image(media_id)` 查看当前会话已发布的图片。`media_id` 标识历史媒体，`ref` 只在本轮发送中有效。

提供图库时声明 `page`、`image_library`，配置前端入口并登记 `registry.image_library(resolve=..., describe=..., import_file=..., thumbnail=...)`。

| 回调 | 返回值 |
| --- | --- |
| `resolve(ctx, id, lore)` | 只读。返回带中性说明的图片 `PartDraft`。 |
| `describe(ctx, id, lore)` | 只读。按 `ctx.session_id` 返回当前可见的用法说明。 |
| `import_file(ctx, filename, data)` | 校验实际图片并返回 JSON。支持 PNG、JPEG、WebP 和 GIF。 |
| `thumbnail(ctx, id)` | 返回 `(bytes, mime)`。 |

素材缺失时抛出 `image_missing`。图片部件可在 `payload.image_ref` 标注本插件的 `{owner, id, lore?}`，供发布后动态解释。消息命令可用 `ctx.published_image(media_id)` 取得当前消息中已发布的图片。前端交互见[图片选择器](pages.md#图片选择器)。

### 候选图片

即时工具可用 LangChain 的 `content_and_artifact` 返回普通回执与若干 `PartDraft` 图片或音频。宿主交给模型的结果包含 `media: [{ref, kind, content}]`。普通部件只提供文字说明和引用。

需要模型选图时声明 `candidate_images`，先读取 `ctx.turn.vision` 的图片能力，未知为 `None`。在制品列表中返回 `ImageCandidate(asset_id, content, resolve, preview=None)`。

- `preview()` 只在准备模型请求时读取缩略图字节。支持 PNG、JPEG、WebP、GIF，最多 8 MiB，最长边 224 像素。宿主取第一帧并去除文件元数据。
- `resolve()` 只在真正选中发送时返回图片 `PartDraft`。两个回调都应在自己的读事务中复核当前会话的访问资格，失效时返回 `None`。
- 缩略图和用户图片共享本步的传输与预算。像素只附在第一次消费回执的请求上，插话会取消待附图片。宿主按权限和预算逐张判断，记录附图数量和跳过原因。页面预览、草稿和诊断只提供文字、标识和请求元数据。

## 语音转写

声明 `transcription`，通过 `registry.transcriber(name, title, handler)` 注册。用户提交录音时，宿主校验会话和格式，请求体上限为 8 MiB。`handler(ctx, audio: bytes, mime: str)` 接收 `transcription` 上下文，返回识别文字。处理期间可以检查停止信号、写事件并报告实际用量。

返回空白时操作以 `speech_not_recognized` 结束。成功时桌面把文字追加到开始录音时的草稿。录音字节仅供当次识别。

本机识别沿用三个参数。处理器要把录音交给外部服务时，注册时必须用仅限关键字的 `upload_target` 指明实际接收方。每个云端提供方应有独立 ID 和可辨认的名称。

```python
registry.transcriber("local", "本机转写", local_handler)
registry.transcriber("cloud", "云端转写（可能收费）", cloud_handler,
                     upload_target="speech.example.com/workspace-a")
```

接收标识使用公开主机名或服务标识，按需包含区域或工作空间，总长 1–255 个字符。可用 `/` 分段，每段以英文字母或数字开头，其余字符还可用 `.`、`_`、`-`。标识会显示在授权提示、设置和操作详情里，禁止包含密钥、完整 URL 或查询参数。处理器只能把本段录音送往登记目标，目标变化需重新登记。宿主对每段录音核对提供方、接收目标和[本次或长期授权](../../api/media.md#录音转写)，检查未通过时不会调用处理器。长期许可在同一实例跨伴侣有效，用户可改回每次询问。

## 回合快照

`ctx.turn` 是本次聊天或预览的只读快照。可读取 `operation_id, session_id, role_id, model_id, mode, trigger, input, tools, limits, now, input_created_at`。预览时操作 ID 为空。步骤信息包含 `max, used, reserved_for_main, source`。模型限制有对应的数据来源，未知值为 `None`。

首步材料中的 `history()`、`history(message_id)` 和 `history_page()` 都截止在起始输入之前。起始输入由编排单独放入，后续输入按提交顺序追加。

## 材料提供方

`registry.context(name, provider, *, when=None, source=None, event=False)` 为聊天提供文字。`provider(ctx)` 可返回字符串、`None`、材料对象或材料序列。普通材料对象提供 `text, position`，可附 `source_message_ids`。位置可选 `before_history` 和 `before_current_input`。基础编排在事件回合把后者放在系统事件之前。

下列代码在 `activate` 中登记一条公开材料，供编排插件按 ID 放到历史之前。

```python
from harness_host.sdk import MaterialSource


def activate(registry):
    def name(ctx):
        return f"当前伴侣的名字是{ctx.companion_name}。"

    registry.context("name", name, when={"preview": True},
                     source=MaterialSource("伴侣名称"))
```

- `when` 可用与工具相同的筛选条件。额外指定 `preview=True` 时，宿主可在只读预览中调用提供方。其他材料在预览中标为 `pending`。
- 通过 `source` 公开来源时声明 `material_sources`，用 `MaterialSource(title, position="before_history", readable=True, copyable=False)`。宿主分配 `插件ID.登记名`。公开材料用字符串或对象，显式位置应与声明一致，可提供稳定且唯一的 `item_id`。
- `readable=False` 时预览和编排看不到正文，宿主仍能按引用把材料交给模型。只有可读材料才能设 `copyable=True`。

在 [`plugin.json`](../插件接口.md#清单和入口约定) 的 `material_help` 中按登记短名补充说明。例如，上面的 `registry.context("name", …)` 对应以下清单片段。

```json
{
  "material_help": {
    "name": {
      "description": "告诉模型当前伴侣的名字。",
      "usage": "默认随前置材料放在历史之前，也可在预设中单独调整位置。",
      "example": "当前伴侣的名字是小夏。"
    }
  }
}
```

只有已公开且匹配当前条件的来源才会出现在[材料目录](../../api/turns.md#查询可用材料)中。说明随目录项的 `help` 返回，读取目录不会调用提供方。示例仅供展示。要看当前伴侣的实际内容，可用 `harness:turn-preview` 预览含该来源的临时编排，仍受 `preview` 和 `readable` 限制。

编排回调读取原文。宿主在编排完成后为角色、材料、策略返回的系统正文和标注添加[模型输入标签](../../api/turns.md#模型输入标签)，再计算上下文预算。插件直接提供正文和有意义的标题即可。预览界面复制材料时，读取可复制消息的 `copy_text`，避免把外层来源标签保存成预设内容。内容分区不改变权限。

### 随材料标注历史

声明 `context`、`material_sources`、`material_projection`，在 `registry.context(..., source=..., when={"preview": True}, history_projector=factory)` 登记可读来源。宿主选中该来源时，即使材料正文为空也会调用只读的 `factory(ctx)`。返回 `None` 可跳过本轮，否则返回纯函数 `project(step, placements)`。

- `placements` 只列出当前窗口中含历史消息的位置。每项含 `id`、`kind` 和仅含 `history:` 引用的 `source_refs`。工具调用与回执共用一个位置。当前输入、事件及本轮插话不提供单独位置。
- `step["sources"][ref]` 含 `role`、`created_at` 和上一条可见历史的 `previous_at`。首条的上一时刻为空。窗口缩小时会重算，此函数可能重复执行。
- 返回由 `{"target": place["id"], "side": "before", "text": "…"}` 组成的列表或元组。位置限本次传入的历史，可选 `before` 或 `after`。宿主以来源标题包装为系统标注，计入预算，预览保留来源 ID。无效结果返回 422 `turn_projection_invalid`。

`MaterialUse.history_projection` 默认 `None`，有 `TurnAssembly.project` 时优先由策略标注。`True` 允许插件和策略同时标注，`False` 关闭插件标注。材料正文仍按来源选择。示例见[现实时间](https://github.com/YOUYUANZY/AIgirl-plugins/blob/main/plugins/real_time/plugin.py)。

## 回合编排

声明 `turn_policy`，登记 `registry.turn_policy(name, resolve, assemble, *, event=False)`。两个回调都只读。`ctx.turn_policy_references(name, option=None)` 列出选择了本插件策略及指定选项的伴侣。

### 解析设置

`resolve(ctx, option, draft)` 返回 `TurnSettings`。`draft` 仅在临时预览时传入。`title` 是必填标题，`revision` 可记录修订，`data` 可在本次编排中传递策略数据。

| 选项 | 说明 |
| --- | --- |
| `material_use` | `MaterialUse(sources, positions, excluded_sources, history_projection=None)` 指定公开来源、通用位置和排除的来源。未选中的来源可跳过，通用位置为空时也跳过未公开材料。省略该选项则收集所有符合条件的材料。 |
| `facts` | 本轮依赖的[结构化事实](#结构化回合事实)。 |
| `generation`、`context_window_tokens` | 生成参数与窗口上限，见下文。 |
| `reply_delivery` | `"auto"` 允许直接发布正文。`"tools"` 要求即时聊天经发送工具发布，需要模型支持工具并启用 `send_text`。 |

在 `tools` 模式，宿主会在每步请求末尾附上发送说明。模型可以先读工具回执与图片。若正常结束却没有发送，宿主在剩余步骤允许时带上草稿再给一次纠正机会。判断是否送达应读取已发布消息和工具回执。

### 组装消息

`assemble(ctx, settings, inputs)` 收到一组 `TurnInput`。每项都有本轮 `ref`，类型 `kind` 可为 `role`、`material`、`history`、`input`、`event`。可读正文在 `text`，公开材料还可能带 `source, item_id, position, status, copyable`。

返回 `TurnAssembly(items, missing_sources=())`。`items` 按发送顺序放置引用字符串和策略自己的 `PromptMessage(role, text, title)`。普通回合必须恰好引用一次 `input`。事件回合没有 `input`，须直接放置一次 `"event"` 字符串，由宿主插入来源为 `host.trigger` 的系统消息。不能把它合并到 `PromptMessage`。缺失或重复会报 `turn_assembly_invalid`。所选策略未适配时返回 `event_policy_unsupported`，保留原选择。待执行材料在预览中占位，跳过模型消息转换。

`PromptMessage` 的 `source_refs` 标记合并正文所引用的历史和当前输入，`name` 可指定兼容 API 名称。`TurnAssembly.diagnostics` 给出预览诊断。同时声明 `turn_policy_state` 和 `plugin_storage` 后，可用 `state=PolicyState(key, expected, value)` 提交私有状态。宿主在首次请求模型前比较并写入，冲突时返回 `turn_state_conflict`，预览只读。

### 生成参数

`generation` 接受有限数值 `temperature`、`top_p`、`frequency_penalty`、`presence_penalty` 和正整数 `max_output_tokens`。宿主兼容适配器支持这五项，自定义模型按[登记的字段](python.md#提供自己的模型)接收。输出上限取策略与模型配置中的较小值。适配器收到的键是 `max_tokens`，其余字段沿用原名。主回合各步骤共享这些值。

### 结构化回合事实

提供方声明 `fact_source`，用 `registry.fact(key, version=1, title=..., schema=..., resolve=..., when=..., event=False)` 登记 `插件ID.key`。`when` 可按会话、角色、模式筛选。模式 `chat` 适用于全部聊天，也可分别指定 `synchronous` 和 `interactive`。

`schema` 是内联、有类型的 JSON Schema，支持可空字段、嵌套对象和数组。对象列出 `properties` 并设 `additionalProperties: false`。`resolve(ctx)` 在只读上下文中返回已有且可公开的 JSON。增加可选字段可以沿用版本，修改原字段的类型或语义时升级主版本。

读取方声明 `turn_facts`。`ctx.describe_facts()` 返回名称、主版本、所有者和 schema。原生来源包括 `host.now`、`host.trigger`、`host.current_input`、`host.history` 和 `host.tools`。

`host.trigger` v1 提供 `kind, local_now, timezone, last_user_at, last_message_at, since_last_user_seconds, since_last_message_seconds`。两项间隔按 UTC 计算，普通回合截至本轮输入，事件回合截至取时时刻。没有对应历史或时间回拨时，间隔为 `None`。裁剪不会改变这份快照。宿主只在渲染 `<event>` 时将时间统一转为本地时间。事件注明上次用户发言，若最后发言的是伴侣，另列其最后一条消息。两处间隔分别取自对应的秒差，未知时省略。事件回合读取 `host.current_input` 得到 `{"status":"unavailable","reason":"source"}`，将其设为必需依赖会报 `fact_dependency_unavailable`。

下面的查询读取最近三条历史的发布时间。

```python
times = ctx.read_facts({
    "id": "host.history",
    "version": 1,
    "slice": {"start": -3},
    "field": "created_at",
})
```

负下标从末尾计，切片左闭右开。`"at": -1` 取最后一项，空历史返回空值。历史按发布序号排列，本轮输入另列。缺失的时间保留空值，尚未发布的输入没有发布 ID 和序号。

编排策略在 `TurnSettings.facts` 中给出 `FactDependency` 元组。每项指定 `id, version, required`，可用 `declared_by` 标明使用条目。宿主在本轮为每个选中的来源解析一次。

| 状态 | 返回字段和处理 |
| --- | --- |
| `ready` | `value` 存放结果。 |
| `unavailable` | `reason` 为 `source` 或 `version`。 |
| `failed` | `code` 为 `fact_provider_failed`。 |

必需来源不可用或失败时，宿主在收集材料之前返回 409 `fact_dependency_unavailable`。可选来源由策略决定如何处理。读取未声明的外部来源返回 422 `fact_undeclared`。没有回合快照时返回 409 `fact_snapshot_missing`。

预览可对公开字段取样。策略自己的变量通过 `ctx.preview_binding` 接收只读取样请求，返回 `TurnAssembly.sample={"value": ...}`，宿主按预览设置截短。

### 上下文窗口

每次事件回合已发布的助手消息单独成组，同轮连发一起保留或移出。系统事件本身不存入历史。若有上一轮回复的 `<delivery_record>`，它出现在该轮首个保留片段前。随消息标注时，`event` 没有对应的 `step["sources"]` 消息记录。若裁剪后原生 Anthropic 或 Gemini 请求只剩系统说明，宿主返回 `event_history_required`，不会写入预设变量或派发主请求。

`TurnSettings.context_window_tokens` 可收窄窗口。宿主取它和模型窗口中最小的已知值，用随包的 `cl100k_base` 词表离线估算消息与工具开销，预留已知输出，按历史轮次移出较早消息。预览的 `context_budget` 给出估算。未声明 `args_schema` 的工具在预览中只估算名称与描述，正式请求使用实际工具定义。

声明 `window_projection` 后，可在 `TurnAssembly` 中给出 `project=callback`，为拟发送的历史插入时间等系统标注。

1. `callback(step, placements)` 收到有序位置。每项有字符串 `id`、`kind` 和有序的 `source_refs`。工具调用和回执组成一个 `tool_group`。
2. 在 `step["sources"][ref]` 读取 `role, created_at, previous_at`。后续步骤追加的输入使用 `live:<消息ID>`。
3. 返回有序的 `{target, side, text, entry_id}` 列表。`side` 取 `before` 或 `after`，标注计入输入预算。

宿主可能缩小候选窗口并多次调用该函数。只读本轮冻结的数据，避免在这里写文件、记数或请求模型。无效结果返回 422 `turn_projection_invalid`。
