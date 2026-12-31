"""What the tests of the site read of a page's navigation: addresses and labels, not how a link is written."""
import re


def nav_links(page):
    """{label: address} of the links in the page's one navigation."""
    (nav,) = re.findall("<nav.*?</nav>", page, re.DOTALL)
    return {label: to for to, label in re.findall('<a href="([^"]*)"[^>]*>([^<]*)</a>', nav)}
