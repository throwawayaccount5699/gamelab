"""tools.emu's parsing and rule building, on hand-written adb output (no emulator needed), and where the machine's
tools are found: `emu.adb_path`, scripts/setup_machine.sh and scripts/rea_mcp.sh (ENV-7), under a temporary HOME."""
import contextlib
import io
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from tests.test_pkg import KEY, container, encrypt, index
from tools import decode_pkg, emu

V4_ON = """-P OUTPUT ACCEPT
-A OUTPUT -p tcp -m tcp --dport 853 -j REJECT --reject-with icmp-port-unreachable
-A OUTPUT -p tcp -m tcp --dport 53 -j REJECT --reject-with icmp-port-unreachable
-A OUTPUT -p udp -m udp --dport 853 -j REJECT --reject-with icmp-port-unreachable
-A OUTPUT -p udp -m udp --dport 53 -j REJECT --reject-with icmp-port-unreachable
-A OUTPUT -m owner --uid-owner 10038 -j AFK_ISO
-A OUTPUT -j oem_out
"""
CHAIN4 = ("-N AFK_ISO\n-A AFK_ISO -o lo -j RETURN\n-A AFK_ISO -d 10.0.2.2/32 -j RETURN\n"
          "-A AFK_ISO -p tcp -j REJECT --reject-with tcp-reset\n"
          "-A AFK_ISO -j REJECT --reject-with icmp-port-unreachable\n")
CHAIN6 = "-N AFK_ISO\n-A AFK_ISO -o lo -j RETURN\n-A AFK_ISO -j REJECT --reject-with icmp6-port-unreachable\n"
OFF = "-P OUTPUT ACCEPT\n-A OUTPUT -j oem_out\n-A OUTPUT -j fw_OUTPUT\n"


