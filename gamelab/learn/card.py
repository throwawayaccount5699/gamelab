"""Work on a graphics card that has a faulty core: find the core, leave it out, and test the others before and after.

    with card.sound(log) as dev:    # "cuda" without the faulty cores, or "cpu"
        ...

A faulty core gives a wrong comparison now and then, of data that is right when it is read again. The cores are tested in
pairs, the smallest group that CUDA gives out by number. A clean test does not prove a core good (the fault can stay
away for a minute after a cold start), so a pair that failed once is left out for ever: WORK/learn/card.json remembers it
by the card's UUID. The cores in use are tested before the first work of a process and after every work.
Only an error that shows in one of these tests refuses the result: one that came and went during the work is not noticed.

Choosing cores by number needs Linux, a new NVIDIA driver, torch with green contexts and the package `cuda-bindings`.
Without them the work runs on the processor.
"""
import atexit
import contextlib
import functools
import json
import os
import time

from gamelab import paths

# MEASURED on a warm card with one faulty pair: that pair alone for 1 second showed it in 5 of 8 tests, all cores together for
# 10 seconds in 8 of 8. So a search may miss the pair, and the test of the rest then refuses the card until one finds it.
PAIR_SECONDS = 1
REST_SECONDS = 10
MOST_PAIRS = 4     # more faulty pairs than this: the card is broken, not one core
WORDS, BLOCKS = 64 << 20, 12  # of the test's data

_left_out = {}     # UUID: the pairs that this process leaves out


class CannotChoose(Exception):
    """The card's cores cannot be chosen by number."""


