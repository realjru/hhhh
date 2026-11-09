"""Deterministic, model-free readability layer for captured sessions.

Every captured task gets a short name, a goal line and one-line trace nodes even
when no AI checkpoint ever runs. These values are only written over earlier
heuristic output; AI and human edits always win.
"""

import re
import unicodedata

# Host-generated requests that are not a person's task. Matching is limited to
# fixed boilerplate that hosts prepend; ordinary user prose is never hidden.
AUTOMATED_MARKERS = (
    re.compile(r"^\s*This is an app-generated request", re.I),
    re.compile(r"The user did not write this message", re.I),
    re.compile(r"^\s*#\s*Overview\s+Generate \d+ to \d+ (?:hyper)?personalized suggestions", re.I),
    re.compile(r"hyperpersonalized suggestions for what this user can do", re.I),
    # Codex's internal safety review of its own ambient suggestions.
    re.compile(r"upholding safety and compliance standards for Codex ambient suggestions", re.I),
    re.compile(r"^\s*<task-trace-internal>", re.I),
    # Title generators run by agent apps through the harness.
    re.compile(r"^\s*Your task is to generate a (?:very )?short title for a conversation", re.I),
)
_AMBIENT_BLOCK = re.compile(
    r"<(?P<tag>[a-z][a-z0-9_-]*(?:context|instructions|state|reminder))\b[^>]*>.*?</(?P=tag)>",
    re.I | re.S)
_REQUEST_HEADER = re.compile(r"^#{1,4}\s*My request[^\n]*:\s*$", re.I | re.M)
_FILES_SECTION = re.compile(r"^#\s*Files mentioned by the user:.*?(?=^#{1,2}\s|\Z)", re.I | re.M | re.S)
_SLASH_COMMAND = re.compile(r"^/[a-z][\w-]*\s+", re.I)
_TAG = re.compile(r"</?[a-z][a-z0-9_-]*(?:\s[^>]*)?/?>", re.I)
_CODE_FENCE = re.compile(r"```.*?(?:```|\Z)", re.S)
_DIRECTIVE = re.compile(r"::[a-z][\w-]*\{[^}]*\}", re.I)
_IMAGE = re.compile(r"!\[[^\]]*\]\([^)]*\)")
_LINK = re.compile(r"\[([^\]]+)\]\([^)]*\)")
_BARE_URL = re.compile(r"\(?https?://\S+\)?")
# Underscore emphasis only at word boundaries, so identifiers like add_note survive.
_EMPHASIS = re.compile(r"(\*\*|\*|~~)(?=\S)(.+?)(?<=\S)\1|(?<![\w])(__|_)(?=\S)(.+?)(?<=\S)\3(?![\w])")
_LINE_MARKER = re.compile(r"^\s*(?:#{1,6}\s+|>\s*|[-*+•]\s+|\d{1,3}[.)、]\s+|[-*_]{3,}\s*$)")
_SENTENCE_END = re.compile(r"(?<=[。！？!?；;])|(?<=\.)\s+(?=[A-Z0-9])")
_GENERIC_PROMPTS = {
    "继续", "继续吧", "接着", "好", "好的", "可以", "行", "嗯", "是", "对", "ok", "okay", "yes",
    "go", "go on", "continue", "next", "开始", "执行", "照做", "确认", "同意", "谢谢", "thanks",
}
_POLITE_PREFIX = re.compile(
    r"^(?:请你?|麻烦你?|帮我|帮忙|你来|你帮我|我想要?|我需要|我希望|我计划|我打算|我要|能不能|能否|可以帮我|可不可以|"
    r"please\s+|can you\s+|could you\s+|help me\s+|i want to\s+|i need to\s+|i'd like to\s+)+", re.I)
# Fallback name when nothing better is known. Never stored as an AI title.
UNTITLED = "新会话"


def is_automated(prompt):
    return isinstance(prompt, str) and any(pattern.search(prompt[:2000]) for pattern in AUTOMATED_MARKERS)


def clean_prompt(text):
    """Return what the person asked, without host-supplied ambient blocks."""
    if not isinstance(text, str):
        return ""
    value = _AMBIENT_BLOCK.sub("\n", text)
    headers = list(_REQUEST_HEADER.finditer(value))
    if headers:
        value = value[headers[-1].end():]
    value = _FILES_SECTION.sub("\n", value)
    value = _TAG.sub(" ", value).strip()
    value = _SLASH_COMMAND.sub("", value)
    return re.sub(r"[ \t]+", " ", re.sub(r"\n{3,}", "\n\n", value)).strip()


def _plain_line(line):
    line = _DIRECTIVE.sub("", line)
    line = _IMAGE.sub("", line)
    line = _LINK.sub(r"\1", line)
    line = _BARE_URL.sub("", line)
    line = line.replace("`", "")
    for _ in range(2):
        line = _EMPHASIS.sub(lambda m: m.group(2) if m.group(2) is not None else m.group(4), line)
    line = _LINE_MARKER.sub("", line)
    line = _TAG.sub("", line)
    return re.sub(r"\s+", " ", line).strip()