class Emu(unittest.TestCase):
    def test_dumpsys(self):
        text = (f"Packages:\n  Package [{emu.PACKAGE}] (1a2b3c):\n    userId=10038\n"
                "    versionCode=10899 minSdk=24 targetSdk=36\n    versionName=1.8.22\n")
        self.assertEqual(emu.parse_uid(text), 10038)
        self.assertEqual(emu.parse_version(text), ("1.8.22", 10899))
        self.assertIsNone(emu.parse_uid("Unable to find package"))

    def test_the_uid_on_android_14_is_the_games_own(self):
        """The uid, appId and installer lines as LDPlayer prints them; the sections around them after AOSP's dumpsys."""
        def game(*lines):
            return "".join(f"{line}\n" for line in (f"  Package [{emu.PACKAGE}] (1a2b3c):", *lines))
        other = "  Package [com.example.other] (4d5e6f):\n    appId=1001\n"
        shared = "\nShared users:\n  SharedUser [com.example.shared] (7a8b9c):\n    appId=1000\n"
        own = game("    appId=10074", "    installerPackageUid=-1", "    versionName=1.8.22")
        head = "Permissions:\n  Permission [x] (0a0b0c):\n    uid=1002 gids=[] type=0 prot=signature\n\nPackages:\n"
        self.assertEqual(emu.parse_uid(head + other + own + shared), 10074)
        self.assertIsNone(emu.parse_uid(head + other + shared))
        no_id = game("    installerPackageUid=10055", "    sharedUserId=10066")
        self.assertIsNone(emu.parse_uid(head + no_id + other + shared))

    def test_without_the_owner_match_offline_mode_refuses(self):
        """LDPlayer's iptables has no `owner` match: the chain and the DNS rejects are made, the UID's jump is not."""
        sent = []

        def sh(command, check=False):
            sent.append(command)
            if command.startswith("dumpsys"):
                return f"  Package [{emu.PACKAGE}] (1a2b3c):\n    appId=10074\n"
            if command in ("iptables -S OUTPUT", "ip6tables -S OUTPUT"):
                return "".join(line + "\n" for line in V4_ON.splitlines() if "--uid-owner" not in line)
            return {"iptables -S AFK_ISO 2>/dev/null": CHAIN4, "ip6tables -S AFK_ISO 2>/dev/null": CHAIN6}.get(command, "")
        with mock.patch.object(emu, "connect"), mock.patch.object(emu, "sh", sh), \
                mock.patch.object(emu, "serial_refusal", return_value=None), \
                contextlib.redirect_stdout(io.StringIO()) as out:
            self.assertEqual(emu.main(["isolate", "on"]), 1)
            self.assertIn("isolation for uid 10074: off", out.getvalue())
            for command in (["launch"], ["redirect", "on"]):
                with self.assertRaisesRegex(SystemExit, "isolation is off"):
                    emu.main(command)
        self.assertFalse([c for c in sent if c.startswith("am ") or "DNAT" in c])

    def test_the_not_booted_message_names_the_serial_and_no_product(self):
        with mock.patch.object(emu, "adb_path", lambda: "adb"), mock.patch.object(emu, "SERIAL", "emulator-5556"), \
                mock.patch.object(emu.subprocess, "run", lambda argv, **_: subprocess.CompletedProcess(argv, 0, "", "")), \
                self.assertRaises(SystemExit) as stop:
            emu.connect()
        self.assertIn("emulator-5556 not booted", str(stop.exception))
        self.assertNotIn("MuMu", str(stop.exception))

    def test_is_isolated_needs_both_families_dns_and_a_rejecting_chain(self):
        self.assertTrue(emu.is_isolated(V4_ON, V4_ON, 10038, CHAIN4, CHAIN6))
        self.assertFalse(emu.is_isolated(V4_ON, OFF, 10038, CHAIN4, CHAIN6))
        self.assertFalse(emu.is_isolated(V4_ON, V4_ON, 10039, CHAIN4, CHAIN6))
        no_dns = "\n".join(l for l in V4_ON.splitlines() if "--dport 53 " not in l)
        self.assertFalse(emu.is_isolated(no_dns, V4_ON, 10038, CHAIN4, CHAIN6))
        # jump present but the chain is empty, lets more through, or does not end in REJECT
        self.assertFalse(emu.is_isolated(V4_ON, V4_ON, 10038, "-N AFK_ISO\n", CHAIN6))
        wide = CHAIN4.replace("-A AFK_ISO -j REJECT", "-A AFK_ISO -d 0.0.0.0/0 -j RETURN\n-A AFK_ISO -j REJECT")
        self.assertFalse(emu.is_isolated(V4_ON, V4_ON, 10038, wide, CHAIN6))
        self.assertFalse(emu.is_isolated(V4_ON, V4_ON, 10038, CHAIN4.rsplit("\n", 2)[0], CHAIN6))
        # a LOG rule before the REJECT is fine
        logged = CHAIN4.replace("-A AFK_ISO -j REJECT", '-A AFK_ISO -j LOG --log-prefix "x "\n-A AFK_ISO -j REJECT')
        self.assertTrue(emu.is_isolated(V4_ON, V4_ON, 10038, logged, CHAIN6))
        # an ACCEPT ahead of the jump defeats it
        late = V4_ON.replace("-P OUTPUT ACCEPT\n", "-P OUTPUT ACCEPT\n-A OUTPUT -j ACCEPT\n")
        self.assertFalse(emu.is_isolated(late, V4_ON, 10038, CHAIN4, CHAIN6))

    def test_safe_name(self):
        self.assertEqual(emu.safe_name("session-1.a_b"), "session-1.a_b")
        for bad in ("../x", "/tmp/x", "a/b", ".hidden", "a..b", ""):
            with self.assertRaises(SystemExit):
                emu.safe_name(bad)

    def test_isolate_commands(self):
        on = emu.isolate_commands(10038, True)
        self.assertIn("iptables -A AFK_ISO -d 10.0.2.2 -j RETURN", on)
        self.assertFalse(any("ip6tables" in c and "10.0.2.2" in c for c in on))
        # the final rule of each chain rejects; the jump goes first in OUTPUT and is added only once
        self.assertIn("iptables -A AFK_ISO -j REJECT", on)
        self.assertIn("ip6tables -A AFK_ISO -j REJECT", on)
        self.assertIn("iptables -C OUTPUT -m owner --uid-owner 10038 -j AFK_ISO 2>/dev/null || "
                      "iptables -I OUTPUT 1 -m owner --uid-owner 10038 -j AFK_ISO", on)
        off = emu.isolate_commands(10038, False)
        self.assertIn("while iptables -D OUTPUT -m owner --uid-owner 10038 -j AFK_ISO 2>/dev/null; do :; done", off)
        self.assertEqual(sum("--dport" in c for c in off), 8)  # 2 protocols x 2 ports x 2 families

    def test_reject_count(self):
        listing = ("Chain AFK_ISO (1 references)\n    pkts      bytes target     prot opt in     out     source  dest\n"
                   "       0        0 RETURN     all  --  *      lo      0.0.0.0/0 0.0.0.0/0\n"
                   "      20     1200 REJECT     all  --  *      *       0.0.0.0/0 0.0.0.0/0\n")
        self.assertEqual(emu.reject_count(listing), 20)
        self.assertIsNone(emu.reject_count(""))

    def test_outside_connections(self):
        head = "  sl  local_address rem_address   st tx_queue rx_queue tr tm->when retrnsmt   uid  timeout inode\n"
        rows = [
            "   0: 0F02000A:D384 0202000A:4E20 01 00000000:00000000 00:00000000 00000000 10038 0 1",  # to 10.0.2.2
            "   1: 0100007F:1F90 0100007F:D000 01 00000000:00000000 00:00000000 00000000 10038 0 2",  # loopback
            "   2: 00000000:1F90 00000000:0000 0A 00000000:00000000 00:00000000 00000000 10038 0 3",  # listening
            "   3: 0F02000A:D385 01010101:01BB 01 00000000:00000000 00:00000000 00000000 10038 0 4",  # 1.1.1.1:443
            "   4: 0F02000A:D386 01010101:01BB 01 00000000:00000000 00:00000000 00000000 10050 0 5",  # other uid
            "   5: 0000000000000000FFFF00000F02000A:D387 0000000000000000FFFF00000202000A:4E20 01 0:0 00:0 0 10038 0 6",
            "   6: 00000000000000000000000001000000:D388 00000000000000000000000001000000:1F90 01 0:0 00:0 0 10038 0 7",
        ]  # 5: ::ffff:10.0.2.2, 6: ::1
        self.assertEqual(emu.outside_connections(head + "\n".join(rows), 10038), ["01010101:01BB"])


