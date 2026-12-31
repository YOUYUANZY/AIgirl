# 外观与聊天设置

[English](../docs/en/api/settings.md)

[HTTP 接口](接口文档.md) / [背景](#主题和背景) · [头像](#头像) · [侧栏](#侧栏) · [提示词](#系统提示词) · [回复节奏](#回复节奏) · [默认模型](models.md#设置默认模型)

这些设置由宿主按实例保存。每个 PUT 独立提交，已完成的操作可用相同编号重取回执。请求超时后请先查[操作状态](operations.md#查询与停止)并重读设置。

带 `revision` 的设置需要先 GET，编辑后把原值随 PUT 交回。修订冲突时重新载入并合并修改。不同设置的修订类型可能不同，保留读取到的类型和值。

## 主题和背景

**`GET /native/settings/appearance`** 返回当前外观。新实例的初始值如下。

```json
{
  "revision": 0,
  "theme": "starfield",
  "accent": null,
  "transparency": 68,
  "blur": 18,
  "backgrounds": {}
}
```

**`PUT /native/settings/appearance`** 要求完整提交前五项。`backgrounds` 可省略，只提交需要改动的图片。

| 字段 | 取值 |
| --- | --- |
| `revision` | 非负整数。成功保存或删除有专属背景的伴侣时递增。 |
| `theme` | `starfield`、`pine`、`mist` 或 `rose`。 |
| `accent` | 六位 RGB 色值，如 `#2867a4`。返回小写。`null` 跟随主题。 |
| `transparency` | 非聊天页面全局图片透明度。整数 0–100，100 表示隐藏。 |
| `blur` | 模糊半径，整数 0–40，单位 px。 |
| `backgrounds` | 键为 `global` 或 32 位小写十六进制伴侣 ID。读取时仅列已有图片，值为 WebP 的 SHA-256 摘要。写入时值为原图 Base64 或 `null`（删除），一次最多修改全局和一位伴侣。 |

例如，当前修订为 2，改用薄雾主题并移除全局背景。省略的伴侣专属背景会保留。

```json
{
  "revision": 2,
  "theme": "mist",
  "accent": null,
  "transparency": 68,
  "blur": 18,
  "backgrounds": {"global": null}
}
```

整次写入一起提交。200 响应返回保存后的视图和 `operation_id`、`model_calls: 0`。重取成功回执时，操作编号、路径和伴侣须一致。旧修订返回 409 `appearance_conflict`。

**`GET /native/settings/appearance/background/{owner}`** 读取 `image/webp`，禁止缓存。聊天依次采用专属图、全局图、内置星野。背景图存于本机，模型、插件上下文和日志均不接收图片。缺图返回 404 `background_missing`，非法对象格式返回 422 `settings_input_invalid`。读写失败返回 500 `appearance_read_failed` 或 `appearance_write_failed`。

## 头像

`owner` 可取 `user`（本实例所有对话共用）或伴侣 UUID。响应中的伴侣 ID 使用 32 位小写十六进制。宿主只保留当前头像，历史消息也显示当前头像。头像只用于本机界面，图片不会进入模型输入、聊天媒体或操作结果。

| 接口 | 请求与响应 |
| --- | --- |
| `GET /native/settings/avatars` | 返回 `{"versions":{}}` 或已设置的头像映射。键为 `owner`，值为 PNG 的 SHA-256 十六进制摘要。 |
| `GET /native/settings/avatars/{owner}` | 返回 256×256 的 `image/png`，禁止缓存。未设置或已移除为 404 `avatar_missing`。 |
| `PUT /native/settings/avatars/{owner}` | 只提交 `photo`，值为原图 Base64 字符串。`{"photo":null}` 恢复默认。返回 `operation_id`、`owner`、`version` 和 `model_calls: 0`。恢复默认后 `version` 为空。 |

读写失败返回 500 `avatar_read_failed` 或 `avatar_write_failed`。未收到回执时，重读 `versions` 可确认当前图片。

### 上传图片的限制

头像和背景均接受 PNG、JPEG、WebP、GIF，单张原图最多 8 MiB，像素数受 `photo_max_pixels` 限制。宿主按方向校正首帧，移除元数据。头像居中裁成正方形，背景等比缩放到 `background_max_edge` 以内。

跨源写入返回 403 `origin_invalid`，伴侣不存在为 404 `session_missing`，操作冲突为 409 `operation_exists`。文件超限为 413 `photo_too_large`，字段格式错误或图片无效为 422 `settings_input_invalid` 或 `invalid_photo`。

## 侧栏

**`GET /native/settings/sidebar`** 返回固定页面的插件 ID，例如 `{"pinned":["memory"]}`。默认数组为空。展示时与 `GET /native/status` 的运行页面取交集。停用或卸载插件后保留偏好。

**`PUT /native/settings/sidebar`** 一次只修改一项，仅接受以下两个字段。取消固定时传 `false`。

```json
{"page":"memory","pinned":true}
```

`settings/sidebar.json` 按项原子更新，同一项最后一次成功保存生效。200 响应含完整 `pinned` 数组、`operation_id` 和 `model_calls: 0`。未运行或缺页为 404 `sidebar_page_missing`，读写失败为 500 `sidebar_read_failed` 或 `sidebar_write_failed`。

## 录音上传授权

**`PUT /native/settings/transcriptions/{provider}`**

从 `GET /native/status` 的 `transcribers` 取提供方 `id` 和 `upload_target`。用户选择「始终允许」时提交以下 JSON，将 `allowed` 改为 `false` 可恢复每次询问。选择「仅这一次」时直接使用[录音转写](media.md#录音转写)的确认参数。

```json
{"upload_target":"speech.example.com/workspace-a","allowed":true}
```

200 返回 `operation_id`、`provider`、`upload_target`、`upload_allowed` 和 `model_calls: 0`。授权本身不提交录音。每个提供方仅保留一个目标，保存在实例的 `settings/transcriptions.json`，所有伴侣共用。重启、停用或卸载后保留，重装后相同提供方和目标可继续使用。撤销对后续请求生效，已提交的录音无法收回。

提供方缺失返回 404。本机项或接收方变化返回 409。字段缺失、多余、类型不符或目标格式错误返回 422。读写失败返回 500。保存失败时不要提交录音。

## 系统提示词

**`GET /native/settings/chat-prompt`** 返回即时聊天系统卡全文 `text`、内容修订 `revision` 和来源 `source`。`builtin` 使用内置内容，`instance` 使用本实例的覆盖内容。响应只包含可编辑的系统卡与其元数据。[模型输入标签](turns.md#模型输入标签)由宿主在组装时添加，无需在保存时传入。自动发送模式下同时具备 `send_text` 和 `send_media` 时，`instance` 使用自定义卡，不追加默认发送说明。

**`PUT /native/settings/chat-prompt`** 提交 `revision` 与 `text`。文本须含非空白内容，显式传 `null` 恢复内置指令。200 响应含 `operation_id`、`revision`、`model_calls: 0`。修订冲突为 409 `prompt_conflict`。新预览和新回复读取更新后的指令。

## 回复节奏

**`GET /native/settings/chat-pacing`** 返回 `settings`、`source`（`config` 或 `instance`）和 `revision`。

**`PUT /native/settings/chat-pacing`** 提交原 `revision` 和完整的 `settings`，或传 `"settings":null` 恢复 `config.toml`。整数上限为 2147483647。

| `settings` 中的字段 | 类型 |
| --- | --- |
| `input_wait_ms`、`continue_wait_ms`、`max_typing_ms` | 非负整数，单位毫秒。 |
| `characters_per_second` | 正整数，每秒字符数。 |
| `timeline_gap_minutes` | 正整数，默认 10 分钟。同一自然日内，相邻消息间隔达到该值时，聊天窗口显示 `HH:mm`。 |
| `simulate_typing`、`split_lines` | 布尔值，分别控制模拟输入和按行拆分。 |

同时开启两项时，聊天页将伴侣新回复的非空行依次显示。首个气泡无需补等，之后每个文字气泡按可见字符数和 `characters_per_second` 计时，分别受 `max_typing_ms` 限制。同一条消息的行间不另加 `continue_wait_ms`。拆行保留消息 ID、原文与引用，读取历史无需等待。

聊天窗口按本地时间显示，首条有时间的消息和跨日后的首条消息显示完整日期和时分。时间标签不改变回复分组。更改间隔立即应用于已有消息，只影响界面。旧实例文件缺少 `timeline_gap_minutes` 时使用配置值，旧版请求省略此字段时保留当前值。

200 响应含生效视图、`operation_id`、`model_calls: 0`。进行中的回复仍按原节奏执行。修订冲突返回 409 `pacing_conflict`，写入失败返回 500 `pacing_write_failed`。

所有设置表单的字段校验失败为 422 `settings_input_invalid`。非同源写入为 403 `origin_invalid`，复用冲突的操作编号为 409 `operation_exists`。
