# Model Manager

[简体中文](../../../plugins/model_manager/README.md)

Open **Plugins → Model Manager (插件 → 模型管理)** to connect a provider, register its models, and choose which one handles each task. To set up your first service, see [Models](../models.md).

## Connect a provider and choose models

1. In **Connections (服务连接)**, enter the API base URL, the name of the variable that holds the API key, and a timeout. AIgirl recognizes the reasoning protocols for official DeepSeek and OpenRouter endpoints. For a compatible gateway, select the protocol it supports. The host reads named variables from the working directory’s `.env` file or the process environment. Connections added in **Settings (设置)** appear in the same list. Return to Settings to change those keys.
2. Save the connection and click **Fetch models (获取模型)** to search the provider’s catalog. Choose **Register from catalog (带入登记…)** or **Update registration (更新登记…)**. Check tool support and reasoning capabilities before saving. If the provider publishes reasoning levels and a default, AIgirl imports them. Manual declarations take precedence. You can supply missing capabilities and choose a default from the available levels. Older registrations may show reasoning support as unknown until you update them.
3. In **Uses (用途)**, assign models to default chat and to tasks exposed by enabled plugins. Add models to **Companion model choices (主伴侣可选模型)** to switch between them during chat. The global default is always included.
4. In the upper-right corner of the chat, open **Chat settings (聊天设置)** to choose a model and reasoning effort. Reasoning starts enabled for supported configurations. AIgirl saves both choices per companion and applies them to the next new reply.

Click **Expand form (展开表单)** beside the title when adding or editing a model or connection. **Restore size (还原大小)** keeps your input. Save and Cancel are at the bottom. The forms, catalog, and assignments follow **Settings → Appearance (设置 → 外观)**.

## Check a connection or run a test

Adding, editing, assigning, deleting, and changing chat settings are local operations. **Test connection (测试连通)** and **Fetch models (获取模型)** each make one catalog request and no inference calls.

**Test inference (推理测试…)** asks you to confirm the model, reasoning level, endpoint, call count, output limit, and estimated cost. It makes at most one inference call, which your provider may bill. The page shows the result and operation ID. You can also inspect the host’s operation record.

If the catalog cannot refresh after a successful save, the page keeps the confirmation and operation ID. Reopen Model Manager to read the saved settings.

## Read the model catalog

Each row lists the model, context window, known output limit, and reasoning support. The button on the right imports a chat model. The form fills in the context window when known. Set your own maximum output as needed.

Catalog prices are the provider’s quote at lookup time, in US dollars per million input or output tokens. Actual charges depend on usage. OpenRouter publishes prices, context size, and maximum output. Some compatible services return only model IDs. Missing values appear as **Not provided (未提供)**.

See [OpenRouter model and price fields](https://openrouter.ai/docs/guides/overview/models) and [OpenAI’s model list](https://developers.openai.com/api/reference/resources/models/methods/list).

## Send photos and stickers

Import image support through **Connections → Fetch models → Register from catalog (服务连接 → 获取模型 → 带入登记)**, or edit the model manually. The setting belongs to a specific endpoint and provider model ID. It applies to both photos and stickers.

| Image input | What the model receives |
| --- | --- |
| Send new photos with the message (新照片随消息直传) | New photos in the current model step |
| Read images from tool results on demand (按需读取工具结果) | Images when the model requests them through the image reader |
| Unknown or text only | Text markers for the images |

When enforcing a context window, the host reserves space using an upper bound on tokens per image. Official DeepSeek connections have a built-in value. For other routes, enter a bound appropriate to that route. If you leave it blank, Settings explains the constraint. [Run logs](logs.md) show how many images were attached and why others were skipped. The ledger records the provider’s reported usage.

## Install and package

The host owns connections, registered models, and task assignments. Removing Model Manager leaves saved chat and plugin assignments usable. To clear a disabled plugin’s assignments, open **Bindings for disabled uses (已停用用途的绑定)**.

Plugin ID `model_manager` uses `page`, `model_config`, and `model_connection_catalog` in host API v1. A plugin can [register a new model use through the SDK](../sdk/README.md). It appears after restart. The page reads and edits host settings through the bridge.

Update the host first, then choose the ZIP under **Plugins → Manage plugins → Install or update (插件 → 管理插件 → 安装或更新)** and restart the desktop app. To build the ZIP, run this command in `plugins/model_manager/`. The manifest and `ui/` folder belong at the archive root.

```powershell
python -m zipfile -c ../../runtime/plugin-packages/model_manager-1.3.4.zip plugin.json ui
```