class FakeDevice:
    """Stands in for `subprocess.run` of adb: an `ls` of files/, the two pack files, and every command it got."""

    def __init__(self, names, pack, on_pull=None):
        self.names, self.pack, self.on_pull = list(names), dict(pack), on_pull
        self.mtime, self.commands = 1000, []

    def __call__(self, argv, **_):
        args = argv[1:] if argv[1] == "connect" else argv[3:]  # adb connect S | adb -s S ...
        self.commands.append(args)
        out, code = "", 0
        if args[0] == "pull":
            if self.on_pull:
                code = self.on_pull(self, args) or 0
            if code == 0:
                Path(args[2]).write_bytes(self.pack[args[1].rsplit("/", 1)[1]])
        elif args[0] == "shell" and args[1].startswith("getprop"):
            out = "1\n"
        elif args[0] == "shell" and args[1].startswith("ls "):
            out = "\n".join(self.names) + "\n"
        elif args[0] == "shell" and args[1].startswith("stat "):
            out = "".join(f"{len(self.pack[n])} {self.mtime}\n" for n in emu.PACK_FILES)
        elif args[0] != "connect":
            raise AssertionError(f"unexpected adb command: {args}")
        return subprocess.CompletedProcess(argv, code, out, "adb: error: device offline" if code else "")


def pack_pair(*payloads):
    blob, entries = b"", []
    for i, payload in enumerate(payloads):
        entry = encrypt(container(payload))
        entries.append((f"Src/{i}.luae", len(blob), len(entry)))
        blob += entry
    return {"igame.pkg": blob, "igame.pkg.bin": index(entries)}


def on_device(*patches):
    """The names in files/ after these patches, in this order."""
    return ["data"] + [n for p in patches for n in (f"igame_patch_{p}.kv", f"FullFileHash.Android.{p}.bin",
                                                    f"FullFileHash.Android.{p}.jsonbin")]


