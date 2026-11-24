"""Configuration centralisée, lue depuis l'environnement (ou un fichier .env)."""
from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    database_url: str = "postgresql+asyncpg://desertmed:desertmed@localhost:5432/desertmed"
    # Laisser vide pour désactiver le cache (l'API fonctionne sans Redis).
    redis_url: str = "redis://localhost:6379/0"
    # Les données ne changent qu'à l'import, et chaque import vide le cache.
    cache_ttl_seconds: int = 86_400

    # Garde-fou : une requête de carte ne peut pas monopoliser la base.
    statement_timeout_ms: int = 60_000

    # Session du portail web (cookie httpOnly). Mettre false en HTTP local.
    cookie_secure: bool = True
    session_ttl_hours: int = 12

    # Isochrones : "valhalla" (auto-hébergé, sans quota) ou "ors" (OpenRouteService).
    isochrone_provider: str = "valhalla"
    valhalla_url: str = "http://localhost:8002"
    ors_api_key: str = ""
    ors_base_url: str = "https://api.openrouteservice.org"

    # Sources de données publiques (surchargeables, utile si une URL change).
    geocoder_csv_url: str = "https://data.geopf.fr/geocodage/search/csv"
    geo_api_url: str = "https://geo.api.gouv.fr"
    # Jeu de données de l'Annuaire Santé sur data.gouv.fr (fichiers non compressés).
    rpps_dataset_url: str = (
        "https://www.data.gouv.fr/api/1/datasets/annuaire-sante-extractions-des-donnees-en-libre-acces-"
        "des-professionnels-intervenant-dans-le-systeme-de-sante-rpps/"
    )


@lru_cache
def get_settings() -> Settings:
    return Settings()
