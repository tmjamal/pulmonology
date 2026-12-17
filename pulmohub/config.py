from pydantic_settings import BaseSettings

class Settings(BaseSettings):
    db_url: str = "sqlite+aiosqlite:///./pulmohub.db"
    evidence_dir: str = "./evidence"
    fhir_base: str = "http://localhost:8000/fhir"
    outbox_dir: str = "./outbox"
    log_level: str = "INFO"

    class Config:
        env_prefix = "PULMOHUB_"
        env_file = ".env"

settings = Settings()