class PullPack(unittest.TestCase):
    """`pull-pack` against a fake adb: which patch it names, and that no older pack is ever written over."""

    NEW, OLD = pack_pair(b"new" * 30, b"more"), pack_pair(b"old" * 30)

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.android = Path(tmp.name) / "android"
        for p in (mock.patch.object(emu, "work_dir", lambda sub: Path(tmp.name) / sub),
                  mock.patch.object(emu, "adb_path", lambda: "adb"),
                  mock.patch.object(decode_pkg, "read_key", lambda: KEY)):
            p.start()
            self.addCleanup(p.stop)

    def pull(self, device):
        """(exit code, stdout + stderr) of one run; also checks that it only reads the device."""
        out, text = io.StringIO(), ""
        with mock.patch.object(emu.subprocess, "run", device), contextlib.redirect_stdout(out), \
                contextlib.redirect_stderr(out):
            try:
                code = emu.cmd_pull_pack(None)
            except SystemExit as e:  # a message as the code is exit 1
                code, text = (e.code, "") if isinstance(e.code, int) else (1, str(e.code))
        for args in device.commands:
            self.assertTrue(args[0] in ("connect", "pull") or args[1].split()[0] in ("getprop", "ls", "stat"), args)
        return code, out.getvalue() + text

    def folders(self):
        return sorted(p.name for p in self.android.iterdir()) if self.android.exists() else []

    def put(self, name, pair):
        (self.android / name).mkdir(parents=True)
        for n, data in pair.items():
            (self.android / name / n).write_bytes(data)

    def held(self, name):
        return {p.name: p.read_bytes() for p in (self.android / name).iterdir()}

    def test_pull_pack_takes_the_highest_marker(self):
        # 999 sorts after 1000 as text: the numbers are compared, not the names
        code, out = self.pull(FakeDevice(on_device(999, 1200, 1000), self.NEW))
        self.assertEqual((code, self.folders()), (0, ["hotupdate-1200"]))
        self.assertEqual(self.held("hotupdate-1200"), self.NEW)
        self.assertIn("/hotupdate-1200 --out <WORK>/packscope/1200/igame`", out)

    def test_pull_pack_between_two_patches_keeps_nothing(self):
        no_hash = on_device(100) + ["igame_patch_200.kv"]
        hash_ahead = on_device(100) + ["FullFileHash.Android.200.bin"]
        for names in (no_hash, hash_ahead, ["igame_patch_200.kv"], ["igame_patch_200.kv", "FullFileHash.iOS.200.bin"]):
            device = FakeDevice(names, self.NEW)
            code, out = self.pull(device)
            self.assertEqual((code, self.folders()), (4, []), names)
            self.assertIn("between two patches", out)
            self.assertFalse(any(c[0] == "pull" for c in device.commands))

    def test_pull_pack_without_a_marker(self):
        code, out = self.pull(FakeDevice(["data", "igame_patch_x.kv"], self.NEW))
        self.assertEqual((code, self.folders()), (4, []))
        self.assertIn("no igame_patch_", out)

    def test_pull_pack_files_change_during_the_pull(self):
        def touched(device, _):
            device.mtime += 1

        def grown(device, _):
            device.pack["igame.pkg"] += b"x"

        def patched(device, _):
            device.names = on_device(100, 200)
        for change in (touched, grown, patched):
            code, out = self.pull(FakeDevice(on_device(100), self.NEW, change))
            self.assertEqual((code, self.folders()), (4, []), change.__name__)
            self.assertIn("changed on the device", out)

    def test_pull_pack_failing_midway_removes_its_part_folder(self):
        def second_fails(_, args):
            self.assertEqual(self.folders(), [f"hotupdate-100.part-{os.getpid()}"])
            return 1 if args[1].endswith(".bin") else 0
        code, out = self.pull(FakeDevice(on_device(100), self.NEW, second_fails))
        self.assertEqual((code, self.folders()), (1, []))
        self.assertIn("device offline", out)

    def test_pull_pack_equal_bytes_are_already_there(self):
        self.put("hotupdate-100", self.NEW)
        code, out = self.pull(FakeDevice(on_device(100), self.NEW))
        self.assertEqual((code, self.folders()), (0, ["hotupdate-100"]))
        self.assertIn("already there", out)

    def test_pull_pack_other_bytes_go_beside_the_older_pack(self):
        self.put("hotupdate-100", self.OLD)
        for again in (False, True):
            code, out = self.pull(FakeDevice(on_device(100), self.NEW))
            self.assertEqual(code, 3)
            self.assertEqual("already there" in out, again)
            old, beside = self.folders()
            self.assertRegex(beside, r"^hotupdate-100-[0-9a-f]{8}$")
            self.assertEqual((old, self.held(old), self.held(beside)), ("hotupdate-100", self.OLD, self.NEW))
            self.assertIn(f"/packscope/{beside.removeprefix('hotupdate-')}/igame`", out)

    def test_pull_pack_half_a_pair_is_other_bytes(self):
        half = {"igame.pkg": self.NEW["igame.pkg"]}
        self.put("hotupdate-100", half)
        self.assertEqual(self.pull(FakeDevice(on_device(100), self.NEW))[0], 3)
        self.assertEqual(self.held("hotupdate-100"), half)

    def test_pull_pack_fills_an_empty_folder(self):
        self.put("hotupdate-100", {})
        code, _ = self.pull(FakeDevice(on_device(100), self.NEW))
        self.assertEqual((code, self.folders()), (0, ["hotupdate-100"]))
        self.assertEqual(self.held("hotupdate-100"), self.NEW)

    def test_pull_pack_a_pair_that_fails_the_index_check_is_rejected(self):
        blob = self.NEW["igame.pkg"]
        bad = {"gap": {**self.NEW, "igame.pkg": blob + b"\0" * 8},
               "other pack's index": {**self.NEW, "igame.pkg.bin": self.OLD["igame.pkg.bin"]},
               "entry": {**self.NEW, "igame.pkg": b"\0" * 8 + blob[8:]},
               "index": {**self.NEW, "igame.pkg.bin": b"\xff" * 16},
               "empty": {"igame.pkg": b"", "igame.pkg.bin": index([])}}
        self.put("hotupdate-100", self.OLD)
        for i, (what, pair) in enumerate(bad.items()):
            code, out = self.pull(FakeDevice(on_device(100), pair))
            self.assertEqual(code, 4, what)
            self.assertIn(".rejected", out)
            rejected = [n for n in self.folders() if n.endswith(".rejected")]
            self.assertEqual(len(rejected), i + 1, what)  # one never overwrites another
            self.assertEqual(len(self.folders()), i + 2, what)
        self.assertEqual(self.held("hotupdate-100.rejected"), bad["gap"])
        self.assertEqual(self.held("hotupdate-100"), self.OLD)

    def test_pull_pack_without_the_key_pulls_nothing(self):
        device = FakeDevice(on_device(100), self.NEW)
        with mock.patch.object(decode_pkg, "read_key", side_effect=SystemExit("no key")):
            self.assertEqual(self.pull(device)[0], 1)
        self.assertEqual((device.commands, self.folders()), ([], []))

    def test_pull_pack_two_serials_and_none_chosen(self):
        from gamelab import accounts
        device = FakeDevice(on_device(100), self.NEW)
        two = {"a": {"serial": "127.0.0.1:1"}, "b": {"serial": "127.0.0.1:2"}}
        err = io.StringIO()
        with mock.patch.dict(os.environ), mock.patch.object(accounts, "settings", lambda: two), \
                mock.patch.object(emu.subprocess, "run", device), contextlib.redirect_stderr(err):
            os.environ.pop("GAMELAB_ADB_SERIAL", None)
            self.assertEqual(emu.main(["pull-pack"]), 2)
        self.assertEqual((device.commands, self.folders()), ([], []))


