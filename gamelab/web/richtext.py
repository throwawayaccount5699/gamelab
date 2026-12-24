"""The client's rich text to safe HTML (WEB-2 step 6).

Why: skill and keyword texts carry the client's TextMeshPro-style tags (`<style=highlight>`, `<link=KEY>`, `<sprite ...>`,
`<color=#hex>`, `<u>`), which the site must show as plain, safe HTML. Only a handful of tags are kept (WEB-4 step 5 adds the lore
texts' `style` values, `player_name`, `b`, `s`, and shown-as-inner-text `align`, `quality_N`, `shk`, `hpy`, `sad`,
`climate`); every other tag, `male` and `female` included (the build resolves those first), is
dropped and counted, and no attribute value from the input reaches the output except a link KEY that matches
`^[A-Za-z0-9_]+$` and is in the glossary. The tag set is the one MEASURED in the pack's texts.

Pure: no lupa, no database.
"""
import html
import re

_TOKEN = re.compile(r"<[^<>]*>")
_KEY = re.compile(r"[A-Za-z0-9_]+")
_HEX = re.compile(r"#(?:[0-9A-Fa-f]{6}|[0-9A-Fa-f]{8})")
_QUALITY = re.compile(r"quality_[0-9]+")
# `style` values the lore texts hold (WEB-4 step 5): the value may be quoted or bare; a digit after "highlight" is
# the same look. The mapped class is ours; the value itself never reaches the output.
_STYLE = {"highlight": "hl", "stress": "st", "highlight_dark": "hl dk"}
# Effect tags: the client animates the text; the site shows the inner text only.
_EFFECT = frozenset(("shk", "hpy", "sad", "climate"))
# Shown in place of the player's name (the client fills it in at run time).
PLAYER_NAME = "Traveler"


def _text(s):
    return html.escape(s, quote=True).replace("\r\n", "<br>").replace("\n", "<br>")


def to_html(text, glossary):
    """Return `(html, stats)`; stats = {"unknown": {tag name: n}, "unknown_link": n, "bare_sprite": n}."""
    stats = {"unknown": {}, "unknown_link": 0, "bare_sprite": 0}
    if not text:
        return "", stats
    out = []
    stack = []  # [tag name, closing html, has_text]

    def unknown(name):
        stats["unknown"][name] = stats["unknown"].get(name, 0) + 1

    def close_to(index):
        while len(stack) > index:
            name, close, has_text = stack.pop()
            if name == "link" and close and not has_text:
                out.append(html.escape(stack_label.pop(), quote=True))
            out.append(close)

    stack_label = []  # glossary labels of open anchors, innermost last
    pos = 0
    for m in _TOKEN.finditer(text):
        if m.start() > pos:
            chunk = text[pos:m.start()]
            out.append(_text(chunk))
            for f in stack:
                f[2] = True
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
            style = _STYLE.get(re.sub(r"^(highlight)[0-9]+$", r"\1", v))
        if style is not None:
            out.append('<b class="%s">' % style)
            stack.append(["style", "</b>", False])
        elif name == "b" and body == "b":
            out.append("<b>")
            stack.append(["b", "</b>", False])
        elif name == "player_name":
            out.append('<span class="ours">%s</span>' % PLAYER_NAME)
            for f in stack:
                f[2] = True
        elif name == "s" and body == "s":
            out.append("<s>")
            stack.append(["s", "</s>", False])
        elif name == "align" or name in _EFFECT or _QUALITY.fullmatch(name):
            pass
        elif name == "u" and body == "u":
            pass
        elif name == "link":
            if value is not None and _KEY.fullmatch(value) and value in glossary:
                out.append('<a class="kw" href="/glossary#k-%s">' % value)
                stack.append(["link", "</a>", False])
                stack_label.append(glossary[value])
            else:
                stats["unknown_link"] += 1
                stack.append(["link", "", False])
        elif name == "sprite":
            if not any(f[0] == "link" for f in stack):
                stats["bare_sprite"] += 1
        elif name == "color" and value is not None and _HEX.fullmatch(value):
            out.append('<span class="enh">')
            stack.append(["color", "</span>", False])
        else:
            unknown(name)
    if pos < len(text):
        out.append(_text(text[pos:]))
        for f in stack:
            f[2] = True
    close_to(0)
    return "".join(out), stats
