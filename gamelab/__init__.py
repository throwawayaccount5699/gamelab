"""Analysis library for a Unity IL2CPP + Lua game: protobuf wire tools, framing, battle simulator, offline server.

Nothing from the game is in this package (docs/data-policy.md). Everything game-derived is read from, and written
to, the user's work folder outside the repository.
"""
from gamelab import luajit, no_battle

no_battle.install()
luajit.install()
