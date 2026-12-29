"""Placeholder so the Linux tray classes can be defined on Windows."""

import types


def _decorator(*_args, **_kwargs):
    return lambda fn: fn


class Object:
    def __init__(self, *_args):
        pass


service = types.SimpleNamespace(Object=Object, method=_decorator, signal=_decorator)
DBusException = Exception
