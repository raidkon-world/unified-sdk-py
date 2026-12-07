from __future__ import annotations


class ExecError(Exception):
    pass


class CommandError(ExecError):
    pass


class TimeoutError(ExecError):
    pass
