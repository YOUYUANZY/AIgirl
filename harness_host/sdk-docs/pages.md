# 插件页面开发指南

[English](../../docs/en/sdk/pages.md)

内置市场使用专用 iframe。宿主只接受该窗口提交的目录选择，确认、下载和登记均由宿主执行。普通插件继续使用下文的页面接口，不能通过市场消息指定下载地址或替换本体。

[插件 API v2](../插件接口.md) / 页面 · [Python 接口](python.md) · [聊天与模型](chat.md) · [HTTP 接口](../../api/接口文档.md)

[页面示例](#显示当前伴侣) · [消息协议](#消息协议) · [页面数据](#页面数据) · [命令与草稿](#命令与草稿) · [图片](#图片选择器) · [工具和模型](#工具和模型设置) · [操作与日志](#操作记录与日志) · [导出](#导出-json) · [主题](#主题和长文本编辑)

## 显示当前伴侣

只做展示时，一个 HTML 页面就可以工作。在 `plugins/companion_info/` 下新建 `plugin.json` 和 `ui/index.html`。将 CSS、普通脚本和图片放在 HTML 所在目录或其子目录中，使用相对路径引用。

**`plugin.json`**

```json
{
  "id": "companion_info",
  "title": "当前伴侣",
  "version": "1.0.0",
  "host_api": 2,
  "requires": ["page"],
  "frontend": "ui/index.html"
}
```

**`ui/index.html`**

```html
<!doctype html>
<html lang="zh-CN">
<head>
  <meta charset="utf-8">
  <title>当前伴侣</title>
  <link rel="stylesheet" href="/native/ui/theme.css">
  <script src="/native/ui/theme.js"></script>
  <style>
    body { margin: 2rem; color: var(--ui-text); }
    main { padding: 1rem; background: var(--ui-surface); }
  </style>
</head>
<body>
  <main>
    <h1>当前伴侣</h1>
    <p id="name">正在读取…</p>
  </main>
  <script>
    window.addEventListener("message", (event) => {
      if (event.source !== parent || event.data?.type !== "harness:context") return;
      document.getElementById("name").textContent =
        event.data.session_name ?? "请选择伴侣";
    });
    parent.postMessage({ type: "harness:ready" }, "*");
  </script>
</body>
</html>
```

[启动测试宿主](../插件接口.md#3-安装并试用)，选择一位测试伴侣，再打开「插件 → 插件页面 → 当前伴侣」。页面应显示这位伴侣的名字。没有选中伴侣时显示“请选择伴侣”。用户可以把页面固定在侧栏，固定与否只影响打开方式。

## 消息协议

宿主在沙箱 iframe 中打开插件，页面无法直接用 `fetch` 访问宿主或提交表单。先安装 `message` 监听器，再向父窗口发送 `harness:ready`。宿主只接受当前页面窗口的请求。3 秒内未报告就绪的页面会留下诊断，用户仍能使用聊天。

宿主收到就绪通知后发送 `harness:context`，切换会话、角色或选中消息时也会更新。页面应检查 `event.source === parent`。异步读取结束时再核对会话，防止旧结果盖住新内容。

| 上下文字段 | 含义 |
| --- | --- |
| `session_id`、`session_name` | 当前伴侣 ID 和名称，未选择时为空。 |
| `role_id`、`message_id` | 角色和目标消息。登记消息命令的页面也可从消息「更多操作」进入。 |
| `requires` | 此页面所属插件在清单中声明的能力。 |
| `data` | 本插件在当前会话的私有 JSON。 |
| `theme`、`appearance` | 明暗模式及外观，见[主题](#主题和长文本编辑)。 |
| `operation_id` | 提供操作记录页面时的定位目标。 |
| `image_mode`、`image_part`、`draft_image` | 当前图片操作及草稿中的图片引用。 |

### 请求与回执

除了 `harness:ready` 和 `harness:locate` 两种通知，以下请求都要有不重复的字符串 `request_id`。宿主回传同一编号，成功时有 `data`，失败时有 `error`，还可能附上 `code` 和 `operation_id`。通常响应类型在请求名后加 `-result`。`harness:operations` 和 `harness:operation` 都使用 `harness:operation-result`。

可以直接使用 `parent.postMessage`。也可以在页面脚本前加载 `<script src="/native/ui/page-client.js"></script>`，由 `HarnessPage.request(type, payload, options)` 分配编号，核对父窗口、响应类型和编号。以[掷骰子插件](../插件接口.md#给聊天窗口加一个掷骰子按钮)为例，给它加上 `page` 能力和前端入口后，按钮点击处理函数可以这样写。

```javascript
async function roll(sessionId) {
  const { result } = await HarnessPage.request("harness:command", {
    command: "roll",
    arguments: {},
    session_id: sessionId
  });
  return result.value;
}
```

`options.response` 指定特殊响应类型。`options.timeout` 默认 10000 毫秒。提供 `onWaiting` 时，超时会通知页面并继续等同一请求。省略该回调时，超时以 `page_request_timeout` 拒绝 Promise。关闭页面会结束等待。超时后先查操作结果，避免重复发布或重复收费。

## 页面数据

| 适用场景 | 写入 | 读取 |
| --- | --- | --- |
| 每位伴侣的持久设置 | 声明 `plugin_storage`，后端调用 `ctx.storage.set(f"page:{ctx.session_id}", value)` | `harness:context.data` |
| 只在当前窗口保留未保存内容 | `harness:page-state`，`action: "set"` 并传 `state` | 同类型，`action: "get"` |
| 打开某项内容时再读取 | 后端维护数据 | `harness:page-data`，可传 `resource` |

`page_state` 按插件 ID 隔离，每个窗口每个插件一份。切走页面后保留，刷新或关窗后清空。`set` 整体替换并返回 `null`，传 `state: null` 清除。`get` 在没有值时返回 `null`。保存时带上编辑对象和原修订号，恢复时核对会话。只传 `postMessage` 可复制的内容，避免传递凭据和整库。临时状态不会写入数据库或改变聊天草稿。

`page_data` 需要前端和 Python 后端。用 `registry.page_data(reader, resource=None)` 登记。普通请求调用 `reader(ctx)`，指定 `resource` 时调用 `resource(ctx, key)`。两者都是只读回调，收到宿主核验过的可选 `ctx.session_id`，返回插件定义的 JSON 值。业务错误可以抛出 `PluginError`。

## 命令与草稿

| 请求 | 能力 | 载荷和行为 |
| --- | --- | --- |
| `harness:command` | `command` | `command` 填本插件命令短名，`arguments` 填参数对象。按登记范围提供 `session_id` 和 `message_id`。宿主确定插件身份，校验会话与目标。 |
| `harness:draft-insert` | `draft_insert` | 仅当前聊天的[图片选择器](#图片选择器)可在光标处插入文字。 |
| `harness:draft` | `draft` | 传当前 `session_id`。`action: "get"` 读取草稿，`action: "set"` 配合 `text` 填入正文。 |
| `harness:turn-preview` | `turn_preview` | 传 `session_id, text`，可附 `reply_to_message_id, role_id, delivery`。默认使用当前角色和发送方式。 |
| `harness:turn-policy` | 按操作声明 | 传 `session_id, action`。下表列出可用操作。 |
| `harness:locate` | 跨伴侣需 `operation_read` | 通知宿主定位 `message_id`，可附 `session_id`。宿主核验归属后切回聊天，定位失败时提示用户。 |

兼具 `draft` 和 `turn_preview` 的页面可以在预览请求中省略 `text`，读取当前草稿及其引用目标，此时也应省略 `reply_to_message_id`。显式传入正文而省略引用目标会预览一条普通消息。

声明 `turn_policy` 的插件可在预览中附 `assembly: {policy, option, draft?}` 试算自己的草稿。再声明 `turn_facts` 可附 `inspect` 或策略自己的 `inspect_binding`。详见[回合编排](chat.md#回合编排)。

| `harness:turn-policy` 的 `action` | 所需能力 | 请求内容 |
| --- | --- | --- |
| `get`、`set` | `turn_policy` | 读写当前伴侣的选择，写入时带本插件策略短名 `policy` 和 `option`。 |
| `sources` | `material_sources` | 查询当前伴侣的材料来源。 |
| `catalog` | `turn_facts` | 未选择伴侣也可请求通用结构，当前已选中时需同时提供匹配的 `session_id`。材料目录需另声明 `material_sources`。 |

## 图片选择器

图片提供方应先在后端[登记图片素材库](chat.md#图片素材库)。页面从 `harness:context` 读取 `image_mode`。普通管理为 `manage`，聊天选择器为 `picker`，图片气泡「更多操作 → 收藏与用法」为 `message`。后者还提供 `image_part` 和 `message_id`。

| 请求 | 载荷和结果 |
| --- | --- |
| `harness:draft-insert` | 传 `request_id`、当前 `session_id` 和非空字符串 `text`。成功回执的 `data` 只有 `{inserted: true}`。 |
| `harness:image-import` | 传当前 `session_id`、`filename` 和 `file`（`File` 或 `Blob`）。返回导入结果。 |
| `harness:image-choose` | 在聊天选择器中传 `session_id, id, name` 和可选的 `lore`。`id` 和 `lore` 只能含 1 至 80 个 ASCII 字母、数字、下划线或连字符。宿主填入 `owner`，返回图片引用并回到聊天。 |

声明 `draft_insert` 的选择器在输入框上方展开。只在当前会话的 `picker` 打开且输入框可编辑时接受插入，其他页面、会话不符或文本无效时返回 `error`。选中文字时替换选区，光标移到新文字之后，保留图片和引用。面板保持打开，消息由用户发送。此能力不提供草稿正文或选区信息。未声明该能力的图库沿用模态窗口。

用 `/native/plugins/{owner}/images/{id}/thumbnail` 读取缩略图。`draft_image` 只包含属于本提供方的草稿图片引用。

## 工具和模型设置

### harness:tool-config

声明 `tool_catalog`，提交 `action, scope, session_id`，可选 `delivery`。`scope` 取 `global` 或 `session`。即使编辑全局设置，也要传当前选择的会话 ID，未选时传 `null`。

| `action` | 参数与结果 |
| --- | --- |
| `catalog` | 读取工具目录。 |
| `preview` | 传 `base, changes`，预览修改。 |
| `save` | 另需 `tool_config`。传 `base, changes`，重试可带 `operation_id`。 |
| `draft-read`、`draft-set` | 按插件和全局或伴侣范围保存当前窗口的临时草稿。写入另需 `tool_config`，传 `draft: null` 清除。 |

### harness:model-config

| `action` | 参数与结果 |
| --- | --- |
| `read` | 读取模型目录、用途和可选列表。 |
| `save` | 传 `change`，请求宿主保存配置。 |
| `test` | 传 `model_id, revision`。宿主展示请求与费用确认，取消返回 `{cancelled: true}`。确认后可能产生实际费用。 |
| `connection_catalog` | 另需 `model_connection_catalog`。传 `connection_id, revision, mode`，`mode` 取 `test` 或 `list`。宿主使用保存的连接和凭据向服务商请求一次模型目录。 |

上表全部操作都需要 `model_config`。编辑连接时保留 `reasoning_protocol` 策略。可选 `auto` 自动识别、`openai_responses` 固定 Responses、`openai` 固定聊天补全等。登记模型及测试计划的只读 `effective_protocol` 表示实际协议，请勿将它写回连接或登记表单。请求对象、修订号和错误详见 [HTTP 接口](../../api/models.md)。

## 操作记录与日志

`harness:events`、`harness:tool-calls` 和以下三个日志请求默认限当前会话。声明 `operation_read` 可跨会话读取。其他操作记录接口都需要 `operation_read`，未选择伴侣时也可以读取全局记录。

| 请求 | 载荷与返回值 |
| --- | --- |
| `harness:operations` | 可用 `session_id, status, started_from, started_to, before, limit`。返回 `{items, next_cursor}`，可传 `view: "summary"`。 |
| `harness:operation` | 传 `operation_id`，默认返回详情，可传 `view: "summary"`。 |
| `harness:events` | 可用 `operation_id, session_id, after_ordinal, limit`。 |
| `harness:tool-calls` | 可用 `operation_id, session_id, before, limit`。`view: "stored"` 读取持久记录。 |
| `harness:usage` | 可用 `session_id, model, owner, started_from, started_to, before, limit, include_summary`。 |
| `harness:call` | 传 `operation_id, owner, call_id`，读取一次模型调用的思考详情、工具、停止原因、本步执行结果和宿主决定。 |
| `harness:logs` | 使用 HTTP 过滤字段，类型字段写作 `event_type`，多标签用 `tag` 数组。列表只返回摘要。 |
| `harness:log` | 传正整数 `ordinal`，可加 `operation_id, session_id`。返回相应日志的完整内容。 |
| `harness:log-tags` | 可传 `operation_id, session_id`，返回范围内出现的标签字典。 |

读取操作列表时，要给共享客户端指定响应名。

```javascript
const page = await HarnessPage.request(
  "harness:operations",
  { limit: 10, view: "summary" },
  { response: "harness:operation-result" }
);
```

如果页面想接管宿主「操作记录」入口，除 `page` 和 `operation_read` 外再声明 `operation_view`。只有唯一一个已激活页面声明该能力时才会接管。收到 `harness:context` 时从 `operation_id` 读取定位目标，普通打开时值为 `null`。没有唯一页面或页面未就绪时显示原生操作记录。

## 导出 JSON

声明 `page_download`，发送 `harness:download-json`，传 `filename` 和 `content` 对象。文件名主体用 1 至 80 个 ASCII 字母、数字、下划线或连字符，扩展名为 `.json`。回执含 `started: true`，旧宿主可能只提供这个字段。

| `status` | 含义 |
| --- | --- |
| `completed` | Windows 桌面确认已完成。`filename` 和 `path` 是文件名与实际保存路径。 |
| `unconfirmed` | 30 秒内没有收到桌面确认，需要查看下载目录。桌面明确中断时会返回 `error`。 |
| `browser` | 普通浏览器已开始下载，到浏览器下载列表查看结果。 |

若希望等待桌面确认，使用 `HarnessPage.request` 时应设置超过 30 秒的超时或提供 `onWaiting`。

## 主题和长文本编辑

示例中的 `theme.css` 和 `theme.js` 放在自定义样式之前。脚本只监听父窗口，给根元素设置 `data-theme`、`data-mode` 和配色变量。`theme` 为 `dark` 或 `light`。可选的 `appearance` 包含主题和强调色，例如 `{"theme":"mist","accent":"#2867a4"}`。`starfield` 和 `pine` 为深色，`mist` 和 `rose` 为浅色，`accent: null` 表示使用主题原色。

| 用途 | CSS 变量 |
| --- | --- |
| 正文、说明、强调与焦点 | `--ui-text`、`--ui-muted`、`--ui-accent` |
| 实心按钮 | `--ui-fill` 和 `--ui-on-fill` |
| 背景和边界 | `--ui-bg`、`--ui-base`、`--ui-panel`、`--ui-surface`、`--ui-input`、`--ui-edge` |
| 状态和浮层 | `--ui-active`、`--ui-hover`、`--ui-danger`、`--ui-warning`、`--ui-success`、`--ui-shadow`、`--ui-scrim` |

宿主在页面下方绘制背景，不给插件传递背景图片或路径。`html` 和 `body` 可以透明，阅读区使用有衬底的表面。需要兼容旧宿主时，可写 `var(--ui-text, #f3f7ff)` 一类回退值。

长文本可以使用宿主共享的展开编辑区。`for` 指向原页面已有的 `textarea` 或只读 `pre`。展开时保留原字段的输入事件、选区和保存入口，文本留在插件页面内。

```html
<link rel="stylesheet" href="/native/ui/expand-field.css">
<script defer src="/native/ui/expand-field.js"></script>
<textarea id="body"></textarea>
<expand-field for="body" label="条目正文"></expand-field>
```

### 主动联系授权

声明 `event_turn` 的页面用 `HarnessPage.request("harness:event-turn", {session_id, action, jobs, tools, limits})`。任务名使用本插件短名，tools 可省略以选择当前可用工具。[授权参数与回执](../../api/plugins.md#事件回合授权)沿用 HTTP 定义。页面桥绑定当前窗口、插件、伴侣和角色。启用前宿主重新预览并要求用户确认费用、数据接收方、托盘驻留和执行范围。页面不能自行传入 confirmed 跳过确认。完整预览还须声明 `turn_preview`，否则只返回预览限制。暂停和恢复作用于本机实例。

确认单次约定时，用 `harness:command` 调用本插件控制命令，附 `confirm_basis: true` 和 `basis_summary`，写明联系时间和内容。宿主弹窗被拒绝时不会调用命令。返回后按原伴侣重读状态，切换伴侣后丢弃旧响应。
