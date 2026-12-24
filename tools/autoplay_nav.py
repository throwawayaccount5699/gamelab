"""Run one of AdbAutoPlayer's AFK Journey navigation routes (SRV-9). Started by `tools.autoplay nav`, under the
interpreter that has AdbAutoPlayer's dependencies; not meant to be run directly.

    <python> tools/autoplay_nav.py <resource dir> <config dir> <destination>

The vendored game class finds its templates from its module path, which must lie under
`adb_auto_player.games.<game>`; the subclass here takes that path so the AFK Journey templates in the work folder
are used (MEASURED: `template_dir` resolves to WORK/adbautoplayer/games/afk_journey/templates).

The navigation never restarts the game here. When AdbAutoPlayer cannot place the current screen it calls
`restart_game()`; online that is a recovery, but these routes run against the offline server, where a restart is
a cold start that stops at startup step 2 of 14 (the mystical code, LD-11) and the warm session is lost (MEASURED:
`tools.srv_run --routes homestead`, SRV-12). A restart therefore ends the route with an error (exit 3), and the
client is left as it was. Online (`tools.autoplay nav <destination> --online`, as `tools.capture_run`'s `nav:` step runs
it) the same rule holds: the route never restarts the game either, so a restart wanted on the way ends it with exit 3.

Exit codes: 0 the destination was reached (for `season_afk_prepare`: the formation screen is found, and nothing on it is
tapped, LD-15); 1 any other exception on the way, printed with its type; 3 a restart was wanted; 4 `season_afk_prepare`
only: the season stages are not available; 5 `season_afk_prepare` only: the formation screen was not found in
`SCREEN_TIMEOUT` seconds. The game class is built by `nav_class()` from the vendored AFK-stages mixin.
"""
import sys
from pathlib import Path

NO_RESTART = 3  # exit code: the navigation wanted to restart the game
NO_STAGES = 4  # exit code: `check_stages_are_available` says the stages are not available
NO_SCREEN = 5  # exit code: the formation screen was not found
ERROR = 1  # exit code: any other exception on the way
SCREEN_TIMEOUT = 10  # seconds to look for the formation screen (ASSUMED)


class RestartRefused(Exception):
    pass

DESTINATIONS = ("world", "homestead", "battle_modes_screen", "afk_stages_screen", "duras_trials_screen",
                "union_campaign_screen", "resonating_hall", "arcane_labyrinth", "legend_trials_select_tower",
                "world_chat", "team_up_chat", "season_afk_prepare")


def season_afk_prepare(game, season_mode, unavailable):
    """The route of `push_afk_stages` (season) up to the formation screen, and no further (LD-15): it never calls
    `_start_battle` or `_handle_battle_screen` and taps nothing on that screen. `season_mode` is
    `battle_state.Mode.SEASON_AFK_STAGES`, `unavailable` the exception `check_stages_are_available` raises. Returns 0
    when the formation screen is found, `NO_STAGES` when the stages are not available, `NO_SCREEN` when it is not found.
    A restart wanted on the way raises `RestartRefused` to the caller."""
    game.battle_state.mode = season_mode
    game.navigate_to_afk_stages_screen()
    try:
        game.check_stages_are_available()
    except unavailable:
        return NO_STAGES
    game._select_afk_stage()
    return 0 if game._find_battle_screen(SCREEN_TIMEOUT) is not None else NO_SCREEN


def nav_class():
    """The game class of every route: AFK Journey's own class with the AFK-stages mixin (`check_stages_are_available` and
    `_select_afk_stage` live there, not in the base class), placed under the module path the templates are found by, and
    with `restart_game` refused (see the module docstring). Needs AdbAutoPlayer's package on the path."""
    from adb_auto_player.games.afk_journey.mixins.afk_stages import AFKStagesMixin

    class Nav(AFKStagesMixin):
        def restart_game(self):  # offline, a restart is a cold start that cannot get past startup (see above)
            raise RestartRefused("the navigation wanted to restart the game; refused while offline")

    Nav.__module__ = "adb_auto_player.games.afk_journey.gamelab_nav"
    return Nav


def main(argv):
    resource, config, destination = argv
    if destination not in DESTINATIONS:
        sys.exit(f"unknown destination {destination!r}; one of {', '.join(DESTINATIONS)}")
    from adb_auto_player.file_loader import SettingsLoader
    SettingsLoader.set_app_config_dir(Path(config))
    SettingsLoader.set_resource_dir(Path(resource))
    nav = nav_class()()
    nav.start_up(device_streaming=False)
    try:
        if destination == "season_afk_prepare":
            from adb_auto_player.exceptions import AutoPlayerWarningError
            from adb_auto_player.games.afk_journey.battle_state import Mode
            code = season_afk_prepare(nav, Mode.SEASON_AFK_STAGES, AutoPlayerWarningError)
        else:
            getattr(nav, f"navigate_to_{destination}")()
            code = 0
    except RestartRefused as e:
        print(f"not reached {destination}: {e}")
        return NO_RESTART
    except Exception as e:  # a missing method or a screen timeout: say so and exit non-zero
        print(f"not reached {destination}: {type(e).__name__}: {e}")
        return ERROR
    print(f"reached {destination}" if code == 0 else f"not reached {destination}: exit {code}")
    return code


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
