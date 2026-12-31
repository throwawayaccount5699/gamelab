"""gamelab.web.richtext on invented text. No game files."""
import html
import unittest

from gamelab.web import ui
from gamelab.web.richtext import to_nodes

# {kind: (tag, class)} as in webui/src/parts/Rich.jsx: the tests below read the nodes as the HTML that React draws of them
KINDS = {"highlight": ("b", "hl"), "stress": ("b", "st"), "highlight_dark": ("b", "hl dk"), "bold": ("b", None), "struck": ("s", None),
         "enhanced": ("span", "enh"), "player": ("span", "ours"), "muted": ("span", "muted")}


def _html(node):
    if isinstance(node, str):
        return html.escape(node, quote=True).replace("\n", "<br>")
    inner = "".join(map(_html, node["nodes"]))
    if node["kind"] == "link":
        return f'<a class="kw" href="/glossary#k-{node["key"]}">{inner}</a>'
    tag, name = KINDS[node["kind"]]
    return f'<{tag} class="{name}">{inner}</{tag}>' if name else f"<{tag}>{inner}</{tag}>"


def to_html(text, glossary):
    nodes, stats = to_nodes(text, glossary)
    return "".join(map(_html, nodes)), stats


G = {"Zap": "Zap label", "A_1": "Alpha"}


class RichText(unittest.TestCase):
    def test_escape(self):
        h, _ = to_html('a & b < c "q" \'s\'\nnext', G)
        self.assertEqual(h, "a &amp; b &lt; c &quot;q&quot; &#x27;s&#x27;<br>next")
        h, _ = to_html("x <y", G)
        self.assertEqual(h, "x &lt;y")

    def test_style_u_color(self):
        h, s = to_html("<style=highlight>hi</style> <u>u</u> <color=#A1b2C3>e</color><color=#A1b2C3FF>f</color>", G)
        self.assertEqual(h, '<b class="hl">hi</b> u <span class="enh">e</span><span class="enh">f</span>')
        self.assertEqual(s["unknown"], {})

    def test_link(self):
        h, s = to_html("<link=Zap>text</link>", G)
        self.assertEqual(h, '<a class="kw" href="/glossary#k-Zap">text</a>')
        h, s = to_html('<link=Zap><sprite name="s" index=1></link>', G)
        self.assertEqual(h, '<a class="kw" href="/glossary#k-Zap">Zap label</a>')
        self.assertEqual(s["bare_sprite"], 0)

    def test_unknown_link_keys(self):
        for key in ("Nope", "", 'Zap"', "Zap x", "zap"):
            h, s = to_html("<link=%s>in</link>" % key, G)
            self.assertEqual(h, "in", key)
            self.assertEqual(s["unknown_link"], 1, key)
        h, _ = to_html('<link="><script>in</link>', G)
        self.assertNotIn("<script", h)
        self.assertNotIn("<a", h)
        h, s = to_html("<link>in</link>", G)
        self.assertEqual((h, s["unknown_link"]), ("in", 1))

    def test_bare_sprite(self):
        h, s = to_html('a<sprite name="x">b', G)
        self.assertEqual((h, s["bare_sprite"]), ("ab", 1))

    def test_nesting(self):
        h, _ = to_html("</style>a</color><style=highlight>b<color=#FFFFFF>c", G)
        self.assertEqual(h, 'a<b class="hl">b<span class="enh">c</span></b>')
        h, _ = to_html("<style=highlight><color=#FFFFFF>x</style>y", G)
        self.assertEqual(h, '<b class="hl"><span class="enh">x</span></b>y')

    def test_unknown_and_case(self):
        h, s = to_html("<zz>x</zz><U>y</U><color=#12>z</color><color=red>w</color><style=other>v</style>", G)
        self.assertEqual(h, "xyzwv")
        self.assertEqual(s["unknown"], {"zz": 1, "U": 1, "color": 2, "style": 1})

    def test_no_attribute_leak(self):
        h, _ = to_html('<link=Zap onclick="x">t</link><a href="x">u</a>', G)
        self.assertNotIn("onclick", h)
        self.assertNotIn('href="x"', h)

    def test_empty(self):
        self.assertEqual(to_html(None, G)[0], "")
        self.assertEqual(to_html("", G)[0], "")

    def test_lore_style_values(self):
        a, sa = to_html('<style="highlight">x</style>', G)
        b, sb = to_html("<style=highlight>x</style>", G)
        self.assertEqual(a, b)
        self.assertEqual(a, '<b class="hl">x</b>')
        self.assertEqual(to_html("<style=highlight7>x</style>", G)[0], a)
        self.assertEqual(to_html('<style="stress">x</style>', G)[0], '<b class="st">x</b>')
        self.assertEqual(to_html("<style=highlight_dark>x</style>", G)[0], '<b class="hl dk">x</b>')
        self.assertEqual(sa["unknown"], {})
        self.assertEqual(sb["unknown"], {})

    def test_unknown_style_value(self):
        for v in ('"nope"', "nope", '"highlight', "highlight_", '""', "highlightx1"):
            h, s = to_html("<style=%s>x</style>" % v, G)
            self.assertEqual(h, "x", v)
            self.assertEqual(s["unknown"], {"style": 1}, v)
        h, s = to_html("<style>x</style>", G)
        self.assertEqual(s["unknown"], {"style": 1})

    def test_player_name(self):
        h, s = to_html("hi <player_name>, go</player_name>!", G)
        self.assertEqual(h, 'hi <span class="ours">Traveler</span>, go!')
        self.assertEqual(s["unknown"], {})
        self.assertEqual(to_html("</player_name>x", G)[0], "x")

    def test_inner_text_tags(self):
        h, s = to_html('<s>a</s><align="left">b</align><quality_6>c</quality_6><shk>d</shk><hpy>e</hpy>'
                       "<sad>f</sad><climate>g</climate>", G)
        self.assertEqual(h, "<s>a</s>bcdefg")
        self.assertEqual(s["unknown"], {})

    def test_nesting_and_unbalanced(self):
        h, _ = to_html('<style="stress"><shk>a<s>b</style>c</s>', G)
        self.assertEqual(h, '<b class="st">a<s>b</s></b>c')
        h, _ = to_html("<s>a<style=highlight>b", G)
        self.assertEqual(h, '<s>a<b class="hl">b</b></s>')

    def test_no_attribute_value_in_output(self):
        h, _ = to_html('<style="highlight7">a</style><align="SECRET">b</align><quality_9 x="SECRET">c</quality_9>'
                       '<style="SECRET">d</style><player_name=SECRET>', G)
        self.assertNotIn("SECRET", h)

    def test_bold(self):
        h, s = to_html("<b>a<s>b</b>c</s>", G)
        self.assertEqual(h, "<b>a<s>b</s></b>c")
        self.assertEqual(s["unknown"], {})

    def test_gender_tags_unknown(self):
        h, s = to_html("<male>a</male><female>b</female>", G)
        self.assertEqual(h, "ab")
        self.assertEqual(s["unknown"], {"male": 1, "female": 1})


