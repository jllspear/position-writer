import json

from paho.mqtt.client import topic_matches_sub

from .message_buffer import ParsedObjectBuffer
from .parser import MqttParser
from pydantic import ValidationError

from ..settings import settings


class MqttReader:
    def __init__(self, buffer: ParsedObjectBuffer, parsers: dict[str, MqttParser]):
        self.parsers = parsers
        self.buffer = buffer

    def find_parser(self, topic: str) -> MqttParser | None:
        """Parser registered for `topic`: an exact match first, otherwise the
        first configured filter with wildcards (`+`, `#`) that matches it."""
        parser = self.parsers.get(topic)
        if parser is not None:
            return parser
        for topic_filter, parser in self.parsers.items():
            try:
                if topic_matches_sub(topic_filter, topic):
                    return parser
            except ValueError:
                # Invalid filter or topic: it cannot match.
                continue
        return None

    def on_message(self, client, userdata, msg):
        try:
            topic = msg.topic
            if settings.broker.verbose:
                print("Received message on topic {}".format(topic))

            raw = msg.payload.decode("utf-8", errors="replace")
            if settings.broker.verbose:
                print(f"Decoding payload: {repr(raw)}")

            payload = json.loads(raw)

            if settings.broker.verbose:
                print("Received payload {}".format(payload))
            parser = self.find_parser(topic)
            if parser is None:
                print(f"No parser found for topic {topic}")
                return
            parsed_element = parser.parse_message(topic, payload)

            if parsed_element:
                if isinstance(parsed_element, (list, tuple)):
                    for el in parsed_element:
                        if el is not None:
                            self.buffer.add(el)
                else:
                    self.buffer.add(parsed_element)

        except json.JSONDecodeError as e:
            print(f"Failed to decode JSON message: {e}")
            return

        except ValidationError as e:
            print(f"Error processing message: {e}")
            return
