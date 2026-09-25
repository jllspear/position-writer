from pydantic_settings import BaseSettings


class DatabaseSettings(BaseSettings):
    provider: str
    dialect: str
    host: str
    port: int
    user: str
    password: str
    database: str
    client_name: str
    echo: bool

    pool_size: int = 5
    max_overflow: int = 10
    pool_timeout: int = 15
    pool_pre_ping: bool = True
    pool_recycle: int = 1800
