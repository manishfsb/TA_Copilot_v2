from pydantic_settings import BaseSettings

class Settings(BaseSettings):
    anthropic_api_key: str
    ocr_model: str = "claude-haiku-5-5"
    grading_model: str = "claude-haiku-5-5"
    escalation_model: str = "claude-sonnet-5-5"
    confidence_threshold: float = 0.75
    # Effort levels (low | medium | high). Haiku 5.5 / Sonnet 5.5 think by default;
    # effort sets how much. Thinking tokens bill as output.
    ocr_effort: str = "low"
    grading_effort: str = "medium"
    # Header text redacted from solution sets by scripts/redact_solution_sets.py
    course_title: str = ""
    # Eval traces: one JSONL file per run under this folder. Empty turns tracing off.
    trace_dir: str = "./traces"

    class Config:
        env_file = ".env"

settings = Settings()
