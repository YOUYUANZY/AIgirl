"""按当前模型窗口规划实际请求，同时保留工具调用、回执及其来源。"""

from collections import defaultdict
from collections.abc import Callable
from dataclasses import dataclass, field

from langchain_core.messages import HumanMessage, SystemMessage

from .errors import HostError
from .models import public_history
from .prompt_tags import block
from .store import encode
from .tokenization import local_tokenizer


def estimate(value):
    # 离线估算可用于不同供应商的模型，API 实际用量由账本记录。
    return len(local_tokenizer().encode_ordinary(value))


MESSAGE_OVERHEAD = 4


def message_cost(message):
    # 原生续步块已含正文、思考与工具参数，只估算线上实际回传的一份。
    for key in ("anthropic_blocks", "gemini_parts", "responses_items"):
        if blocks := message.additional_kwargs.get(key):
            return MESSAGE_OVERHEAD + estimate(encode(blocks))
    fields = [message.content, message.name, getattr(message, "tool_calls", None),
              getattr(message, "tool_call_id", None), message.additional_kwargs]
    return MESSAGE_OVERHEAD + sum(estimate(item if isinstance(item, str) else encode(item)) for item in fields if item)


@dataclass(frozen=True)
class QuoteTarget:
    id: str
    role: str
    text: str


class AmbiguousQuote(HostError):
    def __init__(self, group, count):
        super().__init__("quote_target_ambiguous", "命中多条消息。按这些匹配项在本步的出现顺序（从 1 起）选序号，或用更长的原文片段。", 422)
        self.choices = {"count": count, "first": f"pick:{group}:1", "last": f"pick:{group}:{count}"}


@dataclass(frozen=True)
class MaterialProjector:
    source: str
    title: str
    project: Callable