class Redirect(unittest.TestCase):
    def test_targets_from_the_config(self):
        cfg = {"host": {"gate": ["g1.example:10000", "1.2.3.4:80"], "aoi": ["5.6.7.8:10000", "a1.example:10000"]}}
        self.assertEqual(emu.redirect_targets(cfg), (["a1.example", "g1.example"], [80, 10000]))

    def test_commands_send_every_port_to_one_server_port(self):
        on = emu.redirect_commands(10038, ["g1.example"], [80, 10000], True, server_port=10000)
        self.assertTrue(any("--dport 80 -m owner --uid-owner 10038 -j DNAT --to-destination 10.0.2.2:10000" in c
                            for c in on))
        self.assertTrue(any("cp /system/etc/hosts /data/local/tmp/gamelab-hosts.orig" in c for c in on))
        self.assertIn("10.0.2.2 g1.example  # gamelab-offline", on[-1])
        off = emu.redirect_commands(10038, ["g1.example"], [80, 10000], False)
        self.assertTrue(off[-1].startswith("test -f /data/local/tmp/gamelab-hosts.orig && cp"))
        # off removes every DNAT rule of the UID, not one rebuilt from the default port
        self.assertIn("grep -- '--uid-owner 10038 -j DNAT'", off[0])
        self.assertNotIn("10.0.2.2:", off[0])

    def test_tcp_reset_is_part_of_isolation(self):
        on = emu.isolate_commands(10038, True)
        self.assertIn("iptables -A AFK_ISO -p tcp -j REJECT --reject-with tcp-reset", on)
        self.assertLess(on.index("iptables -A AFK_ISO -p tcp -j REJECT --reject-with tcp-reset"),
                        on.index("iptables -A AFK_ISO -j REJECT"))


class Input(unittest.TestCase):
    def test_input_args(self):
        self.assertEqual(emu.input_args("tap", ["865", "1305"]), ["tap", "865", "1305"])
        self.assertEqual(emu.input_args("swipe", ["1", "2", "3", "4", "300"]), ["swipe", "1", "2", "3", "4", "300"])
        self.assertEqual(emu.input_args("key", ["back"]), ["keyevent", "KEYCODE_BACK"])
        for cmd, bad in (("tap", ["1"]), ("tap", ["1", "2;rm"]), ("key", ["BACK; reboot"]), ("swipe", ["1"] * 3)):
            with self.assertRaises(ValueError):
                emu.input_args(cmd, bad)


TWO = {"acct1": {"serial": "127.0.0.1:16384"}, "acct2": {"serial": "127.0.0.1:16416"}}


