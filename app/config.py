# app/config.py
import os
from pydantic_settings import BaseSettings
from dotenv import load_dotenv

load_dotenv()

class Settings(BaseSettings):
    TELEGRAM_API_ID: int
    TELEGRAM_API_HASH: str
    TELEGRAM_PHONE_NUMBER: str
    AI_API_KEY: str
    AI_MODEL: str = "gemini-pro"
    AI_RPM: int = 60
    AI_INPUT_COST_PER_TOKEN: float = 0.0000001
    AI_OUTPUT_COST_PER_TOKEN: float = 0.0000003
    TELEGRAM_SEARCH_ALIASES: str = "seksyen:sec,sect,sek;jalan:jln,jln."
    DATABASE_URL: str = "sqlite:///./telesearch.db"

    class Config:
        env_file = ".env"
        extra = "ignore"

settings = Settings()