@dataclass
class RequestWindow:
    limit: int | None
    output: int | None
    tool_tokens: int
    origins: dict
    turns: dict
    project: Callable | None
    sources: dict
    material_projects: tuple[MaterialProjector, ...] = ()
    history_costs: dict = field(default_factory=dict)
    offer_quotes: bool = False
    public_history: bool = False
    quote_notes: dict = field(default_factory=dict)
    delivery_ids: set[str] = field(default_factory=set)
    delivery_note: SystemMessage | None = None
    quote_sources: dict[str, tuple[QuoteTarget, ...]] = field(default_factory=dict)
    visible_targets: dict[str, QuoteTarget] = field(default_factory=dict)
    history_ranges: list[dict] = field(default_factory=list)
    current_input: str | None = None
    offered_ids: set[str] = field(default_factory=set)
    event_protocol: str | None = None
    event_followup: tuple[SystemMessage, int] | None = None

    match_groups: dict[str, tuple[str, ...]] = field(default_factory=dict)

    def attach_quotes(self, message, quotes, *, separate=False):
        if (self.public_history and message.type == "ai" and not message.tool_calls
                and not message.invalid_tool_calls and "reasoning_content" not in message.additional_kwargs):
            return HumanMessage(id=message.id, content=public_history(message.content, **({"quote": quotes} if quotes else {})))
        if not quotes:
            return message
        excerpt = "引用：" + encode(quotes)
        if separate or message.type == "system":
            # Keep quoted user content outside system instructions and provider-specific tool replay.
            note = HumanMessage(content=excerpt)
            self.quote_notes[message.id] = (note, message_cost(note))
            return message
        return message.model_copy(update={"content": excerpt + "\n\n" + message.text})

    def resolve_quote(self, selector):
        if selector == "current" and self.current_input in self.visible_targets:
            return self.current_input
        if selector.startswith("pick:"):
            fields = selector.split(":")
            matches = self.match_groups.get(fields[1], ()) if len(fields) == 3 else ()
            if matches and fields[2].isascii() and fields[2].isdecimal() and len(fields[2]) <= len(str(len(matches))):
                index = int(fields[2])
                if 1 <= index <= len(matches) and matches[index - 1] in self.visible_targets:
                    return matches[index - 1]
        if selector.startswith("id:"):
            key = selector[3:]
            if key in self.offered_ids and key in self.visible_targets:
                return key
        if selector.startswith("text:") and (fragment := selector[5:]).strip():
            matches = [item for item in self.visible_targets.values() if fragment in item.text]
            if len(matches) == 1:
                return matches[0].id
            if matches:
                ids = tuple(item.id for item in matches)
                group = next((key for key, members in self.match_groups.items() if members == ids), None)
                if group is None:
                    group = str(len(self.match_groups) + 1)
                    self.match_groups[group] = ids
                raise AmbiguousQuote(group, len(ids))
        raise HostError("quote_target_unavailable", "本步没有匹配的可引用消息", 422)

    @classmethod
    def create(cls, limits, override, schemas, history, origins, project, current_time, *,
               trigger="normal", material_projects=()):
        known = [v for v in (limits["context_window_tokens"], override) if v is not None]
        turns, sources = {}, {}
        group, previous, previous_event = 0, None, None
        for row in history:
            ref = "history:" + row["id"]
            event = row["operation"] if row.get("event_turn") else None
            if row["role"] == "user" or (event and event != previous_event):
                group += 1
            previous_event = event
            turns[ref] = group
            if project or material_projects:
                sources[ref] = {"role": row["role"], "created_at": row["created_at"], "previous_at": previous}
            previous = row["created_at"]
        if project and trigger == "normal":
            sources["input"] = {"role": "user", "created_at": current_time, "previous_at": previous}
        return cls(min(known) if known else None, limits["max_output_tokens"],
                   estimate(encode(schemas)) if schemas else 0, origins, turns, project, sources, material_projects)

    def project_window(self, kept):
        placements, boundaries = [], {}
        for index, msg in kept:
            if msg.type == "tool" and placements and placements[-1]["kind"] == "tool_group":
                place = placements[-1]
                boundaries[place["id"]]["after"] = index
                for ref in self.origins.get(msg.id, ()):
                    if ref not in place["source_refs"]:
                        place["source_refs"].append(ref)
                continue
            kind = "tool_group" if getattr(msg, "tool_calls", None) or getattr(msg, "invalid_tool_calls", None) else msg.type
            key = str(index)
            placements.append({"id": key, "kind": kind, "source_refs": list(self.origins.get(msg.id, ()))})
            boundaries[key] = {"before": index, "after": index}
        result, historical = defaultdict(list), {}

        def add_notes(notes, provider=None):
            if not isinstance(notes, (list, tuple)):
                raise ValueError("投影须返回标注列表")
            for note in notes:
                target, side, body = note["target"], note["side"], note["text"]
                if provider is not None and target not in historical:
                    raise ValueError("材料只能标注可见历史")
                index = boundaries[target][side]
                title = provider.title if provider is not None else note["entry_id"]
                if not isinstance(title, str) or not title or not isinstance(body, str):
                    raise ValueError("标注须有来源条目及正文")
                if body.strip():
                    text = block("annotation", body, title=title)
                    result[index, side].append((SystemMessage(content=text), title, provider.source if provider else None))

        try:
            if self.material_projects:
                # 每次预算裁剪后重建可见历史。合并的工具调用和回执只占一个位置。
                visible = {}
                previous = None
                for place in placements:
                    refs = [ref for ref in place["source_refs"] if ref in self.turns]
                    if not refs:
                        continue
                    historical[place["id"]] = {**place, "source_refs": refs}
                    for ref in refs:
                        if ref not in visible:
                            visible[ref] = {**self.sources[ref], "previous_at": previous}
                            previous = visible[ref]["created_at"]
                if historical:
                    for provider in self.material_projects:
                        step = {"sources": {key: dict(value) for key, value in visible.items()}}
                        places = [{**p, "source_refs": list(p["source_refs"])} for p in historical.values()]
                        add_notes(provider.project(step, places), provider)
            if self.project:
                add_notes(self.project({"sources": {k: dict(v) for k, v in self.sources.items()}}, placements))
            return result
        except HostError:
            raise
        except Exception as error:
            raise HostError("turn_projection_invalid", "编排返回的标注位置、来源或正文无效", 422) from error

    def fit(self, messages, system=None, *, suffix=(), after_contact=False):
        groups, costs = {}, defaultdict(int)
        tool_tokens = self.tool_tokens
        if after_contact and self.event_followup:
            instruction, tool_tokens = self.event_followup
            messages = [instruction if m.id == instruction.id else m for m in messages]
        total = 3 + tool_tokens + (message_cost(system) if system is not None else 0)
        total += sum(message_cost(message) for message in suffix)
        for index, msg in enumerate(messages):
            refs = self.origins.get(msg.id, ())
            if refs and all(ref in self.turns for ref in refs):
                group = min(self.turns[ref] for ref in refs)
                groups[index] = group
                if msg.id not in self.history_costs:
                    self.history_costs[msg.id] = message_cost(msg)
                cost = self.history_costs[msg.id]
                costs[group] += cost
            else:
                cost = message_cost(msg)
            note = self.quote_notes.get(msg.id)
            if note is not None:
                cost += note[1]
                if index in groups:
                    costs[groups[index]] += note[1]
            total += cost
        budget = self.limit - (self.output or 0) if self.limit is not None else None
        removable = iter(sorted(costs))
        removed = set()
        while budget is not None and total > budget:
            oldest = next(removable, None)
            if oldest is None:
                break
            removed.add(oldest)
            total -= costs[oldest]
        while True:
            kept = [(i, msg) for i, msg in enumerate(messages) if groups.get(i) not in removed]
            notes = self.project_window(kept) if self.project or self.material_projects else {}
            if self.delivery_note is not None:
                # 发送记录属于整次回复，放在这轮剩下的第一条之前，避免隔开连发正文。
                anchor = next((i for i, msg in kept if msg.id in self.delivery_ids), None)
                if anchor is not None:
                    notes.setdefault((anchor, "before"), []).append((self.delivery_note, "宿主发送记录", None))
            extra = sum(message_cost(note) for entries in notes.values() for note, _, _ in entries)
            if budget is None or total + extra <= budget:
                break
            oldest = next(removable, None)
            if oldest is None:
                break
            removed.add(oldest)
            total -= costs[oldest]

        output, refs, notices = [], set(), {}
        self.visible_targets.clear()
        self.history_ranges.clear()
        offset = int(system is not None)
        for index, msg in kept:
            start = offset + len(output)
            before, after = (notes.get((index, side), ()) for side in ("before", "after"))
            output.extend(note for note, _, _ in before)
            annotation = self.quote_notes.get(msg.id)
            if annotation is not None:
                note, _ = annotation
                output.append(note)
                before = [*before, (note, "消息引用", None)]
            for target in self.quote_sources.get(msg.id, ()):
                self.visible_targets.setdefault(target.id, target)
            output.append(msg)
            output.extend(note for note, _, _ in after)
            if index in groups:
                count = len(output) + offset - start
                if self.history_ranges and start == self.history_ranges[-1]["start"] + self.history_ranges[-1]["count"]:
                    self.history_ranges[-1]["count"] += count
                else:
                    self.history_ranges.append({"start": start, "count": count})
            if before or after:
                notices[msg.id] = {side: [(note.content, title, "user" if isinstance(note, HumanMessage) else "system", source)
                                          for note, title, source in items]
                                   for side,items in (("before",before),("after",after))}
            refs.update(ref for ref in self.origins.get(msg.id, ()) if ref in self.turns)
        report = {"window_tokens": self.limit, "reserved_output_tokens": self.output,
                  "estimated_input_tokens": total + extra, "estimated_tool_tokens": tool_tokens,
                  "over_by": max(0, total + extra - budget) if budget is not None else None}
        output.extend(suffix)
        # Claude 和 Gemini 把系统消息抽出对话数组，仅剩系统说明时不能派发。Responses 会保留原位。
        if self.event_protocol and not any(isinstance(msg, HumanMessage) and msg.content for msg in output):
            raise HostError("event_history_required",
                            f"{self.event_protocol} 当前窗口缺少可用对话，无法发起事件回合。请保留历史或更换模型。", 409)
        return output, refs, notices, report
