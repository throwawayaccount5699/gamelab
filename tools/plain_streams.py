"""PROTO-9: attribute the plain (non-game) streams in the captures: the `http` and `other` kinds that
`tools.capture_coverage.classify` sets aside.

Rules, first match wins. Rules 1-3 read only the first request head of the up side of an `http` stream; rule 4
applies to `other` streams. Anything else is `unattributed` (printed by kind and port, exit status 1).

1. `chat-sdk-http`: the User-Agent value starts with `lim-`, the token of the chat SDK bundled in the client. MEASURED
   15 of 15.
2. `startup-step-2`: method `GET` and the path before the first `?` ends with `.codee`. MEASURED 7 of 7 (LD-11 step 2).
3. `android-java`: the User-Agent value starts with `Dalvik/`. MEASURED 4 of 4; the component above the stack is ASSUMED.
4. `chat-sdk-link`: the server address is one that carried a `chat-sdk-http` stream in any measured folder, and both
   side lengths are multiples of 8. The link is not HTTP and names nothing itself, so the address decides. MEASURED 9 of
   9 go to the SDK HTTP address and 16 of 16 non-empty sides are multiples of 8.

Privacy: nothing kept or printed holds a stream file name, an address, a request path, a header value or a payload
byte. The result is counts only. The tool is read-only and writes nothing.
"""
import argparse
import re
import sys
from collections import Counter, namedtuple

from tools.capture_coverage import _streams, classify, main_work, roots, work_key

LABELS = ("chat-sdk-http", "chat-sdk-link", "startup-step-2", "android-java")
Result = namedtuple("Result", "folders labels own distinct unattributed")


def _head(up):
    """(method, target, headers dict) of the first request in `up`, or None."""
    text = bytes(up).split(b"\r\n\r\n", 1)[0].decode("latin-1")
    lines = text.split("\r\n")
    parts = lines[0].split(" ")
    if len(parts) != 3 or not parts[2].startswith("HTTP/"):
        return None
    headers = {}
    for line in lines[1:]:
        name, sep, value = line.partition(":")
        if sep:
            headers.setdefault(name.strip().lower(), value.strip())
    return parts[0], parts[1], headers


def _label(head):
    if head is None:
        return None
    method, target, headers = head
    agent = headers.get("user-agent", "")
    if agent.startswith("lim-"):
        return "chat-sdk-http"
    if method == "GET" and target.split("?", 1)[0].endswith(".codee"):
        return "startup-step-2"
    if agent.startswith("Dalvik/"):
        return "android-java"
    return None


def http_label(up_bytes):
    """Rules 1-3 for the up side of an http stream, or None.
    shortcut: only the first request of a connection is read (MEASURED: 26 of 26 streams hold one request)."""
    return _label(_head(up_bytes))


def _address(name):
    m = re.search(r"-([^-]+)\.\d+$", name)
    return m.group(1) if m else None


def measure(folders, key):
    labels, own, unattributed = Counter(), Counter(), Counter()
    distinct, sdk_addrs, pending, total_folders = set(), set(), [], 0
    for folder in folders:
        total_folders += 1
        for name, _num, up, dn in _streams(folder):
            c = classify(up, dn, name + "_up.bin", key)
            if c.kind == "http":
                head = _head(up)
                label = _label(head)
                if label is None:
                    unattributed[(c.kind, c.port)] += 1
                    continue
                labels[(label, c.port)] += 1
                if c.own:
                    own[label] += 1
                if label == "chat-sdk-http":
                    sdk_addrs.add(_address(name))
                    distinct.add((head[0], head[1]))
            elif c.kind == "other":
                pending.append((_address(name), up, dn, c))
    for addr, up, dn, c in pending:
        if addr is not None and addr in sdk_addrs and len(up) % 8 == 0 and len(dn) % 8 == 0:
            labels[("chat-sdk-link", c.port)] += 1
            if c.own:
                own["chat-sdk-link"] += 1
        else:
            unattributed[("other", c.port)] += 1
    return Result(total_folders, labels, own, len(distinct), unattributed)


def _ports(pairs):
    return ", ".join(f"port {p if p is not None else '?'}: {n}" for p, n in sorted(pairs, key=lambda x: (x[0] is None, x[0] or 0)))


def totals(result):
    attributed = sum(result.labels.values())
    return attributed, attributed + sum(result.unattributed.values())


def render(result):
    attributed, total = totals(result)
    lines = [f"plain streams: {total} in {result.folders} capture folders"]
    for label in LABELS:
        by_port = [(p, n) for (lb, p), n in result.labels.items() if lb == label]
        n = sum(x for _, x in by_port)
        parts = []
        if n:
            parts.append(_ports(by_port))
            if label == "chat-sdk-http":
                parts.append(f"{result.distinct} distinct requests")
            if result.own.get(label):
                parts.append(f"to the host machine: {result.own[label]}")
        lines.append(f"  {label} {n}" + (f" ({'; '.join(parts)})" if parts else ""))
    un = sorted(result.unattributed.items(), key=lambda kv: (kv[0][0], kv[0][1] is None, kv[0][1] or 0))
    detail = ", ".join(f"{k} port {p if p is not None else '?'}: {n}" for (k, p), n in un)
    lines.append(f"  unattributed {sum(result.unattributed.values())}" + (f" ({detail})" if detail else ""))
    lines.append(f"{attributed} of {total} plain streams attributed")
    return lines


def main(argv=None):
    ap = argparse.ArgumentParser(description="Attribute the plain non-game streams in the captures (PROTO-9).")
    ap.add_argument("--work", default=None, help="work folder (default: the main work folder)")
    args = ap.parse_args(argv)
    from pathlib import Path
    work = Path(args.work) if args.work else main_work()
    folders = roots(work)
    if not folders:
        print(f"no capture folders in {work}", file=sys.stderr)
        return 1
    key = work_key(work)
    if key is None:
        print("no request key in keys/", file=sys.stderr)
        return 1
    result = measure(folders, key)
    print("\n".join(render(result)))
    attributed, total = totals(result)
    return 0 if attributed == total else 1


if __name__ == "__main__":
    sys.exit(main())
