"""Crée le schéma et, si aucune licence n'existe, la première clé administrateur.

    python -m etl.init_db            # schéma + clé admin
    python -m etl.init_db --demo     # ajoute des licences de démonstration
    python -m etl.init_db --schema-only   # schéma seul, aucune clé affichée

Les clés ne sont affichées qu'ici, une seule fois. En cas de perte, supprimer
les lignes de la table `licenses` puis relancer la commande.
"""
import argparse
import asyncio

from sqlalchemy import func, select

from app.database import engine, init_schema, session_scope
from app.models import License
from app.security import generate_key

ADMIN = {"label": "Administrateur", "plan": "admin", "allowed_regions": ["*"]}

# Une licence par offre commerciale, pour essayer le produit en local.
DEMO = [
    {"label": "Démo — Gratuit (Île-de-France)", "plan": "free", "allowed_regions": ["11"]},
    {"label": "Démo — Pro régional (Bretagne)", "plan": "pro", "allowed_regions": ["53"]},
    {"label": "Démo — ARS Occitanie", "plan": "ars", "allowed_regions": ["76"]},
    {"label": "Démo — Multi-régions Sud", "plan": "multi", "allowed_regions": ["75", "76", "84", "93"]},
]


async def create_licenses(profiles: list[dict]) -> list[tuple[dict, str]]:
    created = []
    async with session_scope() as session:
        for profile in profiles:
            api_key, prefix, key_hash = generate_key()
            session.add(License(key_prefix=prefix, key_hash=key_hash, **profile))
            created.append((profile, api_key))
    return created


async def main(demo: bool, schema_only: bool = False) -> None:
    await init_schema()
    print("✓ Schéma à jour")
    if schema_only:
        await engine.dispose()
        return

    async with session_scope() as session:
        existing = await session.scalar(select(func.count()).select_from(License))

    profiles = ([] if existing else [ADMIN]) + (DEMO if demo else [])
    if not profiles:
        print("→ Des licences existent déjà : aucune clé créée.")
    else:
        created = await create_licenses(profiles)
        print("\nClés API créées. Elles ne seront plus jamais affichées : copiez-les maintenant.\n")
        for profile, api_key in created:
            regions = "toutes" if profile["allowed_regions"] == ["*"] else ", ".join(profile["allowed_regions"])
            print(f"  {profile['label']}  [plan {profile['plan']}, régions : {regions}]")
            print(f"    {api_key}\n")
    await engine.dispose()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--demo", action="store_true", help="créer aussi des licences de démonstration")
    parser.add_argument("--schema-only", action="store_true",
                        help="ne créer aucune clé (utilisé par le déploiement automatique)")
    args = parser.parse_args()
    asyncio.run(main(args.demo, args.schema_only))
