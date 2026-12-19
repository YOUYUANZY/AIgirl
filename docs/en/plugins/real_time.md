# Real time

[简体中文](../../../plugins/real_time/README.md)

When you return to a conversation after a break, this plugin lets the model know how much time has passed. By default, a gap of **10 minutes or more** adds one line to the first model request with the local date, time to the minute, time zone, day of the week, and approximate length of the gap.

## How AIgirl measures the gap

The host compares the arrival time of your first message in the current turn with the timestamp of the previous published message. It skips the time note at the start of a conversation, when the previous timestamp is missing, or when the clock has moved backwards.

To change the threshold, edit `minimum_gap_minutes` in [config.toml](../../../plugins/real_time/config.toml) and restart the host. Set it to `0` to include any known, nonnegative gap.

Time in the queue, the wait for consecutive messages, and model latency do not count toward the gap. Messages that arrive together before the first request share a single note. Later steps in that reply retain the original note.

The plugin makes no extra model calls. The note counts toward input tokens whenever included. Only the messages you exchange appear on the timeline.

## Placement in a preset

The default layout puts the note immediately before your current input. In **Presets (预设)**, an enabled **Before sending (发送前材料)** slot collects the note automatically. You can also add **Real time (现实时间)** as a separate source, move it, or turn it off.

The preview treats the time you open it as the sending time. If the gap is too short, a separately placed source may show **No content this turn (本轮无材料)**. Local time and message timestamps remain available to preset templates. Presets use editable template entries for time and message intervals and evaluate time macros inside the Presets plugin.
