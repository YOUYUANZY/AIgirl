# Stickers

[简体中文](../../../plugins/stickers/README.md)

Click **Stickers (表情)** in the chat composer and pick an image. Add a caption or quote a message if you like. Use **Choose a meaning (选梗)** to say which inside joke you have in mind. Press Enter to send or Shift+Enter for a new line.

Each companion has a separate draft. The recent list follows the order of stickers actually sent in that conversation. The picker and library follow the theme and accent color in **Settings → Appearance (设置 → 外观)**. Keep the host and plugin up to date together on installed copies.

## Find a sticker

The picker and library open with **All moods (全部心情)** selected. Combine a mood with recent items, favorites, search, and multiple tags. Expand **More tags (细分标签)** to pick tags. The collapsed control shows how many are selected. **Clear filters (清除筛选)** returns to the whole library.

Each sticker has one main category. Automatic categorization uses exact matches against ordinary tags.

| Category | Matching tags |
| --- | --- |
| Happy (开心) | `开心`, `高兴` |
| Sad (难过) | `难过`, `伤心` |
| Angry (生气) | `生气`, `愤怒` |
| Surprised (惊讶) | `惊讶`, `吃惊` |
| Affection (喜欢) | `喜欢`, `喜爱` |
| Speechless (无语) | `无语` |

If exactly one category matches, the sticker goes there. No match or several matching categories put it in **Other (其他)**.

Choose a category during import, edit one sticker, or use **Organize (整理)** to change several at once. A manual choice stays in effect until you choose **Categorize by tags (按标签归类)**. Importing a duplicate reuses the existing entry. Adding tags recalculates automatic categories.

## Import and organize images

The management page opens on the library. Choose **Import stickers (导入表情)**, drag images onto the page, or paste them. Review the preview and click **Save to library (保存到图库)**. Find new stickers under **All (全部)**.

AIgirl reports how many files were added, how many were duplicates, and how many did not finish importing. If the image was saved but an organization step failed, the list identifies what you can retry. Identical files share an entry. You can add tags in bulk.

- PNG, JPEG, WebP, and GIF are supported.
- Each file can be up to 8 MiB, with up to 16 million pixels per frame.
- Animations can have up to 120 frames and 40 million pixels in total.

The library keeps the original file and uses thumbnails for previews. Search looks at ordinary tags, the image description, and any text on the image. Select multiple tags to filter by all of them.

Use **Organize (整理)** to select several images, add or remove tags, or control which companions can send them. Under **Manage library tags (管理图库标签)**, you can rename or merge tags. Beside an image in chat, choose **More actions → Favorites and usage (更多操作 → 收藏与用法)** to save it as a sticker, add context for an inside joke, or flag a case where it was used incorrectly.

## Explain an inside joke

Use the description for a neutral account of what the image shows and the name for your own shorthand. Under **Add background (补充梗背景)**, record the story behind the joke, private nicknames, typical lines, or situations where the sticker might come across the wrong way.

Each meaning has its own audience, initially the current companion. You can link an existing meaning to other images or give one image several meanings. Select one or more companions to share it with. The app shows what you are about to share first. The original chat reference is visible only in the source conversation.

Editing the details or removing a sticker leaves the image and caption in earlier messages intact.

## Decide who can send a sticker

By default, all companions, including future ones, can send stickers you import or save from chat.

1. Open **Edit sticker → Which companions cannot send this sticker (编辑表情 → 禁止哪些伴侣发送这张表情)**.
2. Select the companions to exclude and click **Save details (保存资料)**.
3. To replace the exclusion list on several stickers, choose **Organize → Set sending restrictions in bulk (整理 → 批量设置发送限制)**.

An empty list restores the default. Select **All companions (所有伴侣)** to reserve a sticker for your own use.

After an upgrade, images that used the old default become available to everyone. Images with an explicit list of companions keep that list until you choose **Switch to an exclusion list (改用排除名单)** in the editor.

In [interactive chat](../api/chat.md#interactive-chat), a companion uses `stickers__search` to find stickers and `send_media` to send one. **Use only when there’s a relevant inside joke (有合适的梗才主动使用)** requires a description of that joke visible to the companion. You can turn off the companion’s ability to send stickers on its own under **Companion settings (伴侣设置)**.

## How companions choose stickers

Open **Stickers → Manage stickers → Companion settings (表情 → 管理表情 → 伴侣设置)** and save your preferences for the current companion. The model gets up to three candidates by default. You can set any positive integer as the limit.

AIgirl first checks sending restrictions, explicit tags, and who can see each meaning. The default ranking priorities are listed below. You can reorder them. Ties are broken by asset ID.

1. **Use less often (少发)** lowers a sticker’s priority. It is a single flag, so clicking repeatedly has no extra effect.
2. **Text match** gives eight points for each whole search term and one point per matching pair of adjacent characters. You can adjust the weights in advanced settings.
3. **Rotation** puts unused stickers first, then the ones that have gone the longest without being used.

With **Use images when the model supports them (按模型能力看图)**, the current chat model must support tools and have image input registered. Only the model step immediately after the search receives candidate thumbnails. When no text matches, the model can still choose from images that meet the other conditions.

With **Choose from text only (仅按文字资料挑选)**, a nonempty query with no text matches returns no results. If your provider omits image capabilities from its catalog, [register them manually](model_manager.md) for the endpoint. DeepSeek’s official 1017 model supports images in tool results.

The model may reply with text instead. Only the selected sticker enters the timeline. For animations, the model sees the first frame and the sent sticker can still animate. Providers meter image input. Eligibility and context limits can reduce the number of images below the candidate cap.

## Image size, storage, and cost

Stickers sent by you or a companion retain their aspect ratio. The longest edge is capped at 224 pixels. Smaller images use the original file. Larger ones use the existing static PNG or animated GIF thumbnail. Chat displays stickers at up to 128 × 128 CSS pixels, including in older messages. Small images keep their natural size.

Importing, organizing, searching, and previewing run locally and make no model calls. Sending uses your current chat configuration. The plugin keeps its private database under `plugin_files/stickers/data` in the instance data directory. The host stores published media.

The library reads usage and visible meanings for each companion in batches from one read-only snapshot. When a companion searches, it reads only the data needed to filter, rank, and interpret stickers.

## Build and install the ZIP

Select the ZIP under **Plugins → Manage plugins → Install or update (插件 → 管理插件 → 安装或更新)**, then restart the desktop app. To build the ZIP, run this command in `plugins/stickers/`.

```powershell
python -m zipfile -c ../../runtime/plugin-packages/stickers-1.2.3.zip plugin.json plugin.py config.toml library.py index.html stickers.js style.css
```
