"""Ends the site's background writers before a test's temporary folder is removed (WEB-12).

Why: a page starts threads that write files after it has answered: `mode_cards._Maker` draws pictures, `battle_facts.Facts` fills
its file, `refresh.Refresher` runs a child. A test that ends meanwhile removes the folder under them, and fails by chance with
"Directory not empty"."""
from unittest import mock

from gamelab.web import battle_facts, mode_cards, refresh

WRITERS = (mode_cards._Maker, battle_facts.Facts, refresh.Refresher)


def stop_first(case):
    """Call it in `setUp` right after the cleanup of a temporary folder is added: cleanups run last to first, so every writer that `case`
    made has ended when the folder goes. The server is stopped before that, its cleanup is added later."""
    if not hasattr(case, "web_writers"):
        case.web_writers = []
        for cls in WRITERS:
            def init(self, *args, _real=cls.__init__, **kw):
                _real(self, *args, **kw)
                case.web_writers.append(self)
            p = mock.patch.object(cls, "__init__", init)
            p.start()
            case.addCleanup(p.stop)
    case.addCleanup(_stop, case.web_writers)


def _stop(writers):
    for w in writers:
        if isinstance(w, mode_cards._Maker):
            w.pool.shutdown(cancel_futures=True)
        elif w._thread is not None:
            w._thread.join()
