from typing import Protocol


class Invocation(Protocol):
    def get_remaining_time_in_millis(self) -> int: ...
