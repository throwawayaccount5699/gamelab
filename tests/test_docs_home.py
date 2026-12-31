"""The documents on where the project lives agree with each other and with the code they describe (ENV-16)."""
import re
from pathlib import Path

from scripts import pc

ROOT = Path(__file__).resolve().parent.parent


def read(rel):
    return " ".join((ROOT / rel).read_text(encoding="utf-8").split())


PC = read("docs/second-machine.md")


def test_the_index_says_of_the_pc_page_what_its_title_says():
    rows = [r for r in (ROOT / "docs/README.md").read_text(encoding="utf-8").splitlines()
            if r.startswith("| [second-machine.md](second-machine.md) |")]
    title = re.match(r"# The PC: (where the project lives)", PC)
    assert len(rows) == 1 and title
    assert title[1] in rows[0] and "from the Mac" not in rows[0]


def test_the_ssh_section_names_the_recovery_that_needs_ssh():
    start = "schtasks /run /tn gamelab-wsl-stay-up"
    assert re.search(re.escape(start) + r"`? over SSH", PC)  # what "When WSL or the PC stops" tells to do
    intro = PC.split("### Turn SSH on", 1)[1].split("```", 1)[0]
    assert start in intro and "Only for a project on another machine" not in intro


def test_the_steps_that_the_mac_setup_leaves_by_hand_are_all_in_the_design_document():
    script = (ROOT / "scripts/setup_machine.sh").read_text(encoding="utf-8")
    left = script.split("Left to do by hand", 1)[1].split("\nEOF", 1)[0]
    steps = re.findall(r"^  \d+\. (.+)$", left, re.M)
    names = [next((n for n in ("gh auth login", "gh auth setup-git", "gamelab-ship", "estart Claude Code") if n in s), None)
             for s in steps]
    assert len(names) == 4 and None not in names  # a new step needs its name here and in the document
    listed = re.search(r"then lists what is left by hand: (.+?) No credential is on the drive", read("docs/design.md"))[1]
    assert [n for n in names if n not in listed] == []


def test_drawing_at_home_names_each_linux_font_that_the_code_looks_for():
    source = (ROOT / "tools/formation_card.py").read_text(encoding="utf-8")
    fonts = re.findall(r'"(/usr/share/fonts/[^"]+)"', source)
    assert fonts and [f for f in fonts if f not in PC] == []


def test_the_table_on_top_sends_the_gate_to_the_command_that_runs_it_whole():
    top = (ROOT / "docs/second-machine.md").read_text(encoding="utf-8").split("\n## ", 1)[0]
    rows = [r for r in top.splitlines() if r.startswith("|") and re.search(r"\bgates?\b", r.split("|")[1], re.I)]
    assert len(rows) == 1
    assert "`scripts/gate.py`" in rows[0] and "scripts/pc.py" not in rows[0]


def test_what_a_pass_does_not_show_promises_the_macos_part_only_where_home_is_a_mac():
    assert '"needs macOS caffeinate"' in read("scripts/gate.py").split("PLATFORM = (", 1)[1].split(")", 1)[0]
    part = PC.split("**What a pass does not show.**", 1)[1].split("### ", 1)[0]
    assert "covers the macOS part only when home is a Mac; on the PC nothing does" in part
    assert "covers the first three" not in part


def test_the_check_of_a_step_is_the_command_that_skips_nothing_for_lack_of_work_folders():
    assert "here = here or is_pc" in read("scripts/pr_gate.py")  # on the PC itself --changed never calls `pc.py test`
    top = (ROOT / "docs/second-machine.md").read_text(encoding="utf-8").split("\n## ", 1)[0]
    rows = [r for r in top.splitlines() if r.startswith("|") and re.search(r"\bstep\b", r.split("|")[1])]
    assert len(rows) == 1
    assert "`scripts/pr_gate.py --changed`" in rows[0] and "scripts/pc.py" not in rows[0]
    ids = PC.split("`pc-test-<key>-skipped-ids.txt`,", 1)[1].split(";", 1)[0]
    assert "over SSH" in ids


def test_the_look_below_the_run_root_names_what_it_leaves_out(tmp_path):
    record = tmp_path / "runs/smoke-1/attempt-1.json"
    record.parent.mkdir(parents=True)
    record.symlink_to(record)
    assert pc.leads_out(tmp_path) is None
    (tmp_path / "runs/smoke-1/other.json").symlink_to("other.json")
    assert "leads to itself" in pc.leads_out(tmp_path)
    rule = PC.split("Each command that asks the helper first looks below the root", 1)[1].split("Only `stop` ends a run", 1)[0]
    assert "a link to itself" in rule
    assert "The record of an attempt (`runs/NAME/attempt-N.json`) is the exception" in rule


def test_the_page_does_not_deny_the_services_that_it_tells_to_install():
    assert "scripts/heartbeat.py" in PC and "scripts/windows_startup.ps1" in PC
    assert not re.search(r"No agent, scheduler or service", PC)


def test_that_a_run_keeps_wsl_up_is_said_only_of_ssh():
    assert "**`pc.py` does not keep WSL up here.**" in PC
    part = PC.split("### When WSL or the PC stops", 1)[1].split("### ", 1)[0]
    held = [s for s in re.split(r"(?<=\.) ", part) if "held by a `wsl.exe`" in s]
    assert len(held) == 1 and held[0].startswith("Over SSH ")
