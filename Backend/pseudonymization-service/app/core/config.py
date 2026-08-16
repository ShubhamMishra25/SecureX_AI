from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_prefix="PSEUDO_", extra="ignore")

    app_name: str = "pseudonymization-service"
    environment: str = "development"
    log_level: str = "INFO"

    database_url: str = "postgresql+psycopg://pseudo:pseudo@localhost:5432/pseudonymization"

    spacy_model: str = "en_core_web_lg"
    ner_confidence_threshold: float = 0.5

    fuzzy_match_threshold: int = 85
    ambiguous_match_margin: float = 5.0
    contextual_confidence_floor: float = 0.6
    context_embedding_model: str = "all-MiniLM-L6-v2"

    alias_cache_ttl: float = 30.0
    exact_only_entity_types: frozenset = frozenset(
        {
            "EMAIL",
            "PHONE",
            "EMPLOYEE_ID",
            "CUSTOMER_ID",
            "PROJECT_CODE",
            "PAN_NUMBER",
            "SSN",
            "ACCOUNT_NUMBER",
            "GSTIN",
            "INVOICE",
            "MONEY",
            "DATE",
        }
    )

    encryption_key: str = ""

    mask_placeholder: str = "[REDACTED]"

    entity_type_prefixes: dict[str, str] = {
        "PERSON": "EMPLOYEE",
        "ORG": "ORG",
        "GPE": "LOCATION",
        "LOC": "LOCATION",
        "MONEY": "MONEY",
        "DATE": "DATE",
        "EMAIL": "EMAIL",
        "PHONE": "PHONE",
        "EMPLOYEE_ID": "EMPLOYEE",
        "CUSTOMER_ID": "CUSTOMER",
        "PROJECT_CODE": "PROJECT",
        "PAN_NUMBER": "PAN",
        "ACCOUNT_NUMBER": "ACCOUNT",
        "SSN": "SSN",
        "GSTIN": "GSTIN",
        "INVOICE": "INVOICE",
    }


@lru_cache
def get_settings() -> Settings:
    return Settings()


settings = get_settings()
