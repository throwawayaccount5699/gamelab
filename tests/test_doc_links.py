"""Every relative link in the repository's markdown points at a file or folder that exists.

Docs get split, moved and renamed by agents working in parallel (one file per lead was one such move); a stale link
sends the next session to nothing. An #anchor into a Markdown file must name a heading there (its GitHub slug) or an
explicit <a id>/<a name>, because a heading that is cut or reworded breaks its links silently. Web links are not
checked.
"""
import re
import tempfile
import unittest
from pathlib import Path
from urllib.parse import unquote

ROOT = Path(__file__).resolve().parent.parent
SKIP_DIRS = {".git", ".venv", "node_modules", ".claude"}  # .claude/worktrees/ holds temporary checkouts
LINK = re.compile(r"\[[^\]]*\]\(([^)\s]+)\)")
# shortcut: only "# heading" lines count; underlined (setext) headings and headings inside a quote or list do not.
HEADING = re.compile(r" {0,3}#{1,6}[ \t]+(.*?)(?:[ \t]+#+)?[ \t]*$")
FENCE = re.compile(r"\s*(`{3,}|~{3,})(.*)$")
CODE_SPAN = re.compile(r"(`+)(.+?)\1")
EXPLICIT = re.compile(r"""<a\s[^>]*?\b(?:id|name)=["']([^"']+)["']""", re.I)


def markdown_files():
    for p in ROOT.rglob("*.md"):
        if not SKIP_DIRS.intersection(p.relative_to(ROOT).parts):
            yield p


def without_fences(text):
    """The text with fenced code blocks blanked, line numbers kept."""
    out, fence = [], None
    for line in text.split("\n"):
        m = FENCE.match(line)
        if fence:
            if m and m[1].startswith(fence) and not m[2].strip():
                fence = None
            line = ""
        elif m and not (m[1][0] == "`" and "`" in m[2]):
            fence, line = m[1], ""
        out.append(line)
    return "\n".join(out)


def slug(heading):
    """GitHub's anchor for a heading: its visible text in lower case, punctuation dropped, spaces to hyphens."""
    heading = re.sub(r"!?\[([^\]]*)\]\([^)]*\)", r"\1", heading)
    heading = re.sub(r"</?[a-zA-Z][^>`]*>(?=[^`]*(?:`[^`]*`[^`]*)*$)", "", heading)  # tags, not `<name>` in code
    return re.sub(r"[^\w\- ]", "", heading.strip().lower()).replace(" ", "-")


def anchors(text):
    """Every anchor a Markdown text offers; a repeated heading gets -1, -2."""
    text = without_fences(text)
    found = set()
    for line in text.split("\n"):
        if m := HEADING.match(line):
            base = name = slug(m[1])
            n = 0
            while name in found:
                n += 1
                name = f"{base}-{n}"
            found.add(name)
    return found | set(EXPLICIT.findall(CODE_SPAN.sub("", text)))


def check_anchors(files, root):
    """(anchor links into Markdown files that exist, the ones that name no anchor there as "file:line -> link")."""
    cache, checked, broken = {}, 0, []
    for md in files:
        text = without_fences(md.read_text(encoding="utf-8"))
        for m in LINK.finditer(text):
            target = m[1]
            path, _, anchor = target.partition("#")
            if not anchor or target.startswith(("http://", "https://", "mailto:")) or "<" in target:
                continue
            dest = (md.parent / path if path else md).resolve()
            if dest.suffix.lower() != ".md" or not dest.is_file():  # a missing file is the other test's finding
                continue
            if dest not in cache:
                cache[dest] = anchors(dest.read_text(encoding="utf-8"))
            checked += 1
            if unquote(anchor) not in cache[dest]:
                line = text.count("\n", 0, m.start(1)) + 1
                broken.append(f"{md.relative_to(root)}:{line} -> {target}")
    return checked, broken


