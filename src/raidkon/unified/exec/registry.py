from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

from .process import ProcessPipes
from .response import ExecuteResponse

if TYPE_CHECKING:
    from .execute import ExecuteSpec, Option


@dataclass(slots=True)
class ExecuteRegisterResult:
    captured: bool
    spec: "ExecuteSpec | None" = None
    option: "Option | None" = None
    response: ExecuteResponse | None = None

    @staticmethod
    def pass_() -> "ExecuteRegisterResult":
        return ExecuteRegisterResult(False)

    @staticmethod
    def with_(spec: "ExecuteSpec | None" = None, option: "Option | None" = None):
        return ExecuteRegisterResult(False, spec=spec, option=option)

    @staticmethod
    def intercepted(response: ExecuteResponse) -> "ExecuteRegisterResult":
        return ExecuteRegisterResult(True, response=response)


class ExecuteRegistry:
    def prepareCommand(self, spec: "ExecuteSpec", option: "Option") -> ExecuteRegisterResult:
        return ExecuteRegisterResult.pass_()

    def dispatchedCommand(
        self, spec: "ExecuteSpec", option: "Option", pipes: ProcessPipes
    ) -> None:
        return


class HookExecuteRegistry(ExecuteRegistry):
    def __init__(
        self,
        prepare=None,
        dispatched=None,
    ) -> None:
        self._prepare = prepare
        self._dispatched = dispatched

    def prepareCommand(self, spec: "ExecuteSpec", option: "Option") -> ExecuteRegisterResult:
        if self._prepare is None:
            return ExecuteRegisterResult.pass_()
        return self._prepare(spec, option)

    def dispatchedCommand(
        self, spec: "ExecuteSpec", option: "Option", pipes: ProcessPipes
    ) -> None:
        if self._dispatched is not None:
            self._dispatched(spec, option, pipes)


registries: list[ExecuteRegistry] = []


def register_registry(registry: ExecuteRegistry) -> None:
    registries.append(registry)


def clear_registries() -> None:
    registries.clear()
