from abc import ABC, abstractmethod
from typing import TypeVar, Generic, Any

T = TypeVar("T")


class MqttParser(Generic[T], ABC):
    @abstractmethod
    def parse(self, payload: Any) -> T:
        pass

    def parse_message(self, topic: str, payload: Any) -> T:
        return self.parse(payload)
