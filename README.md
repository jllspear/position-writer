# Position Writer

Writer from MQTT to PostgreSQL - Bridge between MQTT topics and corresponding database tables.

## Customisation

### Modules to feed the lib
- `models` - Models SQLModel
- `parser` - Parsers et validators

### Example : Model + Parser

**Modèle de base de données**:

```python
class DevicePosition(SQLModel, table=True):
    __tablename__ = "device_position"
    id: Optional[int] = Field(default=None, primary_key=True)
    ip: str = Field(default=None, max_length=50)
    base_station: str = Field(default=None, max_length=10)
    date: float = Field(default=None, sa_column=Column(Numeric()))
    coordinates: str = Field(default=None, sa_column=Column(Geometry("POINT", srid=4326)))
```

**Parser + Validateur**:

```python
class DevicePositionParser(MqttParser[DevicePosition]):
    def parse(self, payload: any) -> Optional[DevicePosition]:
        validated_data = DevicePositionValidator(**payload)
        coordinates_wkt = f"POINT({validated_data.lon} {validated_data.lat})"
        
        return DevicePosition(
            ip=validated_data.ip,
            base_station=validated_data.base_station,
            date=validated_data.date,
            coordinates=coordinates_wkt
        )

class DevicePositionValidator(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, validate_assignment=True)
    
    ip: str = Field(..., max_length=50, pattern=r'^(?:[0-9]{1,3}\.){3}[0-9]{1,3}$|^[a-zA-Z0-9\-\.]+$')
    base_station: str = Field(..., max_length=10)
    date: Optional[float] = Field(None, ge=0)
    lat: float = Field(..., ge=-90, le=90)
    lon: float = Field(..., ge=-180, le=180)
    
    @field_validator('date', mode='before')
    @classmethod
    def validate_date(cls, v):
        if v is None or isinstance(v, (int, float)):
            return float(v) if v is not None else v
        if isinstance(v, str):
            try:
                return float(v)
            except ValueError:
                raise ValueError('Date must be a numeric timestamp')
        return v
```

## Configuration

Linking MQTT topics and parsers with an environment variable :

```bash
BROKER__TOPICS={"device_log":"DeviceLogParser","device_position":"DevicePositionParser"}
```

A topic can be an MQTT filter with wildcards (`+` for one level, `#` for all
remaining levels), since `0.2.2`:

```bash
BROKER__TOPICS={"devices/+/position":"DevicePositionParser","devices/logs/#":"DeviceLogParser"}
```

An exact topic takes precedence over a filter; when several filters match the
same message, the first one in `BROKER__TOPICS` is used. A parser only receives
the payload through `parse(payload)`. To also get the topic the message was
published on, override `parse_message(topic, payload)`, which calls
`parse(payload)` by default.

### Create alambic repo (Optional)

- `alembic.versions` - database migration

## Tests MQTT

**Topic `device_position`** :
```json
{
  "ip": "123.321.111",
  "base_station": "CAP",
  "date": "123",
  "lat": "44.8488",
  "lon": "-0.67390"
}
```

**Topic `device_log`** :
```json
{
  "ip": "123.321.111",
  "log": "test_log"
}
```

## .env (local testing)
```markdown
# -------------------------
# Database Settings
# -------------------------
DATABASE__PROVIDER=postgresql
DATABASE__DIALECT=psycopg
DATABASE__HOST=localhost
DATABASE__PORT=5432
DATABASE__USER=rockwool
DATABASE__PASSWORD=
DATABASE__DATABASE=
DATABASE__CLIENT_NAME=rockwool-broker
DATABASE__ECHO=false

# -------------------------
# Broker Settings
# -------------------------
BROKER__URL=localhost
BROKER__PORT=1883
BROKER__USERNAME=geobin
BROKER__PASSWORD=

BROKER__TOPICS={"device_log":"DeviceLogParser","device_position":"DevicePositionParser"}

BROKER__FIRST_RECONNECT_DELAY=1
BROKER__RECONNECT_RATE=2
BROKER__MAX_RECONNECT_COUNT=8
BROKER__MAX_RECONNECT_DELAY=180
BROKER__RECHECK_EQUIPMENT_INTERVAL=180
BROKER__VERBOSE=true

```

# Standalone mode

The writer can be deployed as a standalone app with the image ``jllspear/mqtt-writer``.
An example can be found in ``test/docker-compose.yml``

Paired with a Postgres database, it will automatically create a schema named ``writer`` and an object named ``generic_payload`` through its own alembic.

````
GenericPayload:
    id
    topic
    payload
    created_at
````

It can be paired with another writer using this app as a lib on the same database and using a different alembic versioning.

The main difference with using the app as standalone is these two properties:
```
      - BROKER__TOPICS=["topic_0", "topic_1"]
      - STANDALONE=true
```
The ``BROKER__TOPICS`` becomes a simple list instead of a dictionary.
Wildcards are accepted here too (`["devices/#"]`): the `topic` column then
holds the topic each message was published on, not the filter.

## MQTT over TLS

TLS is enabled with one environment variable, in library and standalone mode:

```bash
BROKER__TLS=true
# Optional: when BROKER__PORT is not set, 8883 is used with TLS and 1883 without
#BROKER__PORT=8883
# CA that signed the broker certificate (system CAs if not set)
BROKER__TLS_CA_CERT=/certs/ca.crt
# Mutual TLS: client certificate + private key (to set together)
BROKER__TLS_CLIENT_CERT=/certs/client/client_cert.crt
BROKER__TLS_CLIENT_KEY=/certs/client/client_private.key
# Optional: unique client id on the broker
BROKER__CLIENT_ID=my-writer
# Optional, test brokers only: skip the hostname check of the broker certificate
#BROKER__TLS_INSECURE=true
```

- The broker certificate **and its hostname** are verified: `BROKER__URL` must be an address carried by the broker certificate.
- `BROKER__TLS_INSECURE=true` (default `false`) disables the hostname check only, through paho `tls_insecure_set`: the certificate must still be signed by the trusted CA, but any certificate of that CA is accepted whatever the address. It is meant for a test broker reached by an IP address its certificate does not carry. Do not use it in production.
- `BROKER__USERNAME` / `BROKER__PASSWORD` are optional: leave them empty when the client certificate is the identity.
- The certificate files are not part of the image: mount them as read-only volumes. It is the consuming project that owns the certificates and gives their paths through these variables. Never commit a private key.

``test/docker-compose.yml`` runs the standalone writer against a local Mosquitto in mutual TLS (port 8883). It expects the broker kit in ``certificats/`` at the repository root (git-ignored): ``ca.crt``, ``client_certs/client_cert.crt``, ``client_certs/client_private.key``. The local broker has its own server certificate (``test/mqtt/certs``, local test CA) and uses the kit ``ca.crt`` to authenticate the client.

```bash
docker compose -f test/docker-compose.yml up -d --build
```

## Build & Tag

```bash
docker buildx build --platform linux/amd64 -t registry.optimaize.fr/jllspear/mqtt-writer:0.0.1 --load .
```

## Push to registry
```bash
docker buildx build --platform linux/amd64 -t registry.optimaize.fr/jllspear/mqtt-writer:0.0.1 --push .
docker buildx build --platform linux/amd64 -t registry.optimaize.fr/jllspear/mqtt-writer:0.0.1 -t registry.optimaize.fr/jllspear/mqtt-writer:latest --push .

```