# 模型连接、用途与测试

[English](../docs/en/api/models.md)

[HTTP 接口](接口文档.md) / [默认模型](#设置默认模型) · [模型目录](#读取模型配置) · [修改配置](#修改模型配置) · [查询服务商](#检查连接与拉取目录) · [推理测试](#执行一次推理测试) · [伴侣模型](#伴侣的聊天模型)

只需为聊天配置一个默认模型时，使用 `/native/settings/model`。管理多条连接或为插件指定不同模型时，使用 `/native/model-config`。

- **连接**保存 API 根地址、凭据来源和超时。一个连接可供多个模型使用。
- **模型**把服务商的模型标识与本地显示名、能力和限制关联起来。
- **用途**决定每类任务调用哪个模型。基础聊天用途为 `default_chat`，每位伴侣还可单独选择。

查询服务商目录可能访问网络。**提交推理测试会发起最多一次模型调用，可能计费。**

## 设置默认模型

**`GET /native/settings/model`** 返回 `revision`、`base_url`、`model`、`reasoning_protocol`、`effective_protocol`、`tools`、`timeout_seconds`、`vision`、`has_key`、`connection_id`、`default_model` 和 `error`。已登记的默认模型可以直接编辑。其他来源以启动配置预填，`connection_id` 为 `null`。`reasoning_protocol` 是已选策略，`effective_protocol` 是按表单地址和型号解析出的接口，缺少地址或型号时为 `null`。

**`PUT /native/settings/model`** 将连接、登记和默认绑定一起保存。

| 请求字段 | 规则 |
| --- | --- |
| `revision` | GET 返回的非负整数修订。 |
| `base_url` | HTTP(S) API 根地址，最多 2048 字符。不能带内嵌凭据、查询或片段。 |
| `model` | 服务商模型名，1–240 个字符。 |
| `reasoning_protocol` | 可选，取值同下文 `save_connection`，不接受 `null`。省略时同地址保留已选策略，新地址使用 `auto`。 |
| `tools` | 布尔值，声明是否支持工具调用。 |
| `timeout_seconds` | 正整数秒。 |
| `api_key` | 可写入新密钥，须为非空可打印 ASCII，不能含空格。省略或传 `null` 时仅沿用同地址的已有密钥。 |
| `vision` | 可选的[图片能力](#图片与思考能力)，允许为 `null`。 |

200 响应含 `operation_id`、`id`、`revision` 和 `model_calls: 0`。回执和操作日志只保留结果，密钥状态用 GET 的 `has_key` 核对。地址变更且未提供新密钥或缺少凭据时返回 422 `credential_required`。其他无效字段返回 422 `settings_input_invalid`。

## 读取模型配置

**`GET /native/model-config`** 返回实例当前修订和可选项。

| 字段 | 内容 |
| --- | --- |
| `revision`、`error` | 非负整数修订。启动配置异常时 `error` 为 `model_config_invalid`。 |
| `connections`、`models` | 连接含 `reasoning_protocol`。登记模型含只读 `effective_protocol`，启动模型和插件提供的模型可省略。模型可带 `vision`、`reasoning`。`reasoning_status` 为 `ready`、`unknown`、`unsupported` 或 `unadapted`。 |
| `uses` | 每个用途含 `id`、`owner`、`title`、`kind`、`capabilities`、`status`、`model_id` 和 `candidates`。后者列出兼容的模型 ID。 |
| `inactive_bindings` | 停用用途保留的 `id` 与 `model_id`。 |
| `companion_models` | 用户手动加入伴侣候选的模型 ID，保持选择顺序。 |

用途状态 `ready` 表示就绪，`unconfigured` 表示尚未选择，`unavailable` 表示已选模型不可用，`incompatible` 表示能力不匹配。

## 修改模型配置

**`POST /native/model-config`** 一次提交一项 `action`，附上最近一次读取的 `revision`。例如，下面的请求创建一个连接。`api_key_env` 填环境变量名。示例地址仅用于演示结构。

```json
{
  "revision": 0,
  "action": "save_connection",
  "connection": {
    "name": "聊天服务",
    "base_url": "https://example.com/v1",
    "api_key_env": "CHAT_API_KEY",
    "timeout_seconds": 60,
    "reasoning_protocol": "auto"
  }
}
```

200 响应含 `operation_id`、`revision`、`id` 和 `model_calls: 0`。后续登记模型时，用返回的 `id` 作 `connection_id`，并采用新的修订号。同一已完成操作编号可重取结果。

| `action` | 附加参数 |
| --- | --- |
| `save_connection` | `connection` 按上例填写。地址、超时的要求同默认模型设置。`reasoning_protocol` 取 `auto`（默认）、`openai_responses`、`openai`、`compatible`、`deepseek`、`openrouter`、`glm`、`kimi`、`qwen`、`gemini`、`gemini_openai` 或 `anthropic`。修改已有连接时附 `id`，省略或为空时新建。 |
| `save_model` | `model` 对象必填 `name`、`connection_id`、`provider_model`。可选正整数 `max_output_tokens`、`context_window_tokens`，布尔 `tools`，以及 `vision`、`reasoning`。修改时附 `id`，省略或为空时新建。 |
| `bind` | `use_id` 和 `model_id`。将 `model_id` 设为 `null` 可清空启用用途的选择或移除停用用途的绑定。 |
| `save_companion_models` | `model_ids` 按用户选择排序，新增模型须可用。重复返回 422 `chat_model_duplicate`。移除仍被伴侣使用且将退出有效候选的模型返回 409 `model_in_use`。 |
| `delete_model`、`delete_connection` | 指定 `id`。仍被使用时返回 409 和引用位置。 |

`reasoning_protocol` 决定连接的请求格式和认证方式，根地址按原值保留。`auto` 在 OpenAI 官方 HTTPS v1 根地址按每个登记模型的 `provider_model` 选择协议，详见[识别范围](../docs/models.md#选择接口协议)。同一自动连接下的不同模型可使用不同协议。显式指定覆盖自动选择，影响这条连接下的所有模型。失败不跨协议重发。

- `openai_responses` 调用 `POST <base_url>/responses`，用 Bearer 认证。`openai` 固定调用 `POST <base_url>/chat/completions`。两者均用 `GET <base_url>/models` 查询目录。
- `gemini` 调用 `POST <base_url>/models/{model}:generateContent`，`anthropic` 调用 `POST <base_url>/messages`。Claude 未登记最大输出时使用 `harness_host.anthropic_max_output_tokens`，旧配置缺此项时可手动登记输出上限。
- 其他显式协议和未识别地址的 `compatible` 使用聊天补全。记忆整理使用绑定模型的默认思考设置。

### 冲突与校验错误

配置保存、读取连接目录及测试都校验修订号。冲突返回 409 `model_config_conflict`，请重新读取配置再合并修改。`/native/model-config` 下的参数校验失败返回 422 `model_config_input_invalid`。对象缺失为 404，绑定不匹配或配置文件需要修复为 409，目录损坏时错误码为 `model_config_invalid`。写入失败为 500。

## 检查连接与拉取目录

**`POST /native/model-config/connection-catalog`** 接收已保存的 `connection_id`、`revision` 和 `mode`。`test` 检查能否取得有效列表，`list` 另返回 `models` 数组。空列表也算成功。

真实连接沿用已保存的超时和进程代理，发起一次目录请求。原生及兼容连接使用 `GET <base_url>/models`，OpenRouter 使用 `GET <base_url>/models/user`。假模型模式返回本地目录。读取目录不会修改模型登记或用途绑定。

200 响应含 `operation_id`、`connection_id`、`revision`、`model_count`、`has_more`、`model_calls: 0`、`fake` 和 `duration_ms`。原生 Gemini 和 Claude 的 `has_more` 为真时仅返回首批，`model_count` 为本批数量，其他模型可手动登记。其余连接返回 false。操作记录只留摘要，复用操作编号返回 409。

| `models[]` 字段 | 含义 |
| --- | --- |
| `id`、`name`、`chat` | 模型标识、名称和聊天能力。 |
| `context_window_tokens`、`max_completion_tokens` | 上下文容量和最大输出 Token 数。 |
| `input_usd_per_million`、`output_usd_per_million` | 输入和输出每百万 Token 的美元价格。 |
| `request_usd`、`has_price_overrides` | 每次请求固定费用与价格覆盖标志。 |
| `tools`、`reasoning`、`vision` | 服务商公布的工具、思考和图片能力。 |

价格为十进制字符串。未知的价格、容量和聊天能力为 `null`。宿主转换 [OpenRouter 定价字段](https://openrouter.ai/docs/guides/overview/models)，通用目录只采纳明确标明美元单位的字段。另见 [OpenAI 模型列表](https://developers.openai.com/api/reference/resources/models/methods/list)。

连接缺失为 404，缺少凭据或修订冲突为 409。认证失败、目录不可用、远端拒绝或无效响应为 502，超时为 504。

## 执行一次推理测试

1. **`GET /native/model-config/test`** 用查询参数 `model_id`、`revision` 读取计划。这里的 `model_id` 是已登记模型的 32 位小写十六进制 ID。启动模型标识 `configured` 不能直接用于测试。
2. 展示 `model_id`、`revision`、`model`、`base_url`、`effective_protocol`、`text`、`max_output_tokens`、`timeout_seconds`、`max_calls`、`fake` 和 `estimated_cost_usd`。有生效思考设置时另带 `reasoning`。读取计划不发起推理。
3. 确认后再向 **`POST /native/model-config/test`** 提交相同的 `model_id`、`revision` 和 `"confirmed":true`。宿主用计划中的固定短消息和限额执行，独立记账。

成功响应含 `operation_id`、`model_id`、`revision`、`model_calls`、`has_text`、`cost_usd`、`input_tokens`、`output_tokens` 和 `duration_ms`。费用和用量未知时为 `null`。重放已完成的操作编号可取回原结果。

模型缺失返回 404，测试功能不可用为 409。认证失败、连接失败、服务商拒绝为 502，超时为 504。上游 HTTP 429 返回 502 `model_test_rate_limit`，提示核对频率和额度。上游 HTTP 503 仍返回 502 `model_test_rejected`，`detail` 提示服务暂不可用并注明 HTTP 503。输出截断、拒绝生成、无效回包分别返回 502 `reply_output_limit`、`model_response_blocked`、`model_response_invalid`。请求不自动重试或跟随重定向。旧版千问的 `max_tokens` 仅限制可见回答，思考可能另计。

## 图片与思考能力

**`vision`** 为 `null` 时能力未知。声明对象包含 `base_url`、`provider_model`、`mode`（`text`、`tool`、`user`）、`source`（`manual` 或 `directory`），以及可空正整数 `tokens_per_image`。地址或模型标识与声明不符时回到未知，更改连接地址会清除旧声明。照片实际发送情况见[首次请求回执](media.md#确认照片是否随请求发出)。

**`reasoning`** 为 `null` 时能力未知。登记对象的字段如下。

| 字段 | 规则 |
| --- | --- |
| `mode` | `unavailable`、`optional`、`required`。 |
| `levels` | 服务商提供的档位列表，不能重复。 |
| `default_effort`、`provider_default_effort` | 若有默认值，须在档位列表内。 |
| `source` | `manual` 或 `directory`。 |

生效的思考配置含 `enabled`、`effort`、`source` 和 `protocol`。来源为 `companion`、`registration` 或 `provider`。预览和调用限制中的 `generation.reasoning` 返回生效值，`generation.ignored` 列出已知被忽略的采样参数。服务商报告的 `reasoning_tokens` 见[模型调用](operations.md#思考内容)。

## 伴侣的聊天模型

**`GET /native/sessions/{session}/chat-model`** 返回 `revision`、`catalog_revision`、`model_id`、`default_model_id`、`effort`、`current`、`reasoning`、`error` 和 `candidates`。生效推理、错误未知或不适用时为 `null`。

每个模型项含 `id`、`name`、`connection`、`available`、`interactive` 和 `reasoning`，可带 `vision` 与 `photo_input`。可用的全局默认模型会自动列入候选。

**`PUT /native/sessions/{session}/chat-model`** 同时提交伴侣修订和目录修订。以下示例假定两者均为 0，选择沿用全局模型及其默认思考档位。

```json
{"revision":0,"catalog_revision":0,"model_id":null,"effort":null}
```

允许关闭思考时可用 `"effort":"off"`，其余取已声明档位。保存一次性生效，200 返回 GET 视图及 `operation_id` 和 `model_calls: 0`。新回复使用新选择，已开始的回复继续使用原快照。

伴侣不存在为 404，修订冲突为 409 `chat_model_conflict`，模型或档位不可用为 409 `chat_model_unavailable` 或 `chat_reasoning_unavailable`。
