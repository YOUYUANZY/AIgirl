# 图片、录音与媒体

[English](../docs/en/api/media.md)

[HTTP 接口](接口文档.md) / [发送图片](#发送图片) · [首次请求回执](#确认照片是否随请求发出) · [图库](#管理图库素材) · [转写](#录音转写) · [播放](#读取和播放媒体)

三种上传方式使用不同的编码。聊天照片放在 JSON 字段 `photo` 里，图库和录音直接上传文件字节。文件上限可从 `GET /native/status` 读取。

## 发送图片

[同步发送、即时输入](chat.md#发送字段)和[回合预览](turns.md#预览模型输入)都支持一张图片。`photo` 和 `image` 互斥。可以只发图片，也可同时附 `text` 和 `reply_to_message_id`。

### 本地照片

在[第一次对话](接口文档.md#跑通第一次对话)的 PowerShell 窗口中运行下面的示例。选择一张本地图片，只预览，不写入时间线，也不发起推理。

```powershell
$file = Read-Host '图片文件路径'
$body = @{
    text = '看这张'
    photo = [Convert]::ToBase64String([IO.File]::ReadAllBytes($file))
} | ConvertTo-Json -Compress
$url = "$base/native/sessions/$($session.id)/turn-preview"
Invoke-RestMethod $url -Method Post -ContentType $json -Body $body
```

`photo` 只接受原始文件的标准 Base64 字符串，省略 data URL 前缀。宿主按内容检查 PNG、JPEG、WebP 或 GIF。单张原文件最大 8 MiB（`photo_max_bytes`），像素上限取 `harness_host.photo_max_pixels`。

| 状态 | 处理 |
| --- | --- |
| 200、202 | 预览和同步发送成功为 200，即时输入保存成功为 202。 |
| 409 | 复用原操作编号时，宿主会核对回执的 `image.sha256`。换图须作为新操作提交。 |
| 413 `photo_too_large` | 降低文件大小或分辨率。 |
| 422 | `invalid_photo` 表示图片无效。检查编码、文件内容，确保没有同时提交 `image`。 |

### 图库素材

```json
{
  "text": "我现在的表情",
  "image": {"owner":"stickers","id":"素材标识","lore":"本次使用的梗标识"}
}
```

`owner` 对应 `GET /native/status` 的 `image_libraries` 中的提供方。`id` 取自该图库，`lore` 可省略。重发同一操作时，图片、梗、引用和配文都要保持一致，冲突返回 409。提供方已停用时新发返回 409，找不到素材返回 404。

发布后，宿主保存消息媒体副本。普通照片可通过部件的 `media_id` 读取原文件。新发表情的最长边为 224 像素，历史消息继续返回发布时的副本。

## 确认照片是否随请求发出

先查询[伴侣模型](models.md#伴侣的聊天模型)。`current` 与 `candidates` 中的 `photo_input` 提供 `mode` 和 `missing_budget`。后者依据已知模型窗口和生效连接提示是否缺少每张照片的 Token 上界。

| `mode` | 预期行为 |
| --- | --- |
| `user` | 首次请求可直接附上新照片。 |
| `tool` | 模型可按需调用 `read_chat_image`。未声明工具能力时按 `text` 展示。 |
| `text` | 只传文字。 |
| `unknown` | 当前没有足够的能力信息。 |

发送后，读取 `GET /native/sessions/{session}/messages/{message}?view=display`，或在消息列表使用同一视图。普通用户照片可带 `photo_delivery`。以下示例表示首次请求因上下文预算不足跳过了图片。

```json
{"photo_delivery":{"mode":"user","status":"skipped","reason":"context_budget"}}
```

- `pending` 表示首次回复仍在处理。已有出站记录时返回当时的 `mode`。
- 直传时 `attached` 表示请求已附图。`skipped` 的 `reason` 取 `unknown_image_tokens`、`context_budget`、`request_limit`、`unavailable` 或 `input_unavailable`。
- 按需模式以首次请求的工具清单为准。缺少读图工具时显示 `text`。工具可用但已知缺少每图预算时保留 `tool`，附 `reason: unknown_image_tokens`。要确认之后是否读图，请查[后续调用](operations.md#单次模型调用)。

回执按新照片的媒体 ID 关联首次主模型调用的 `model_call.photo_delivery`。它只记录请求中包含的内容，服务商是否接受请求、模型是否理解图片需要另行判断。引用、候选、工具重看和继续回复都不会改写首次结果。旧记录或缺少请求证据时可能省略该字段。读取免费，`stored` 原文和候选统计保持不变。

## 管理图库素材

**`POST /native/plugins/{name}/images`**

必填查询参数 `filename` 为 1–255 个字符的文件名，可选 `session_id` 指定伴侣。请求体为图片原始字节，最大 8 MiB。200 响应含 `operation_id` 和提供方返回的 `result`。未启用返回 409，超大返回 413，图片无效返回 422。

**`GET /native/plugins/{name}/images/{asset}/thumbnail`**

读取已登记素材的缩略图字节。缺图返回 404。

## 录音转写

**`POST /native/sessions/{session}/transcriptions/{provider}`**

从 `GET /native/status` 的 `transcribers` 选择提供方 ID。用 `Content-Type: audio/webm` 或 `audio/wav` 发送原始录音，最多 8 MiB（`recording_max_bytes`）。

本机转写沿用原路径。若提供方带 `upload_target`，调用方须在发送前告知用户接收方和可能的费用，并在查询中带上经过 URL 编码的原标识。

- 仅允许本段时加 `?upload_target=speech.example.com%2Fworkspace-a&confirm_upload=true`，宿主不保存这次许可。取消时不提交。
- 已有[长期许可](settings.md#录音上传授权)时只带 `?upload_target=speech.example.com%2Fworkspace-a`。宿主仍逐次核对。更换目标或撤销后应重新取得确认。每次云端转写最多发送一次，不自动重试。

200 响应含 `operation_id` 和 `text`。桌面端用识别文字填充草稿，发送消息需要另行提交。音频仅用于当次转写，文字保存在操作结果中。语音插件可按实际调用报告用量。

| 状态 | 原因 |
| --- | --- |
| 404 | 会话或提供方缺失。 |
| 409 | 缺少接收标识或授权（`transcription_confirmation_required`）、接收方已变（`transcription_target_changed`）、操作编号重复或已停止。授权检查失败时不调用转写处理器。 |
| 413、415 | 文件过大或格式不受支持。 |
| 422 | 音频为空、未识别出文字或授权参数重复、无效。`confirm_upload` 只接受 `true` 和 `false`，缺省为 `false`。 |
| 500、502、504 | 无法读取授权、云服务失败或超时。超时时服务端处理和费用可能未知。 |

## 读取和播放媒体

| 接口 | 成功响应 |
| --- | --- |
| `GET /native/media/{media}` | 200，原 MIME 类型和已发布的媒体字节。 |
| `POST /native/media/{media}/play` | 200，记录一次历史播放开始，返回 `media_id` 和 `operation_id`。 |

未入库或缺失的媒体返回 404。播放完成或失败后，用播放操作的编号提交[桌面回执](operations.md#桌面回执)。