class EmuAccounts(unittest.TestCase):
    """ENV-2 step 8: the serial of an account. Nothing here touches adb or an emulator."""

    def test_two_serials_and_no_env_refuse_naming_both_accounts(self):
        why = emu.serial_refusal(TWO, {})
        self.assertIn("acct1, acct2", why)
        self.assertIn("GAMELAB_ADB_SERIAL", why)

    def test_env_set_one_serial_or_none_do_not_refuse(self):
        self.assertIsNone(emu.serial_refusal(TWO, {"GAMELAB_ADB_SERIAL": "127.0.0.1:16416"}))
        self.assertIsNone(emu.serial_refusal({"acct1": {"serial": "127.0.0.1:16384"}, "acct2": {}}, {}))
        self.assertIsNone(emu.serial_refusal({}, {}))  # no registry: VM 0 as today

    def test_every_command_exits_2_and_import_never_exits(self):
        err = io.StringIO()
        with mock.patch.object(emu, "serial_refusal", return_value="two serials"), \
                mock.patch.object(emu, "cmd_status") as status, contextlib.redirect_stderr(err):
            self.assertEqual(emu.main(["status"]), 2)
            self.assertEqual(emu.main(["stop"]), 2)
        status.assert_not_called()
        self.assertIn("two serials", err.getvalue())

    def test_import_never_exits(self):
        import subprocess
        import sys
        r = subprocess.run([sys.executable, "-c", "import tools.emu"], capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr)

    def test_a_serial_with_no_account_is_used_as_given(self):
        self.assertIsNone(emu.account_of_serial("127.0.0.1:9999", TWO))
        self.assertEqual(emu.account_of_serial("127.0.0.1:16416", TWO), "acct2")

    def test_status_names_the_account_of_the_serial(self):
        out = io.StringIO()
        fake_sh = lambda c, check=False: "uid=0 root" if c == "id" else "12\n" if "getprop" in c else ""
        with mock.patch.object(emu, "connect"), mock.patch.object(emu, "game_uid", return_value=1), \
                mock.patch.object(emu, "sh", fake_sh), mock.patch.object(emu, "SERIAL", "127.0.0.1:16416"), \
                mock.patch("gamelab.accounts.settings", return_value=TWO), \
                mock.patch.object(emu, "isolated", return_value=False), contextlib.redirect_stdout(out):
            emu.cmd_status(None)
        self.assertIn("account: acct2", out.getvalue())


