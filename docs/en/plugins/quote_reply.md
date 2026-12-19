# Quote a message

[简体中文](../../../plugins/quote_reply/README.md)

Open **More actions → Quote (更多操作 → 引用)** beside a message. The composer shows the author and the original text above your draft. Pick another message to change the quote, or choose **Cancel quote (取消引用)** to keep just your draft.

After sending, click the quote beneath the bubble to jump to the original. For images and voice messages, the preview shows the media type and any available description. Selecting a quote and jumping to a message both happen locally.

If the message is far back in the conversation, AIgirl opens a separate view in the chat showing the message and one page on either side. New messages can still arrive while you read. Click **Back to latest (回到最新消息)** to return to the conversation with your draft intact.

## What your companion can quote

Ordinary messages reach the model in their original wording. When you quote someone, the host includes the quoted author and text with your message. You can check both in the request parameters and log preview.

In [interactive chat](../api/chat.md#interactive-chat), your companion can quote one message visible in the current step in a text bubble. It can quote your current message and send the reply in one action. For older messages, the tool looks for an exact excerpt in the text visible to the model at that step.

If the same excerpt appears more than once, the tool reports the number of matches and the first and last occurrence numbers. The companion can pick an occurrence or provide a longer excerpt. The host publishes the quote only if the target is still visible in that step. Matching and lookup run locally. Choosing again takes another normal model step.

## Installation

The plugin takes effect when the host starts with it enabled. To install it separately, select its ZIP under **Plugins → Manage plugins (插件 → 管理插件)** and restart the desktop app. Existing quotes remain readable after you disable or uninstall the plugin.
