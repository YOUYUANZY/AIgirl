# Usage and costs

[简体中文](../../../plugins/usage/README.md)

Open **Plugins → Costs (插件 → 费用)** to see the known total in US dollars, the call count, and the number of calls whose cost is unknown. The default range covers the last seven calendar days, including today, in your local time zone. You can also choose today, this month, or all time.

Filter by all companions or the companion selected in the host sidebar. Click a model name in the list to show only that model.

## Read the ledger

Each row represents one call, in host ledger order. The timestamp is the start of the operation that made the call. Rows show the model and the component responsible. Expand **Details (详情)** for the full timestamp, purpose, exact amount, and price source. You can also copy the operation ID to look it up in [Run logs](logs.md). In narrow windows, input and output token counts appear here too.

The known total includes both provider-reported amounts and the host’s estimates. Unknown amounts are shown separately. For new chat calls to an official OpenRouter endpoint, the host records `usage.cost` as **Reported by provider (服务商报告)**. Earlier entries retain their original amounts.

Opening the page, refreshing, or changing a filter recalculates the total. Navigating to an older page retrieves only that page’s rows and keeps the original filters and totals. Click **Refresh (刷新)** for the latest summary and entries.

The summary, filters, and ledger follow the theme and accent color in **Settings → Appearance (设置 → 外观)**. Update the host and plugin together on installed copies of AIgirl.

## Run from source or install separately

When you run `启动桌面.cmd` from the development project root, the host discovers `plugins/usage/plugin.json` and enables it by default. **Costs (费用)** appears under **Plugins (插件)**. **Manage plugins (管理插件)** lists the source as **Project source (项目源码)**. Restart the desktop app after enabling or disabling the plugin. An installed ZIP with the same ID takes precedence.

To package the plugin for another installation, run this in PowerShell from the project root.

```powershell
$packageDir = New-Item -ItemType Directory -Force runtime/plugin-packages
Push-Location plugins/usage
try {
    python -m zipfile -c (Join-Path $packageDir.FullName 'usage-1.0.3.zip') plugin.json ui
} finally {
    Pop-Location
}
```

On the receiving installation, open **Plugins → Manage plugins (插件 → 管理插件)**, select `runtime/plugin-packages/usage-1.0.3.zip`, and click **Install or update (安装或更新)**. Restart AIgirl. The host extracts the files to `<data root>/plugins/usage/<installation slot>/`. Disabling or uninstalling the ZIP takes effect on the next launch. The host retains the ledger, so you can view it again after re-enabling the plugin.

The ZIP contains the manifest and static page. It declares `page` and `operation_read` and queries costs through the [host’s page bridge](../sdk/README.md). Opening the page, filtering, paging, and refreshing are read-only operations and make no model calls.

For more about the underlying records, see [Individual model calls](../api/operations.md#individual-model-calls).