class Nodes(unittest.TestCase):
    """The same text as the data that a React page draws (webui/src/parts/Rich.jsx)."""

    def test_nodes_are_texts_and_kinds(self):
        nodes, stats = to_nodes("a & b\r\n<style=highlight>x<s>y</s></style><zz>z", G)
        self.assertEqual(nodes, ["a & b\n", {"kind": "highlight", "nodes": ["x", {"kind": "struck", "nodes": ["y"]}]}, "z"])
        self.assertEqual(stats["unknown"], {"zz": 1})

    def test_a_link_has_its_key_and_the_label_only_without_a_text(self):
        self.assertEqual(to_nodes('<link=Zap>t</link><link=A_1><sprite name="s"></link><link=Nope>in</link>', G)[0],
                         [{"kind": "link", "key": "Zap", "nodes": ["t"]}, {"kind": "link", "key": "A_1", "nodes": ["Alpha"]}, "in"])

    def test_no_text(self):
        self.assertEqual(to_nodes(None, G)[0], [])

    def test_react_draws_every_kind_with_its_tag_and_class(self):
        text = ("<style=highlight>a\nb</style><style=stress>'q' \"r\" & <</style><style=highlight_dark>c</style><b>d</b><s>e</s>"
                "<color=#FFFFFF>f</color><player_name><link=Zap>g</link><link=A_1></link>")
        nodes = [*to_nodes(text, G)[0], {"kind": "muted", "nodes": ["-"]}]
        self.assertEqual({n["kind"] for n in nodes if not isinstance(n, str)}, {*KINDS, "link"})
        page = ui.render({"page": "LoreCases", "title": "T", "props": {"back": [], "cases": [{"name": [], "text": nodes}]}})
        self.assertIn(f'{to_html(text, G)[0]}<span class="muted">-</span>'.replace("<br>", "<br/>"), page)

    def test_a_kind_that_react_does_not_know_is_an_error(self):
        with self.assertRaisesRegex(ui.RenderError, 'rich text has no kind "blink"'):
            ui.render({"page": "LoreCases", "title": "T", "props": {"back": [], "cases": [{"name": [{"kind": "blink", "nodes": []}], "text": []}]}})


if __name__ == "__main__":
    unittest.main()
