from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass
from typing import Any

import numpy as np


@dataclass
class McPowerFlowMethodResult:
    elapsed: float
    iterations: int
    converged: bool
    error: float
    x: np.ndarray
    residual: np.ndarray
    net: Any


class PfFormulationTemplate(ABC):
    def __init__(self) -> None:
        self.error: float = 1e20
        self.converged: bool = False
        self._x: np.ndarray | None = None
        self._f: np.ndarray | None = None

    @abstractmethod
    def var2x(self) -> np.ndarray:
        raise NotImplementedError

    @abstractmethod
    def update(self, x: np.ndarray, update_controls: bool = False):
        raise NotImplementedError

    @abstractmethod
    def Jacobian(self):
        raise NotImplementedError

    @abstractmethod
    def get_solution(self, elapsed: float, iterations: int) -> McPowerFlowMethodResult:
        raise NotImplementedError
