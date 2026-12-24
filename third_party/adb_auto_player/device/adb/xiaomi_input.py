from time import sleep

from adb_auto_player.device.adb import InputDevice


class XiaomiInput(InputDevice):
    """Class to interact with Xiaomi Input.

    Note:   it is very likely a generic Keyboard Class can be made that derives
            necessary data during runtime

    (gamelab: the pasted `getevent -p` key listing was removed here; see third_party/README.md.)
    """

    EV_KEY = 0x01

    @property
    def name(self) -> str:
        """Name of the input device."""
        return "Xiaomi Input"

    def key_down(self, keycode: int) -> None:
        """Key down event."""
        self.sendevent(self.EV_KEY, keycode, 1)
        self.ev_syn()

    def key_up(self, keycode: int) -> None:
        """Key up event."""
        self.sendevent(self.EV_KEY, keycode, 0)
        self.ev_syn()

    def key_press(self, keycode: int, duration: float = 0.1) -> None:
        """Key down for duration then release."""
        self.key_down(keycode)
        sleep(duration)
        self.key_up(keycode)
