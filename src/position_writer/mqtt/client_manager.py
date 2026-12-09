import os
import time
from collections import defaultdict
from concurrent.futures.thread import ThreadPoolExecutor
from typing import Callable

import paho.mqtt.client as mqtt

from ..settings.broker import BrokerSettings


class MqttClientManager:
    def __init__(
        self, settings: BrokerSettings, topics: list[str], on_message: Callable, on_message_threads: int
    ):
        self._id = 0
        self.topics = topics
        self.on_message = on_message
        self.settings = settings
        self.client = self._new_client()
        self.pending_subscriptions = defaultdict(str)
        self.executor = ThreadPoolExecutor(max_workers=max(1, on_message_threads))

    def _new_client(self) -> mqtt.Client:
        return mqtt.Client(
            mqtt.CallbackAPIVersion.VERSION2, client_id=self.settings.client_id
        )

    def _configure_tls(self):
        files = {
            "BROKER__TLS_CA_CERT": self.settings.tls_ca_cert,
            "BROKER__TLS_CLIENT_CERT": self.settings.tls_client_cert,
            "BROKER__TLS_CLIENT_KEY": self.settings.tls_client_key,
        }
        for name, path in files.items():
            if path and not os.path.isfile(path):
                raise FileNotFoundError(f"{name}: file not found: {path}")

        # Broker certificate and hostname are verified (paho defaults)
        self.client.tls_set(
            ca_certs=self.settings.tls_ca_cert or None,
            certfile=self.settings.tls_client_cert or None,
            keyfile=self.settings.tls_client_key or None,
        )
        if self.settings.tls_insecure:
            # Hostname check off, certificate chain still verified: test brokers only
            print(
                f"WARNING: BROKER__TLS_INSECURE is set, the hostname of {self.settings.url} is not verified"
            )
            self.client.tls_insecure_set(True)

    def on_connect(self, client, userdata, flags, reason_code, properties):
        if reason_code == 0:
            print(f"Connected to {self.settings.url} MQTT Broker !")
        else:
            print(
                f"Failed to connect to server {self.settings.url}, return code {reason_code}"
            )

    def connect(self):
        self._id += 1

        if self.client:
            self.client.loop_stop()
            self.client = self._new_client()

        self.client.enable_logger()
        self.client.on_connect = self.on_connect
        self.client.on_disconnect = self.on_disconnect
        if self.settings.username:
            self.client.username_pw_set(
                self.settings.username, self.settings.password
            )
        if self.settings.tls:
            self._configure_tls()
        self.client.connect(self.settings.url, self.settings.port)

    def on_disconnect(self, client, userdata, flags, reason_code, properties):
        print(f"{self.settings.url} disconnected with result code: {reason_code}")

        reconnect_count = 0
        reconnect_delay = self.settings.first_reconnect_delay
        while reconnect_count < self.settings.max_reconnect_count:
            print(f"{self.settings.url} reconnecting in {reconnect_delay} seconds...")
            time.sleep(reconnect_delay)

            try:
                self.connect()
                self.subscribe()
                print(f"{self.settings.url} reconnected successfully!")
                self.client.loop_forever()
                return
            except Exception as err:
                print(
                    f"{self.settings.url} reconnect failed with error {err}. Retrying..."
                )

            reconnect_delay *= self.settings.reconnect_rate
            reconnect_delay = min(reconnect_delay, self.settings.max_reconnect_delay)
            reconnect_count += 1
        print(
            f"{self.settings.url} reconnect failed after {reconnect_count} attempts. Exiting..."
        )
        self.client.loop_stop()

    def on_subscribe(self, client, userdata, mid, reason_code_list, properties):
        topic = self.pending_subscriptions.pop(mid)

        if reason_code_list[0].is_failure:
            print(f"Failed to connect to {topic} on {self.settings.url}")
            return
        print(
            f"Connected to topic {topic} on {self.settings.url} MQTT Broker! You be granted the following QoS: {reason_code_list[0].value}"
        )

    def subscribe(self):
        self.client.on_message = self.process_on_message
        self.client.on_subscribe = self.on_subscribe
        for topic in self.topics:
            result, mid = self.client.subscribe(topic)
            self.pending_subscriptions[mid] = topic

    def process_on_message(self, client, userdata, msg):
        self.executor.submit(self.on_message, client, userdata, msg)

    def loop_forever(self):
        self.client.loop_forever()
