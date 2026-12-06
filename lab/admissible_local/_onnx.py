from __future__ import annotations

from collections.abc import Sequence
from typing import Any, Protocol

import numpy as np
from numpy.typing import NDArray

FloatArray = NDArray[np.floating[Any]]


class Encoding(Protocol):
    @property
    def ids(self) -> list[int]: ...

    @property
    def offsets(self) -> list[tuple[int, int]]: ...

    @property
    def attention_mask(self) -> list[int]: ...


class Tokenizer(Protocol):
    def encode(self, text: str, *, add_special_tokens: bool) -> Encoding: ...
    def encode_batch(self, texts: list[str]) -> Sequence[Encoding]: ...


class ModelInput(Protocol):
    @property
    def name(self) -> str: ...


class InferenceSession(Protocol):
    def get_inputs(self) -> Sequence[ModelInput]: ...
    def run(self, outputs: None, inputs: dict[str, NDArray[np.int64]]) -> Sequence[FloatArray]: ...
