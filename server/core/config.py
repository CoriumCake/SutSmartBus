from pydantic_settings import BaseSettings
from pydantic import MongoDsn
from typing import Optional

class Settings(BaseSettings):
    MONGODB_URL: MongoDsn = "mongodb://localhost:27017/sut_smart_bus"
    
    MQTT_BROKER_HOST: str = "localhost"
    MQTT_BROKER_PORT: int = 1883
    MQTT_USERNAME: Optional[str] = None
    MQTT_PASSWORD: Optional[str] = None
    
    # Timezone
    TZ: str = "Asia/Bangkok"
    
    # OTA Firmware Directory
    FIRMWARE_DIR: str = "firmware"
    
    # Security Settings
    # Protected API requests must include the X-API-Key header.
    # Public mobile read/user endpoints remain unauthenticated.
    # If API_SECRET_KEY is empty, protected endpoints are rejected (fail closed)
    # unless ALLOW_INSECURE_DEV=true is set for local development.
    API_SECRET_KEY: Optional[str] = None
    ALLOW_INSECURE_DEV: bool = False
    RING_COMMAND_SECRET: Optional[str] = None
    # No default: admin login is disabled until ADMIN_PASSWORD is set.
    ADMIN_PASSWORD: Optional[str] = None
    
    # Maximum firmware file size (2MB default - ESP32 typically < 1.5MB)
    MAX_UPLOAD_SIZE: int = 2 * 1024 * 1024  # 2MB in bytes
    
    # CORS allowed origins (comma-separated). Empty means no cross-origin
    # browser access; "*" must be set explicitly to allow all origins.
    CORS_ORIGINS: str = ""
    
    # Rate limiting (requests per minute)
    RATE_LIMIT_PER_MINUTE: int = 60

    # Logging
    LOG_LEVEL: str = "INFO"

    # OTA Settings
    # Server address advertised to devices when LAN IP detection fails.
    OTA_FALLBACK_IP: str = ""
    OTA_PUBLIC_BASE_URL: Optional[str] = None
    
    # Database Settings
    DB_FILE: str = "bus_passengers.db"

    # Default fallback bus location used when a device comes online without GPS data yet.
    DEFAULT_BUS_LAT: float = 14.878001729445229
    DEFAULT_BUS_LON: float = 102.02142930035654
    RESET_PASSENGER_COUNT_AT_TERMINAL_STOP: bool = True

    class Config:
        env_file = ".env"
        extra = "ignore"  # Allow extra fields in .env

settings = Settings()


