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
  "origin": "project",
  "running_origin": "project",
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

内置 `market` 只能启停，不能覆盖或卸载。`origin`、`running_origin` 分别标识已选来源和运行来源，取值为 `builtin`（内置）、`project`（项目源码）、`official`（官方市场）、`local`（本地 ZIP），缺失为 `null`。官方包另有 `min_app`（含）、`max_app`（不含，空表示不限）。用本地 ZIP 替换官方包时返回 409 `source_change` 和 `confirmation`。提示同 ID 代码可访问原私有数据，用户同意后以新操作编号重发相同文件并带上该表单字段。

## 市场与本体更新

下表路径均带 `/native` 前缀，均为零模型调用。`GET /native/status` 增加 `market_url`（未运行时为空）、`app_version`、`build_kind`（`development` 或 `release`）、`platform` 和 `managed`。仅 `managed=true` 的实例可请求本体更新。写请求沿用操作头。

| 接口 | 参数和成功结果 |
| --- | --- |
| `GET /market` | 只读缓存，返回 `revision`、`checked_at`、`warning`、`items`。首次无缓存修订号为 0。每项含 ID、版本、字节数、摘要、选择令牌、源码地址、依赖说明、运行和已装版本、来源、启停与待重启状态。`action` 为 `install`、`update`、`installed`、`blocked`，限制见 `reason`。`release_revision` 标明该版本 ZIP 所在的目录修订号。 |
| `POST /market/refresh` | 无请求体。从官方插件仓读取最新的不可变 Release，核对 `catalog.v1.json` 的大小和 SHA-256，成功返回快照和 `operation_id`，失败保留原缓存。 |
| `POST /market/install` | 提交 `revision`、`confirmed:true` 和 1–64 个不同 ID 的 `items`。每项只回传快照的 `id`、`version`、`sha256`、`token`。返回 `operation_id` 和 `installed`。按 `release_revision` 核对各版本的原始 Release 和附件，全部验证通过后整批登记，重启后按插件分别激活。 |
| `GET /distribution/progress/{operation_id}` | 返回已下载字节数 `received` 和总量 `total`，未知总量为空。提交前可用 `POST /native/operations/{operation_id}/cancel` 请求取消。 |
| `GET /updates` · `POST /updates/check` | 前者读本地状态，后者检查本体仓最新不可变 Release，核对 `app.v1.json` 和更新包元数据。均无请求体。返回 `managed`、`version`、`latest`、`revision`、`changes`、`bytes`、`ready`、`blockers`、`message`。 |
| `POST /updates/download` | 提交 `revision`、`version`、`confirmed:true`，暂存校验通过的完整更新包，返回更新状态。 |
| `POST /updates/restart` | 提交 `version`、`confirmed:true`。返回 `restarting:true`、`version` 和 `operation_id`。退出后由启动器备份并试运行，失败恢复旧程序。 |
| `POST /updates/ready` | 仅供试运行窗口首屏就绪后带 `X-Update-Session` 调用。成功返回 `ready:true`，会话错误返回 403，无试运行或确认失败返回 409。 |

409 表示市场已停用、选择已变化、包被本地修改、清单回退、版本不兼容、宿主忙碌或当前实例不支持更新等，按响应原因刷新或排除阻塞后再试。切换期间，除试运行确认外的写入返回 409。来源不符返回 400，超限 413，清单或包校验失败 422，网络失败 502。只有 GitHub 标记为 `immutable:true` 的正式发行版可用于在线分发，草稿和预发布版均会被拒绝。停用市场后仍可独立管理本地 ZIP。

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
