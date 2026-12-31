"""The client's rich text to nodes that hold no markup (WEB-2 step 6).

Why: skill and keyword texts carry the client's TextMeshPro-style tags (`<style=highlight>`, `<link=KEY>`, `<sprite ...>`,
`<color=#hex>`, `<u>`), which the site must show safely. Only a handful of tags are kept (WEB-4 step 5 adds the lore
texts' `style` values, `player_name`, `b`, `s`, and shown-as-inner-text `align`, `quality_N`, `shk`, `hpy`, `sad`,
`climate`); every other tag, `male` and `female` included (the build resolves those first), is
dropped and counted, and no attribute value from the input reaches the output except a link KEY that matches
`^[A-Za-z0-9_]+$` and is in the glossary. The tag set is the one MEASURED in the pack's texts.

`to_nodes` reads the text; its nodes are the `rich` type of a React page (webui/src/shape.mjs), drawn by webui/src/parts/Rich.jsx, whose KINDS
names the kinds.

Pure: no lupa, no database.
"""
import re

_TOKEN = re.compile(r"<[^<>]*>")
_KEY = re.compile(r"[A-Za-z0-9_]+")
_HEX = re.compile(r"#(?:[0-9A-Fa-f]{6}|[0-9A-Fa-f]{8})")
_QUALITY = re.compile(r"quality_[0-9]+")
# `style` values the lore texts hold (WEB-4 step 5): the value may be quoted or bare; a digit after "highlight" is
# the same look. The kinds below are ours; the value itself never reaches the output.
_STYLE = ("highlight", "stress", "highlight_dark")
# Effect tags: the client animates the text; the site shows the inner text only.
_EFFECT = frozenset(("shk", "hpy", "sad", "climate"))
# Shown in place of the player's name (the client fills it in at run time).
PLAYER_NAME = "Traveler"


def to_text(nodes):
    """The words of the nodes, without their marks."""
    return "".join(n if isinstance(n, str) else to_text(n["nodes"]) for n in nodes)


def to_nodes(text, glossary):
    """Return `(nodes, stats)`: a node is a string, whose line ends are "\\n", or {"kind", "nodes"} with a kind of Rich.jsx or `link`,
    which has its `key`; stats = {"unknown": {tag name: n}, "unknown_link": n, "bare_sprite": n}."""
    stats = {"unknown": {}, "unknown_link": 0, "bare_sprite": 0}
    root = []
    stack = []  # [tag name, the list its content goes to, has_text, the label of a link that shows no text]

    def say(piece):
        (stack[-1][1] if stack else root).append(piece)
        for f in stack:
            f[2] = True

    def opened(tag, kind, label=None, **more):
        node = {"kind": kind, **more, "nodes": []}
        (stack[-1][1] if stack else root).append(node)
        stack.append([tag, node["nodes"], False, label])

    def close_to(index):
        while len(stack) > index:
            _, nodes, has_text, label = stack.pop()
            if label and not has_text:
                nodes.append(label)

    text = text or ""
    pos = 0
    for m in _TOKEN.finditer(text):
        if m.start() > pos:
            say(text[pos:m.start()].replace("\r\n", "\n"))
        pos = m.end()
        body = m.group(0)[1:-1]
        if body.startswith("/"):
            name = body[1:]
            for i in range(len(stack) - 1, -1, -1):
                if stack[i][0] == name:
                    close_to(i)
                    break
            continue
        name = re.match(r"[^\s=]*", body).group(0)
        value = body[len(name) + 1:] if body[len(name):len(name) + 1] == "=" else None
        style = None
        if name == "style" and value is not None:
            v = value[1:-1] if len(value) >= 2 and value[0] == value[-1] == '"' else value
            style = re.sub(r"^(highlight)[0-9]+$", r"\1", v)
        if style in _STYLE:
            opened("style", style)
        elif name == "b" and body == "b":
            opened("b", "bold")
        elif name == "player_name":
            say({"kind": "player", "nodes": [PLAYER_NAME]})
        elif name == "s" and body == "s":
            opened("s", "struck")
        elif name == "align" or name in _EFFECT or _QUALITY.fullmatch(name):
            pass
        elif name == "u" and body == "u":
            pass
        elif name == "link":
            if value is not None and _KEY.fullmatch(value) and value in glossary:
                opened("link", "link", glossary[value], key=value)
            else:
                stats["unknown_link"] += 1
                stack.append(["link", stack[-1][1] if stack else root, False, None])  # its text stays, without a link
        elif name == "sprite":
            if not any(f[0] == "link" for f in stack):
                stats["bare_sprite"] += 1
        elif name == "color" and value is not None and _HEX.fullmatch(value):
            opened("color", "enhanced")
        else:
            stats["unknown"][name] = stats["unknown"].get(name, 0) + 1
    if pos < len(text):
        say(text[pos:].replace("\r\n", "\n"))
    close_to(0)
    return root, stats