class DocLinks(unittest.TestCase):
    def test_relative_links_resolve(self):
        broken = []
        for md in markdown_files():
            text = md.read_text(encoding="utf-8")
            for target in LINK.findall(re.sub(r"```.*?```", "", text, flags=re.S)):
                if target.startswith(("http://", "https://", "mailto:", "#")) or "<" in target:
                    continue
                path = target.split("#", 1)[0]
                if path and not (md.parent / path).exists():
                    broken.append(f"{md.relative_to(ROOT)} -> {target}")
        self.assertEqual(broken, [], "broken relative links:\n" + "\n".join(broken))

    def test_anchors_resolve(self):
        checked, broken = check_anchors(markdown_files(), ROOT)
        self.assertEqual(broken, [], f"{len(broken)} of {checked} anchor links broken:\n" + "\n".join(broken))


class AnchorRule(unittest.TestCase):
    def check(self, **files):
        """check_anchors over files written to a temporary folder; `a` is a.md."""
        with tempfile.TemporaryDirectory() as d:
            root = Path(d).resolve()
            for name, text in files.items():
                (root / f"{name}.md").write_text(text, encoding="utf-8", newline="\n")
            (root / "code.py").write_text("x = 1\n", encoding="utf-8", newline="\n")
            return check_anchors(sorted(root.glob("*.md")), root)

    def test_slug(self):
        for heading, want in {
            "Before a search (maintainer, 2026-12-19)": "before-a-search-maintainer-2026-12-19",
            "A & B": "a--b",
            "snake_case and well-known": "snake_case-and-well-known",
            "Wer zählt?": "wer-zählt",
        }.items():
            self.assertEqual(slug(heading), want)

    def test_same_file_and_other_file(self):
        self.assertEqual(self.check(a="# One\n[x](#one) [y](b.md#two)\n", b="## Two ##\n"), (2, []))

    def test_missing_heading_is_reported_with_its_line(self):
        self.assertEqual(self.check(a="# One\n\n[x](#gone) [y](b.md#one)\n", b="# Two\n"),
                         (2, ["a.md:3 -> #gone", "a.md:3 -> b.md#one"]))

    def test_heading_in_a_fence_is_not_a_heading(self):
        for fence in ("```", "~~~", "````"):
            text = f"[x](#inside) [y](#after)\n{fence}sh\n# Inside\n{fence}\n# After\n"
            self.assertEqual(self.check(a=text), (2, ["a.md:1 -> #inside"]), fence)

    def test_link_in_a_fence_is_not_checked(self):
        self.assertEqual(self.check(a="```\n[x](#gone)\n```\n"), (0, []))

    def test_heading_with_a_link_or_back_ticks(self):
        text = ("## See [the docs](https://example.com/a-b)\n## The `tools/x.py` file\n## Run `cmd <name>`\n"
                "[x](#see-the-docs) [y](#the-toolsxpy-file) [z](#run-cmd-name)\n")
        self.assertEqual(self.check(a=text), (3, []))

    def test_equal_headings_are_numbered(self):
        text = "# Same\n# Same\n# Same\n[a](#same) [b](#same-1) [c](#same-2) [d](#same-3)\n"
        self.assertEqual(self.check(a=text), (4, ["a.md:4 -> #same-3"]))

    def test_anchor_with_capitals_is_broken(self):
        self.assertEqual(self.check(a="# One\n[x](#One)\n"), (1, ["a.md:2 -> #One"]))

    def test_explicit_anchors(self):
        text = '<a id="Here"></a>\n<a name="there"></a>\n`<a id="shown">`\n[x](#Here) [y](#there) [z](#shown)\n'
        self.assertEqual(self.check(a=text), (3, ["a.md:4 -> #shown"]))

    def test_non_markdown_and_web_links_are_not_checked(self):
        text = "[x](code.py#L10) [y](https://example.com/b.md#gone) [z](http://example.com/#gone)\n"
        self.assertEqual(self.check(a=text), (0, []))


if __name__ == "__main__":
    unittest.main()