def plain_lines(text):
    """Markdown reply → readable prose lines (tables, code and rules dropped)."""
    if not isinstance(text, str):
        return []
    text = _CODE_FENCE.sub("\n", text)
    result = []
    for raw in text.splitlines():
        stripped = raw.strip()
        if not stripped or stripped.startswith("|") or re.fullmatch(r"[-=*_|: ]{3,}", stripped):
            continue
        line = _plain_line(stripped)
        if line and re.search(r"[\w一-鿿]", line):
            result.append(line)
    return result


def width(text):
    return sum(2 if unicodedata.east_asian_width(ch) in ("W", "F") else 1 for ch in text)


def clip(text, limit):
    """Clip by display width (CJK counts double) and mark the cut."""
    text = text.strip()
    if width(text) <= limit:
        return text
    used, out = 0, []
    for ch in text:
        used += 2 if unicodedata.east_asian_width(ch) in ("W", "F") else 1
        if used > limit - 1:
            break
        out.append(ch)
    return "".join(out).rstrip(" ，,、:：;；-—") + "…"


def _blocks(text):
    """Prose paragraphs and list items in order; headings only as a fallback."""
    if not isinstance(text, str):
        return [], []
    text = _CODE_FENCE.sub("\n\n", text)
    blocks, headings, current = [], [], []
    for raw in text.splitlines() + [""]:
        stripped = raw.strip()
        is_list = bool(re.match(r"^(?:[-*+•]|\d{1,3}[.)、])\s+", stripped))
        if (not stripped or stripped.startswith("|") or stripped.startswith("#") or is_list
                or re.fullmatch(r"[-=*_|: ]{3,}", stripped)):
            if current:
                blocks.append(" ".join(current))
                current = []
            line = _plain_line(stripped) if stripped and not stripped.startswith("|") else ""
            if line and re.search(r"[\w一-鿿]", line):
                (headings if stripped.startswith("#") else blocks).append(line)
            continue
        line = _plain_line(stripped)
        if line and re.search(r"[\w一-鿿]", line):
            current.append(line)
    return blocks, headings


def brief(text, limit=110):
    """The opening paragraph of a reply, as one plain line."""
    blocks, headings = _blocks(text)
    blocks = blocks or headings
    result = ""
    for block in blocks[:3]:
        for sentence in (part.strip() for part in _SENTENCE_END.split(block)):
            if not sentence:
                continue
            joined = result + ("" if not result or re.search(r"[一-鿿。！？；：，]$", result) else " ") + sentence
            if result and width(joined) > limit:
                return clip(result, limit)
            result = joined
        # A short lead such as "测完了。" needs the following conclusion.
        if width(result) >= 16:
            break
    # A lead-in such as "再粘贴：" introduces content the line cannot show.
    return clip(re.sub(r"[：:]$", "。", result.strip()), limit)


def _meaningful(prompt):
    value = re.sub(r"[\s。！？!?.,，~～]+$", "", clean_prompt(prompt)).strip().lower()
    return bool(value) and value not in _GENERIC_PROMPTS and width(value) > 2


def title_from_prompt(prompt, limit=36):
    lines = plain_lines(clean_prompt(prompt))
    if not lines:
        return ""
    first = lines[0]
    first = _POLITE_PREFIX.sub("", first).strip() or first
    first = re.split(r"(?<=[。！？!?])", first)[0]
    # Prefer the leading clause when the whole request is long.
    if width(first) > limit:
        clause = re.split(r"[，,；;：:]", first)[0].strip()
        if width(clause) >= 8:
            first = clause
    first = re.sub(r"[\s。！？!?.,，；;：:]+$", "", first)
    if first and first[0].isascii():
        first = first[0].upper() + first[1:]
    return clip(first, limit)


def auto_title(prompts, session_title=None, cwd=None):
    """Best non-AI name: host session title, first real request, then folder."""
    if isinstance(session_title, str) and not is_automated(session_title):
        named = _plain_line(session_title)
        if named and re.search(r"[\w\u4e00-\u9fff]", named):
            return clip(named, 40)
    for prompt in prompts:
        if _meaningful(prompt) and not is_automated(prompt):
            title = title_from_prompt(prompt)
            if title:
                return title
    if isinstance(cwd, str) and cwd.strip("/"):
        import os
        if os.path.normpath(cwd) == os.path.normpath(os.path.expanduser("~")):
            return UNTITLED
        return clip(cwd.rstrip("/").rsplit("/", 1)[-1] + " 中的会话", 36)
    return UNTITLED


def auto_summary(prompts, limit=600):
    for prompt in prompts:
        if _meaningful(prompt) and not is_automated(prompt):
            return clip(" ".join(plain_lines(clean_prompt(prompt))[:3]), limit)
    return ""


def node_summary(prompt, response, state):
    """One line per round: its outcome, or what is being worked on."""
    request = brief(clean_prompt(prompt), 72) if prompt else ""
    if state == "failed":
        return clip("出错：" + (brief(response, 90) or request or "本轮未完成"), 110)
    if state == "interrupted":
        return clip("已中断" + ("：" + request if request else ""), 110)
    # Until an AI describes the turn: what was asked, cut to one line; the reply only when nothing was asked.
    if request:
        return clip(request, 60)
    outcome = brief(response, 60) if response else ""
    if outcome:
        return outcome
    if state == "waiting":
        return "等待授权"
    if state == "abandoned":
        return "仅记录到工具调用"
    return clip("进行中" + ("：" + request if request else ""), 110)
