"""JSON-compatible immutable collections with detached deep-copy semantics."""
from __future__ import annotations

import copy
from typing import Any


def _blocked(*args: Any, **kwargs: Any) -> None:
    raise TypeError("Experiment definitions are immutable")


class FrozenList(list):
    __setitem__ = __delitem__ = __iadd__ = __imul__ = _blocked
    append = clear = extend = insert = pop = remove = reverse = sort = _blocked

    def __deepcopy__(self, memo: dict) -> list:
        return [copy.deepcopy(v, memo) for v in self]


class FrozenDict(dict):
    __setitem__ = __delitem__ = __ior__ = _blocked
    clear = pop = popitem = setdefault = update = _blocked

    def __deepcopy__(self, memo: dict) -> dict:
        return {k: copy.deepcopy(v, memo) for k, v in self.items()}


def freeze(value: Any) -> Any:
    if isinstance(value, dict):
        return FrozenDict({k: freeze(v) for k, v in value.items()})
    if isinstance(value, (list, tuple)):
        return FrozenList(freeze(v) for v in value)
    if isinstance(value, set):
        return frozenset(value)
    return value