class AdbPath(unittest.TestCase):
    """The variable, ~/Applications, /Applications, PATH, exit (ENV-7); the candidates are temporary files."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home, self.system = Path(tmp.name) / "home", Path(tmp.name) / "system"
        self.home.touch(), self.system.touch()
        self.enterContext(mock.patch.object(emu, "MUMU_ADBS", (str(self.home), str(self.system))))
        self.enterContext(mock.patch.object(emu.sys, "platform", "darwin"))
        self.enterContext(mock.patch.dict(os.environ))
        os.environ.pop("GAMELAB_ADB", None)

    def test_order(self):
        named = self.home.parent / "named"
        executable(named)
        with mock.patch.dict(os.environ, {"GAMELAB_ADB": str(named)}):
            self.assertEqual(emu.adb_path(), str(named))
            named.unlink()  # a wrong setting is never passed over
            with self.assertRaisesRegex(emu.AdbRefused, "^GAMELAB_ADB names no program"):
                emu.adb_path()
        with mock.patch.object(emu.shutil, "which", return_value="/path/adb"):
            self.assertEqual(emu.adb_path(), str(self.home))
            self.home.unlink()
            self.assertEqual(emu.adb_path(), str(self.system))
            self.system.unlink()
            self.assertEqual(emu.adb_path(), "/path/adb")
        with mock.patch.object(emu.shutil, "which", return_value=None), \
                self.assertRaisesRegex(SystemExit, "^no adb: set GAMELAB_ADB$"):
            emu.adb_path()

    def fresh(self, platform, **env):
        """tools.emu as `platform` imports it, with `env` in the environment."""
        import importlib.util
        os.environ.update(env)
        spec = importlib.util.spec_from_file_location("emu_fresh", emu.__file__)
        fresh = importlib.util.module_from_spec(spec)
        self.enterContext(mock.patch.object(emu.sys, "platform", platform))
        spec.loader.exec_module(fresh)
        return fresh

    def test_candidates_are_the_two_applications_folders(self):
        fresh = self.fresh("darwin")
        inner = "MuMuPlayer.app/Contents/MacOS/MuMuEmulator.app/Contents/MacOS/tools/adb"
        self.assertEqual(fresh.MUMU_ADBS, (str(Path.home() / "Applications" / inner),
                                           str(Path("/Applications") / inner)))

    def test_linux_order(self):
        tools = self.home.parent / "tools"
        installed = tools / "platform-tools" / "adb"
        executable(installed)
        fresh = self.fresh("linux", GAMELAB_TOOLS_DIR=str(tools))
        windows = tools / "adb.exe"
        executable(windows)
        with mock.patch.dict(os.environ, {"GAMELAB_ADB": str(windows)}):
            self.assertEqual(fresh.adb_path(), str(windows))
        with mock.patch.object(shutil, "which", return_value="/path/adb"):
            self.assertEqual(fresh.adb_path(), str(installed))
            installed.unlink()
            self.assertEqual(fresh.adb_path(), "/path/adb")

    def test_linux_default_folder_is_where_the_setup_puts_it(self):
        os.environ.pop("GAMELAB_TOOLS_DIR", None)
        self.assertEqual(self.fresh("linux").MUMU_ADBS,
                         (str(Path.home() / ".local/gamelab-tools/platform-tools/adb"),))

    def test_linux_without_adb_says_what_to_do_and_takes_no_windows_adb(self):
        fresh = self.fresh("linux", GAMELAB_TOOLS_DIR=str(self.home.parent / "none"))
        link = self.home.parent / "adb"
        link.symlink_to("/mnt/c/platform-tools/adb.exe")
        for found in (None, str(link)):
            with mock.patch.object(shutil, "which", return_value=found), \
                    self.assertRaisesRegex(SystemExit, "^no adb: run scripts/setup_linux.sh, or set GAMELAB_ADB"):
                fresh.adb_path()


def executable(path, text="#!/bin/sh\n"):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8", newline="\n")
    path.chmod(0o755)


@unittest.skipUnless(os.name == "posix" and shutil.which("sh") and shutil.which("git"), "needs sh and git")
class MachineScripts(unittest.TestCase):
    """The two scripts on copies in a temporary checkout, with a temporary HOME, a made-up tools drive, and stand-ins
    for `uname` (so that a Linux runner tests them too) and `uv` (which only records that it was called)."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name).resolve()
        self.home, self.repo, self.bin = self.tmp / "home", self.tmp / "repo", self.tmp / "fakebin"
        self.tools, self.apps = self.tmp / "drive" / "Tools", self.tmp / "drive" / "Applications"
        self.home.mkdir()
        shutil.copytree(Path(emu.__file__).resolve().parent.parent / "scripts", self.repo / "scripts",
                        ignore=lambda d, names: [n for n in names if n not in ("setup_machine.sh", "rea_mcp.sh")])
        executable(self.bin / "uname", '#!/bin/sh\n[ "$1" = -m ] && echo arm64 || echo Darwin\n')
        executable(self.bin / "uv", f'#!/bin/sh\necho "$*" >> "{self.tmp}/uv.calls"\n')
        for f in ("node-v22.1.0-darwin-arm64/bin/node", "ghidra/ghidra_12.1.4_PUBLIC/support/analyzeHeadless",
                  "java/jdk-25.jdk/Contents/Home/bin/java", "bin/gh"):
            executable(self.tools / f)
        (self.tools / "npm-cache").mkdir()
        (self.tools / "claude-memory").mkdir()
        for app in ("MuMuPlayer.app", "AdbAutoPlayer.app"):
            (self.apps / app).mkdir(parents=True)
        self.git("init", "-q")

    def env(self, **more):
        return {"HOME": str(self.home), "PATH": f"{self.bin}:{os.environ['PATH']}", "GIT_CONFIG_NOSYSTEM": "1", **more}

    def git(self, *args, cwd=None):
        subprocess.run(["git", *args], cwd=cwd or self.repo, env=self.env(), check=True, capture_output=True)

    def run_script(self, name, *args, repo=None, **more):
        repo = repo or self.repo
        return subprocess.run(["sh", str(repo / "scripts" / name), *map(str, args)], cwd=repo,
                              env=self.env(**{k: str(v) for k, v in more.items()}),
                              stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=60)

    def setup(self, *args, **more):
        return self.run_script("setup_machine.sh", *args, **more)

    def tree(self):
        return sorted((str(p.relative_to(self.tmp)), os.readlink(p) if p.is_symlink() else "")
                      for p in self.tmp.rglob("*"))

    def linker(self):
        executable(self.apps / "Link Portable Apps.command", f'#!/bin/sh\ntouch "{self.tmp}/linker.ran"\n')

    def test_setup_without_a_tools_folder_prints_the_usage(self):
        for args in ((), ("--print",), ("--what",), (self.tools, self.tools)):
            r = self.setup(*args)
            self.assertEqual((r.returncode, r.stdout), (1, ""), args)
            self.assertTrue(r.stderr.startswith("usage: sh scripts/setup_machine.sh"), r.stderr)
        self.assertEqual(list(self.home.iterdir()), [])

    def test_setup_argument_that_is_not_a_folder(self):
        r = self.setup(self.tmp / "none")
        self.assertEqual((r.returncode, r.stdout), (1, ""))
        self.assertIn("none not found", r.stderr)
        self.assertEqual(list(self.home.iterdir()), [])

    def test_setup_twice(self):
        first = self.setup(self.tools)
        self.assertEqual(first.returncode, 0, first.stderr)
        self.assertIn("\nDone.\n", first.stdout)
        for name, target in ((".local/gamelab-tools", self.tools), ("ghidra", self.tools / "ghidra"),
                             ("Applications/MuMuPlayer.app", self.apps / "MuMuPlayer.app"),
                             ("Applications/AdbAutoPlayer.app", self.apps / "AdbAutoPlayer.app")):
            self.assertEqual(os.readlink(self.home / name), str(target))
        before = self.tree()
        second = self.setup()  # no argument: the link of the first run names the folder
        self.assertEqual(second.returncode, 0, second.stderr)
        self.assertIn("\nNothing changed.\n", second.stdout)
        self.assertEqual(self.tree(), before)

    def test_setup_argument_before_variable_before_link(self):
        other = self.tmp / "other"
        other.mkdir()
        self.assertIn(f"tools from {self.tools}\n", self.setup("--print", self.tools, GAMELAB_TOOLS_DIR=other).stdout)
        (self.home / ".local").mkdir()
        (self.home / ".local/gamelab-tools").symlink_to(other)
        self.assertIn(f"tools from {self.tools}\n", self.setup("--print", GAMELAB_TOOLS_DIR=self.tools).stdout)
        self.assertIn(f"tools from {other}\n", self.setup("--print").stdout)

    def test_setup_apps_folder_variable(self):
        apps = self.tmp / "myapps"
        (apps / "MuMuPlayer.app").mkdir(parents=True)
        out = self.setup("--print", self.tools, GAMELAB_APPS_DIR=apps).stdout
        self.assertIn(f"MuMuPlayer.app -> {apps}/MuMuPlayer.app\n", out)

    def test_setup_keeps_a_real_app(self):
        app = self.home / "Applications" / "MuMuPlayer.app"
        app.mkdir(parents=True)
        r = self.setup(self.tools)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn(f"kept   {app}", r.stdout)
        self.assertTrue(app.is_dir() and not app.is_symlink())
        self.assertEqual(sorted(p.name for p in app.parent.iterdir()), ["AdbAutoPlayer.app", "MuMuPlayer.app"])

    def test_setup_print_changes_nothing(self):
        self.linker()
        (self.home / "ghidra").mkdir()  # a real folder where a link belongs
        before = self.tree()
        r = self.setup("--print", self.tools)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(self.tree(), before)  # so neither the linker nor uv ran: each would leave a file
        for line in ("would link  ", "would move  ", "would run   uv sync", "Link Portable Apps.command",
                     "would set   core.hooksPath"):
            self.assertIn(line, r.stdout)
        self.assertIn("nothing was changed", r.stdout)

    def test_setup_memory_link_for_a_main_checkout_only(self):
        self.git("-c", "user.name=t", "-c", "user.email=t@example.com", "commit", "-q", "--allow-empty", "-m", "x")
        tree = self.tmp / "tree"
        self.git("worktree", "add", "-q", str(tree))
        shutil.copytree(self.repo / "scripts", tree / "scripts")
        self.assertIn(f"/memory -> {self.tools}/claude-memory\n", self.setup("--print", self.tools).stdout)
        r = self.run_script("setup_machine.sh", "--print", self.tools, repo=tree)
        self.assertIn(f"skip   memory of {tree} (a worktree", r.stdout)
        self.assertNotIn("claude-memory", r.stdout)

    def rea(self, **more):
        r = self.run_script("rea_mcp.sh", "--print-env", **more)
        self.assertEqual(r.returncode, 0, r.stderr)
        return r.stdout

    def test_rea_env_with_the_link(self):
        (self.home / ".local").mkdir()
        link = self.home / ".local/gamelab-tools"
        link.symlink_to(self.tools)
        out = self.rea()
        self.assertIn(f"# tools dir: {link} (found)\n", out)
        self.assertIn(f"# node: {link}/node-v22.1.0-darwin-arm64/bin/node (drive)\n", out)
        self.assertIn(f"# java: {link}/java/jdk-25.jdk/Contents/Home (drive)\n", out)
        self.assertIn(f"# ghidra: {link}/ghidra/ghidra_12.1.4_PUBLIC (drive)\n", out)
        self.assertIn(f"npm_config_cache={link}/npm-cache\n", out)

    def test_rea_env_without_the_link(self):
        (self.home / ".local").mkdir()
        (self.home / ".local/node").symlink_to(self.tools / "node-v22.1.0-darwin-arm64")
        (self.home / "ghidra").symlink_to(self.tools / "ghidra")
        out = self.rea()
        self.assertIn("/.local/gamelab-tools (missing)\n", out)
        self.assertIn(f"# node: {self.home}/.local/node/bin/node (local)\n", out)
        self.assertIn(f"# ghidra: {self.home}/ghidra/ghidra_12.1.4_PUBLIC (local)\n", out)
        self.assertIn("(default)\n", out)

    def test_rea_env_variable_wins_over_the_link(self):
        (self.home / ".local").mkdir()
        (self.home / ".local/gamelab-tools").symlink_to(self.tmp)
        out = self.rea(GAMELAB_TOOLS_DIR=self.tools)
        self.assertIn(f"# tools dir: {self.tools} (found)\n", out)
        self.assertIn(f"# node: {self.tools}/node-v22.1.0-darwin-arm64/bin/node (drive)\n", out)


if __name__ == "__main__":
    unittest.main()
