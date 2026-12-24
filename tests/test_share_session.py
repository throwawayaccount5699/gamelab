"""The share session's request is the client's own (OPT-47 F1, step 15a): the hosted pack's
`ed.ShareRankNet:ReqShareRankList` hands `ed.Rpc:Send` the table `share_body` builds. Skips without the decoded
hot-update pack and the keys; the id is made up and nothing is sent."""
import unittest

from tests import test_arena


class ClientShareBody(unittest.TestCase):
    def test_req_share_rank_list_sends_the_sessions_module_and_body(self):
        from gamelab.client import session
        from gamelab.sim import host
        rpc, *_ = test_arena.ClientBodies.hosted(self)
        lua = rpc._lua
        self.assertIsNotNone(lua.eval("ed.ShareRankNet"), "ed.ShareRankNet does not load headless")
        lua.execute("""REC = {}
          ed.Rpc.Send = function(self, m, b, cb) REC[#REC + 1] = {m, b} end
          ed.ShareRankNet:ReqShareRankList(6, 900001, nil, nil, 1, false, function() end)""")
        self.assertEqual(int(lua.eval("#REC")), 1)
        empty = lambda v: {k: empty(x) for k, x in v.items()} if isinstance(v, dict) else ({} if v == [] else v)  # noqa: E731
        rec = lua.globals().REC[1]
        got = (rec[1], empty(host.to_py(rec[2])))
        want = ("share_lineup", empty(session.share_body(6, 900001)))
        print(f"share body equals the client's own: {int(got == want)} of 1")
        self.assertEqual(got, want)
        self.assertEqual(got[0], session.SHARE_MODULE)


if __name__ == "__main__":
    unittest.main()
