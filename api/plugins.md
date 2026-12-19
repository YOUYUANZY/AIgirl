# 插件管理与调用

[English](../docs/en/api/plugins.md)

[HTTP 接口](接口文档.md) / [安装与启停](#安装与启停) · [读取页面](#读取页面) · [执行命令](#执行命令) · [后台任务](#后台任务)

管理插件时要分清两个版本。`GET /native/plugins` 同时列出保存的配置和本次启动正在运行的版本。客户端展示可用功能时，读取 `GET /native/status` 中已经登记的页面、命令和动作。

## 安装与启停

**`GET /native/plugins`** 返回数组。以下为一个从项目源码加载的插件。

```json
{
  "id": "chat_history",
  "title": "查聊天记录",
  "version": "1.1.1",
  "installed": false,
  "source": "project",
  "running_source": "project",
  "enabled": true,
  "running_version": "1.1.1",
  "pending_restart": false,
  "failure": null
}
```

| 字段 | 含义 |
| --- | --- |
| `id`、`title`、`version` | 插件 ID、名称和配置对应的版本。路径中的 `{name}` 使用 ID。 |
| `source`、`installed` | 来源为 `project` 或 `zip`。`installed` 表示有已保存的 ZIP 安装配置。源码插件可同时满足 `installed=false` 和 `enabled=true`。 |
| `enabled`、`pending_restart` | 配置是否启用，是否仍需重启。 |
| `running_source`、`running_version`、`failure` | 实际运行的来源、版本与失败信息。未运行时来源为 `null`。 |

### 安装 ZIP

**`POST /native/plugins`** 接受 `multipart/form-data`，文件字段名为 `package`。插件可执行本机代码，请先确认包的来源。下面的命令在[示例实例](接口文档.md#跑通第一次对话)中安装一个本地包。

```powershell
$package = Read-Host '插件 ZIP 路径'
curl.exe --form "package=@$package" "$base/native/plugins"
```

宿主把文件解包到数据目录的 `plugins/` 下，按清单 ID 和安装槽位保存下一次启动的配置。201 响应含 `operation_id`、`id`、`version` 和 `host_api`。

损坏的 ZIP、无效清单、Python 组件目标不匹配或缺少声明文件时返回 400 `invalid_package`，保留原配置。

### 启用、停用和卸载

| 接口 | 请求及结果 |
| --- | --- |
| `PUT /native/plugins/{name}` | 用 `{"enabled":true}` 启用已发现的源码插件或已安装的 ZIP。传 `false` 停用。 |
| `DELETE /native/plugins/{name}` | 排队卸载 ZIP，响应中的 `enabled` 为 `null`。重启后若项目仍有同 ID 源码，会重新发现该插件。 |

两者成功均为 200，返回 `operation_id`、`id`、`enabled`、`restart_required`。配置变更在重启后生效。目标不存在返回 404，仅有源码时请求卸载返回 409 `project_plugin`。

## 读取页面

| 接口 | 用途 |
| --- | --- |
| `GET /native/plugins/{name}/assets/{slot}/{path}` | 读取当前运行版本的静态资源。源码插件的 `slot` 为 `project`，ZIP 使用安装槽位。 |
| `GET /native/sessions/{session}/pages/{name}` | 读取该会话的页面数据，返回 `session_id` 和 `data`。 |
| `GET /native/plugins/{name}/page-data` | 调用运行插件登记的只读页面回调，返回回调 JSON。可传 `session_id`。有 `resource` 时原样转交资源读取回调，客户端无需拆解资源标识。 |

资源、页面、会话、回调或试听资源不存在，以及请求槽位与运行版本不一致时，返回 404。

## 执行命令

**`POST /native/commands/{name}`** 的 `name` 使用已登记的全名 `owner.command`。将业务参数置于 `arguments` 对象，省略时为空对象。先根据登记范围填入目标，再按命令的参数定义构造请求。

| 范围 | 必须提供的目标 |
| --- | --- |
| 全局 | 省略两个目标字段。 |
| 会话 | `session_id` |
| 消息 | `session_id` 和 `message_id` |

宿主先校验目标与参数，再执行处理器。200 响应含 `operation_id`、`result`。含发布内容时，宿主一次性将候选部件写入时间线，`result.publish` 返回 `message_id` 和 `media_ids`。模型调用和费用取决于具体命令。

| 状态 | 原因 |
| --- | --- |
| 400 | 目标范围或待发布部件无效。 |
| 404 | 命令或目标缺失。 |
| 409 | 重复提交尚未完成的操作、操作已停止，或组件句柄已释放（`worker_closed`）。 |
| 422 | 参数与已登记的结构不符。 |
| 503 `worker_start_failed` | 插件的 Python 组件启动失败。检查宿主的 `python_worker` 能力和包内组件。 |

**`POST /native/sessions/{session}/actions/{name}`** 用于已登记的消息动作。提交 `message_id`，成功返回 `operation_id` 和 `result`。相同已完成操作可重取结果。缺少会话、消息或动作返回 404。

## 后台任务

`session_job` 归属于宿主绑定的伴侣，操作目标为 `job/{插件}.{任务}`。通过[操作详情](operations.md#操作列表与详情)查执行结果和用量，通过[停止接口](operations.md#查询与停止)请求取消。取消后的终态以操作记录为准。

后台任务没有消息发布权限。插件模型子回合的请求、工具和用量归所属操作，不产生独立聊天输入。页面可用上述数据和命令接口展示插件自己的进度与文稿。

插件作者可继续阅读[插件 SDK](../harness_host/插件接口.md)。图片上传与缩略图见[图库接口](media.md#管理图库素材)。
