"""The few things the save engine does differently per operating system.

Windows needs nothing registered: every hook falls back to the built-in
behaviour. Another host (the Android app) registers its own implementation
once, before the engine runs.
"""

from __future__ import annotations

from typing import Callable

_protect_secret: Callable | None = None
_move_without_overwrite: Callable | None = None
_converter: Callable | None = None
_source_tool: Callable | None = None


def register(*, protect_secret: Callable | None = None,
             move_without_overwrite: Callable | None = None,
             converter: Callable | None = None,
             source_tool: Callable | None = None) -> None:
    """Replace built-in behaviour. Hooks left out keep their current value.

    ``protect_secret(data, *, protect, entropy) -> bytes`` encrypts
    (``protect=True``) or decrypts the stored login for this user only.
    ``move_without_overwrite(source, destination)`` moves a file within one
    filesystem and raises ``OSError`` rather than replace an existing file.
    ``converter()`` returns the path of this host's GIF converter program, or
    ``None`` when it has none; the built-in lookup is then not tried.
    ``source_tool(arguments, deadline)`` runs one command of
    ``luvbox.metadata`` (reading or writing a file's source record) in place
    of the bundled program and returns an object with ``returncode`` and
    ``stdout``; that module's own checks around each command stay in force.
    """
    global _protect_secret, _move_without_overwrite, _converter, _source_tool
    for hook in (protect_secret, move_without_overwrite, converter, source_tool):
        if hook is not None and not callable(hook):
            raise TypeError("a host hook must be callable")
    if protect_secret is not None:
        _protect_secret = protect_secret
    if move_without_overwrite is not None:
        _move_without_overwrite = move_without_overwrite
    if converter is not None:
        _converter = converter
    if source_tool is not None:
        _source_tool = source_tool


def reset() -> None:
    """Return every hook to the built-in behaviour."""
    global _protect_secret, _move_without_overwrite, _converter, _source_tool
    _protect_secret = None
    _move_without_overwrite = None
    _converter = None
    _source_tool = None


def secret_protector() -> Callable | None:
    return _protect_secret


def file_mover() -> Callable | None:
    return _move_without_overwrite


def converter_locator() -> Callable | None:
    return _converter


def source_tool() -> Callable | None:
    return _source_tool
