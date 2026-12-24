"""gamelab.web.richtext on invented text. No game files."""
import unittest

from gamelab.web.richtext import to_html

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


if __name__ == "__main__":
    unittest.main()
