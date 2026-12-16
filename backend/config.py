from pydantic_settings import BaseSettings

class Settings(BaseSettings):
    anthropic_api_key: str
    ocr_model: str = "claude-haiku-5-5"
    grading_model: str = "claude-haiku-5-5"
    escalation_model: str = "claude-sonnet-5-5"
    confidence_threshold: float = 0.75

    class Config:
        env_file = ".env"

settings = Settings()