class _Card:
    """The first card, through torch. Its stream must outlive the work, whose tensors belong to it."""

    def __init__(self):
        import torch
        self.torch, self.data, self.chosen = torch, None, None
        try:
            from torch.cuda import green_contexts as green
            green._ensure_supported()
            self.green, v, ok = green, green._drv, green._check_cuda_bindings
            torch.cuda.init()
            self.device = ok(v.cuDeviceGet(0))
            self.whole = ok(v.cuDeviceGetDevResource(self.device, v.CUdevResourceType.CU_DEV_RESOURCE_TYPE_SM))
            groups, self.pairs, _ = ok(v.cuDevSmResourceSplitByCount(self.whole.sm.smCount // 2, self.whole, 0, 2))
            self.groups = [groups[i] for i in range(self.pairs)]
            self._choose(range(self.pairs))
        except (ImportError, AttributeError, RuntimeError, TypeError) as e:
            raise CannotChoose(str(e)) from e
        self.uuid = str(torch.cuda.get_device_properties(0).uuid)

    def _choose(self, pairs):
        """The stream that runs on these pairs alone. torch's own GreenContext takes a number of cores, not which ones."""
        pairs = list(pairs)
        if self.chosen != pairs:
            v, ok = self.green._drv, self.green._check_cuda_bindings
            keep = [self.groups[i] for i in pairs]
            raw = ok(v.cuGreenCtxCreate(ok(v.cuDevResourceGenerateDesc(keep, len(keep))), self.device,
                                        v.CUgreenCtxCreate_flags.CU_GREEN_CTX_DEFAULT_STREAM))
            context = self.green.GreenContext.__new__(self.green.GreenContext)
            context._init_from_cuda_objects(0, raw, ok(v.cuCtxFromGreenCtx(raw)))
            self.context, self.on, self.chosen = context, context.Stream(), pairs
            self.torch.cuda.empty_cache()  # the memory kept for the stream before
        return self.on

    def wrong(self, pairs, seconds):
        """The number of wrong comparisons that these pairs make in about so many seconds."""
        torch, stream = self.torch, self._choose(pairs)
        if self.data is None:  # made by the processor: a faulty core would make data that is wrong for every core
            # (torch first fills the new memory on any core; the copy then overwrites all of it)
            ref = torch.randint(-2**31, 2**31, (WORDS,), dtype=torch.int32, generator=torch.Generator().manual_seed(2))
            self.data = ref.to("cuda"), [(ref ^ k).to("cuda") for k in range(BLOCKS)]
            torch.cuda.synchronize()
        ref, blocks = self.data
        found, end = 0, time.monotonic() + seconds
        with torch.cuda.stream(stream):
            while time.monotonic() < end:
                for k, block in enumerate(blocks):
                    found += int(((block ^ k) != ref).sum())
        return found

    def free(self):
        """Take the test's data off the card."""
        self.data = None
        self.torch.cuda.empty_cache()

    @contextlib.contextmanager
    def stream(self, pairs):
        with self.torch.cuda.stream(self._choose(pairs)):
            yield


@functools.cache
def _open_card():
    import torch
    return _Card() if torch.cuda.is_available() else None


atexit.register(_open_card.cache_clear)  # torch cannot free the cores' context after its own modules are gone


def _read(file):
    try:
        known = json.loads(file.read_text(encoding="utf-8"))
        if not all(type(p) is int for pairs in known.values() for p in pairs):
            raise ValueError("a pair is no number")
    except FileNotFoundError:
        return {}
    except (OSError, ValueError, AttributeError, TypeError) as e:
        raise RuntimeError(f"{file} cannot be read, so the faulty cores found earlier are not known: {e}. Repair it, or "
                           f"delete it to forget them") from e
    return known


def _remember(file, uuid, found):
    """Add the pairs to the file, unless they are too many. Returns all that were ever found on this card."""
    # shortcut: no lock, so of two processes that save at the same time one can lose its pair, which the next search or the
    # test of the rest finds again; add a lock when fits often start together
    known = _read(file)
    pairs = sorted({*known.get(uuid, ()), *found})
    if len(pairs) > MOST_PAIRS:
        source = f", of which {file} remembers {known[uuid]}" if known.get(uuid) else ""
        raise RuntimeError(f"{len(pairs)} pairs of the graphics card's cores are faulty ({pairs}){source}, more than "
                           f"{MOST_PAIRS}: no result. Do not use this card (CUDA_VISIBLE_DEVICES= takes the processor)")
    if pairs != known.get(uuid, []):
        file.parent.mkdir(parents=True, exist_ok=True)
        tmp = file.with_name(f"{file.name}.{os.getpid()}.tmp")
        with open(tmp, "w", encoding="utf-8", newline="\n") as f:
            json.dump({**known, uuid: pairs}, f)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, file)
    return pairs


def _check(card, pairs, out, when):
    _left_out.pop(card.uuid, None)  # the next work searches again, unless this test ends and passes
    if n := card.wrong(pairs, REST_SECONDS):
        raise RuntimeError(f"the graphics card made {n} wrong comparisons {when}, on cores that had passed: no result. Run it "
                           f"again; if it keeps coming back, do not use this card (CUDA_VISIBLE_DEVICES= takes the processor)")
    _left_out[card.uuid] = out


@contextlib.contextmanager
def sound(log, open_card=_open_card, file=None):
    """Run the block on the card's good cores. Gives the device, "cuda" or "cpu"; raises RuntimeError when the cores
    fail the test before or after the block. An error that came and went during the block is not noticed."""
    try:
        card = open_card()
    except CannotChoose as e:
        log(f"the graphics card is not used, its cores cannot be chosen: {e}")
        card = None
    if card is None:
        yield "cpu"
        return
    try:
        out = _left_out.get(card.uuid)
        searched = out is not None
        if not searched:
            file = file or paths.work_dir("learn") / "card.json"
            _read(file)  # an unreadable file is said before the search, not after it
            out = _remember(file, card.uuid, [p for p in range(card.pairs) if card.wrong([p], PAIR_SECONDS)])
        pairs = [p for p in range(card.pairs) if p not in out]
        if not searched:
            _check(card, pairs, out, "before the work")
    finally:
        card.free()
    log(f"graphics card: {2 * len(pairs)} of {2 * card.pairs} cores in use, pairs left out: {out or 'none'}")
    with card.stream(pairs):
        yield "cuda"
    try:
        _check(card, pairs, out, "after the work")
    finally:
        card.free()
