"""What the fake worker pools of the tests share."""
from concurrent.futures import Future
from unittest import mock

from tools import confirm, lineup


def on_stock(init, tasks, workers):
    """`confirm.on_stock` in this process, on the fake host of the test."""
    assert init[5] is None, "the replay writes history"
    with mock.patch.dict(lineup._W, clear=True):
        lineup._init_worker(*init)
        return [confirm.again(t) for t in tasks]


class Submit:
    """`submit` of an executor by the fake's own `map`: the task is played at once."""
    def submit(self, fn, task):
        done = Future()
        done.set_result(list(self.map(fn, [task]))[0])
        return done
