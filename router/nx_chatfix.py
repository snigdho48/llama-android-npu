"""nx_chatfix: adapt OpenAI-style chat requests for models with strict chat templates.

Strategy (used by ai-router.py for /v1/chat/completions):
  * pass-through first: forward the request unchanged (tolerant models keep native
    tool calling, prefill, multimodal parts, etc.);
  * if llama.cpp answers HTTP 400 with a chat-template / Jinja / parser error,
    retry with a "strict" normalized body (system messages merged to the top,
    content parts flattened, tool calls/results turned into text, consecutive
    same-role turns merged, strict user/assistant alternation);
  * if that still fails with a template error, retry "strict-notools": same, but
    the tools/tool_choice fields are removed and the tool list is described in
    the system message.
The mode that worked is cached per model so later requests go straight to it.
Only counts are logged, never message contents.
"""
import copy
import json
import threading

MODES = ("passthrough", "strict", "strict-notools")

_cache = {}
_cache_lock = threading.Lock()

_TEMPLATE_MARKERS = (
    "template", "jinja", "parser", "alternate", "roles must",
    "only user and assistant", "conversation roles", "system message",
    "raise_exception", "chat format",
)


def get_mode(model):
    with _cache_lock:
        return _cache.get(model)


def set_mode(model, mode):
    if mode not in MODES:
        return
    with _cache_lock:
        _cache[model] = mode


def clear_cache():
    with _cache_lock:
        _cache.clear()


def plan(model):
    """Ordered list of modes to try for this model."""
    cached = get_mode(model)
    if cached == "strict":
        return ["strict", "strict-notools"]
    if cached == "strict-notools":
        return ["strict-notools", "strict"]
    return ["passthrough", "strict", "strict-notools"]


def is_template_error(status, body):
    if status != 400:
        return False
    try:
        text = body.decode("utf-8", errors="ignore") if isinstance(body, (bytes, bytearray)) else str(body or "")
    except Exception:
        return False
    low = text.lower()
    return any(m in low for m in _TEMPLATE_MARKERS)


def applicable(path, req):
    return (path == "/v1/chat/completions" and isinstance(req, dict)
            and isinstance(req.get("messages"), list) and len(req.get("messages")) > 0)


# ---------------------------------------------------------------- helpers
def _part_text(part):
    if isinstance(part, str):
        return part, False
    if isinstance(part, dict):
        t = part.get("type")
        if t in (None, "text", "input_text", "output_text") and isinstance(part.get("text"), str):
            return part["text"], False
        if t in ("image_url", "image", "input_image", "input_audio", "audio", "file", "video", "input_file") \
                or "image_url" in part:
            return None, True
        if isinstance(part.get("text"), str):
            return part["text"], False
    return None, False


def _is_image_part(part):
    if isinstance(part, dict):
        t = part.get("type")
        return t in ("image_url", "image", "input_image") or "image_url" in part
    return False


def flatten_content(content, vision, stats):
    """Return content as a string (text-only) or, for vision models, a list keeping image parts."""
    if content is None:
        return ""
    if isinstance(content, str):
        return content
    if isinstance(content, dict):
        content = [content]
    if not isinstance(content, list):
        return str(content)
    texts = []
    images = []
    for part in content:
        txt, media = _part_text(part)
        if media:
            if vision and _is_image_part(part):
                images.append(part)
            else:
                texts.append("[image omitted]" if _is_image_part(part) else "[attachment omitted]")
                stats["media_dropped"] = stats.get("media_dropped", 0) + 1
        elif txt is not None:
            texts.append(txt)
    joined = "\n".join(t for t in texts if t is not None)
    if images:
        out = []
        if joined:
            out.append({"type": "text", "text": joined})
        out.extend(images)
        return out
    if isinstance(content, list):
        stats["arrays_flattened"] = stats.get("arrays_flattened", 0) + 1
    return joined


def _as_text(content):
    if isinstance(content, list):
        return "\n".join(p.get("text", "") if isinstance(p, dict) else str(p)
                         for p in content if not _is_image_part(p))
    return content if isinstance(content, str) else ("" if content is None else str(content))


def _join(a, b):
    """Join two contents with a blank line (lists kept for vision)."""
    if isinstance(a, list) or isinstance(b, list):
        la = a if isinstance(a, list) else ([{"type": "text", "text": a}] if a else [])
        lb = b if isinstance(b, list) else ([{"type": "text", "text": b}] if b else [])
        return list(la) + list(lb)
    a = a or ""
    b = b or ""
    if not a.strip():
        return b
    if not b.strip():
        return a
    return a + "\n\n" + b


def _empty(content):
    if content is None:
        return True
    if isinstance(content, str):
        return content.strip() == ""
    if isinstance(content, list):
        return len(content) == 0
    return False


