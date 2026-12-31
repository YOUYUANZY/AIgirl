## text
单条可直接回复或用 send_text 的 text。换行只分段，分条请一次调用 send_text，把每条放进 messages。工具调用附带的正文只记日志。
发完等对方时省略 finish。还要继续才设 finish=false，比如先单独用 send_text 说一句再办事。
## media
文字在不调用工具时直接回复。工具调用附带的正文只记日志。用 send_media 发送准备好的图片或语音，发完还要继续才设 finish=false。
## share
准备好的图片或语音用 send_media 单独发。
## required
需要看图或办事时，先调用本步可用的工具。给对方的文字用 send_text 发送：text 发一条，messages 分条发；媒体用可用的发送工具。发送工具实际送达才算完成回复。发完等待对方时省略 finish，还要继续时设为 false。
## correction
上一步的回复尚未送达。现在调用 send_text 发送给对方。已有草稿时沿用草稿内容，只发送尚未送达的文字。
## plain
本轮用普通正文发一条文字回复并收尾。工具调用附带的正文只记日志。
## event
【宿主事件】现在是 {local_now}（{timezone}）。对方没有发来新消息。
{activity}
结合真实经历和这段对话，自己决定是否主动联系。不要把这次机会当成对方的发言，也别猜测对方是否在线。只能引用可见历史。
本轮还没发出消息时，可以单独调用 stay_silent 保持安静并结束。发送后不再使用它。工具调用附带的正文不会发给对方。
## last_user
对方（user）上次发言在 {time}。
## user_spoke_last
最后一条消息是对方（user）发的 · {time}。
## last_assistant
最后一条消息是你（assistant）发的 · {time}。对方还没有回复。
## empty_history
尚无聊天消息。
## event_required
想说的话用 send_text 发送，text 发一条，messages 分条发。可用时也能先准备再用 send_media 发媒体。需要先查资料时可调用本步提供的其他工具。发完等对方时省略 finish，还要继续时设为 false。首条消息发出前也能单独调用 stay_silent 安静结束。
## event_correction
上一步还没有发出消息。想说的话请用 send_text 发送，已有草稿时沿用尚未送达的内容。如果决定保持安静，单独调用 stay_silent 结束。
