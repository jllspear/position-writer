from typing import Optional, Union

from pydantic import BaseModel, model_validator

DEFAULT_PORT = 1883
DEFAULT_TLS_PORT = 8883


# BaseModel (not BaseSettings): values only come from the BROKER__* variables read
# by Settings. A nested BaseSettings would also read unprefixed variables (USERNAME,
# PORT...) and reject unknown BROKER__* keys.
class BrokerSettings(BaseModel):
    url: str
    # If not set: 8883 when tls is enabled, 1883 otherwise
    port: Optional[int] = None
    # Optional: with mutual TLS the client certificate can be the only identity
    username: str = ""
    password: str = ""
    # Optional: leave empty to let the broker/paho generate one
    client_id: str = ""
    topics: Union[list[str], dict[str, str]]
    first_reconnect_delay: int = 1
    reconnect_rate: int = 2
    max_reconnect_count: int = 8
    max_reconnect_delay: int = 180
    recheck_equipment_interval: int = 180
    verbose: bool = False

    # MQTT over TLS. Paths are only read when tls is true.
    tls: bool = False
    # CA used to verify the broker certificate (system CAs if not set)
    tls_ca_cert: Optional[str] = None
    # Client certificate + private key for mutual TLS
    tls_client_cert: Optional[str] = None
    tls_client_key: Optional[str] = None
    # Disables the hostname check of the broker certificate (paho tls_insecure_set).
    # The certificate chain is still verified. Test brokers only.
    tls_insecure: bool = False

    @model_validator(mode="after")
    def apply_tls_defaults(self):
        if self.port is None:
            self.port = DEFAULT_TLS_PORT if self.tls else DEFAULT_PORT
        if self.tls and bool(self.tls_client_cert) != bool(self.tls_client_key):
            raise ValueError(
                "BROKER__TLS_CLIENT_CERT and BROKER__TLS_CLIENT_KEY must be set together"
            )
        return self
