"""Lets other programs on this computer drive the player. The page in the Vinyl window owns the
queue and the playing state, so a command waits here until the page collects it (it long-polls,
as it does for the phone remote) and answers with how the player then looks."""

import itertools
import threading

_signal = threading.Condition()
_numbers = itertools.count(1)
_pending: list = []
_waiting: set = set()
_replies: dict = {}


def send(command: dict, timeout: float = 15):
    """The player's state after `command`, or None if no window answered."""
    with _signal:
        number = next(_numbers)
        item = {**command, "n": number}
        _pending.append(item)
        _waiting.add(number)
        _signal.notify_all()
        _signal.wait_for(lambda: number in _replies, timeout)
        _waiting.discard(number)
        if item in _pending:
            _pending.remove(item)  # nobody took it: it must not run later
        return _replies.pop(number, None)


def take(timeout: float) -> list:
    with _signal:
        _signal.wait_for(lambda: _pending, timeout)
        commands = list(_pending)
        _pending.clear()
        return commands


def answer(number, state) -> None:
    with _signal:
        if number in _waiting:
            _replies[number] = state
            _signal.notify_all()