def _describe_tool_calls(tool_calls):
    calls = []
    for tc in tool_calls or []:
        if not isinstance(tc, dict):
            continue
        fn = tc.get("function") if isinstance(tc.get("function"), dict) else {}
        args = fn.get("arguments", tc.get("arguments"))
        if isinstance(args, str):
            try:
                args = json.loads(args)
            except Exception:
                pass
        item = {"name": fn.get("name", tc.get("name")), "arguments": args}
        if tc.get("id"):
            item["id"] = tc.get("id")
        calls.append(item)
    return "Tool call: " + json.dumps(calls, ensure_ascii=False)


def _describe_tools(tools):
    lines = []
    for t in tools or []:
        if not isinstance(t, dict):
            continue
        fn = t.get("function") if isinstance(t.get("function"), dict) else t
        name = fn.get("name")
        if not name:
            continue
        desc = (fn.get("description") or "").strip()
        params = fn.get("parameters")
        line = "- %s" % name
        if desc:
            line += ": " + desc
        if params:
            try:
                line += " Parameters: " + json.dumps(params, ensure_ascii=False)
            except Exception:
                pass
        lines.append(line)
    if not lines:
        return ""
    return ("Available tools (described for reference):\n" + "\n".join(lines))


# ---------------------------------------------------------------- normalize
def normalize(req, mode, vision=False):
    """Return (new_req, stats). mode is 'strict' or 'strict-notools'."""
    stats = {"in": 0, "out": 0, "system_merged": 0, "tools_converted": 0, "merged_runs": 0,
             "placeholders": 0, "arrays_flattened": 0, "media_dropped": 0}
    new = copy.deepcopy(req)
    msgs = new.get("messages") or []
    stats["in"] = len(msgs)

    system_texts = []
    convo = []
    call_names = {}
    for m in msgs:
        if not isinstance(m, dict):
            continue
        role = str(m.get("role") or "user").lower()
        content = flatten_content(m.get("content"), vision, stats)
        if role in ("system", "developer"):
            stats["system_merged"] += 1
            txt = _as_text(content)
            if txt.strip():
                system_texts.append(txt)
            continue
        if role in ("tool", "function"):
            stats["tools_converted"] += 1
            label = m.get("name") or call_names.get(m.get("tool_call_id")) or m.get("tool_call_id") or "tool"
            txt = _as_text(content)
            convo.append({"role": "user", "content": "Tool result (%s):\n%s" % (label, txt if txt.strip() else "(empty)")})
            continue
        if role == "assistant":
            tcs = m.get("tool_calls")
            if not tcs and isinstance(m.get("function_call"), dict):
                tcs = [{"function": m.get("function_call")}]
            if tcs:
                stats["tools_converted"] += 1
                for tc in tcs:
                    if isinstance(tc, dict) and tc.get("id"):
                        fn = tc.get("function") if isinstance(tc.get("function"), dict) else {}
                        call_names[tc.get("id")] = fn.get("name") or tc.get("name")
                desc = _describe_tool_calls(tcs)
                content = _join(content, desc) if not _empty(content) else desc
            convo.append({"role": "assistant", "content": content})
            continue
        if role != "user":
            # unknown role: present it as user text so strict templates accept it
            convo.append({"role": "user", "content": "[%s]: %s" % (role, _as_text(content))})
            continue
        convo.append({"role": "user", "content": content})

    tools_desc = ""
    if mode == "strict-notools":
        tools_desc = _describe_tools(new.get("tools"))
        new.pop("tools", None)
        new.pop("tool_choice", None)
        new.pop("functions", None)
        new.pop("function_call", None)
        new.pop("parallel_tool_calls", None)
    if tools_desc:
        system_texts.append(tools_desc)

    # leading assistant turn(s): fold into the system text
    while convo and convo[0]["role"] == "assistant":
        lead = convo.pop(0)
        stats["placeholders"] += 1
        lt = _as_text(lead["content"])
        if lt.strip():
            system_texts.append("Assistant (earlier): " + lt)

    # merge consecutive same-role turns
    merged = []
    for m in convo:
        if merged and merged[-1]["role"] == m["role"]:
            merged[-1]["content"] = _join(merged[-1]["content"], m["content"])
            stats["merged_runs"] += 1
        else:
            merged.append(dict(m))

    # empty contents -> single space (never send empty content)
    for m in merged:
        if _empty(m["content"]):
            m["content"] = " "

    out = []
    if system_texts:
        out.append({"role": "system", "content": "\n\n".join(system_texts)})
    if not merged:
        merged = [{"role": "user", "content": "(continue)"}]
        stats["placeholders"] += 1
    out.extend(merged)
    stats["out"] = len(out)
    new["messages"] = out
    return new, stats


def summary(model, mode, stats, attempt, status=None):
    s = stats or {}
    return ("chatfix model=%s mode=%s attempt=%d status=%s msgs_in=%s msgs_out=%s system=%s tools=%s merged=%s "
            "placeholders=%s flattened=%s media_dropped=%s" % (
                model, mode, attempt, status, s.get("in", "-"), s.get("out", "-"), s.get("system_merged", "-"),
                s.get("tools_converted", "-"), s.get("merged_runs", "-"), s.get("placeholders", "-"),
                s.get("arrays_flattened", "-"), s.get("media_dropped", "-")))
