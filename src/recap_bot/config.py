from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env", env_file_encoding="utf-8", case_sensitive=False
    )

    bot_token: str
    groq_api_key: str
    default_model: str = "groq/llama-3.3-70b-versatile"
    db_path: str = "data/recap.db"
    max_recap_messages: int = 1000
    message_retention_days: int = 30
    elevenlabs_api_key: str | None = None
    elevenlabs_voice_id: str | None = None
    tts_monthly_char_limit: int = 10000


settings = Settings()
