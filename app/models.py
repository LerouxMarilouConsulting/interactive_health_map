"""Modèles ORM. Toutes les géométries sont en WGS84 (SRID 4326)."""
from datetime import date, datetime

from geoalchemy2 import Geometry
from sqlalchemy import Computed, Date, DateTime, Float, ForeignKey, Integer, String, func
from sqlalchemy.dialects.postgresql import ARRAY
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base

TZDateTime = DateTime(timezone=True)


class Commune(Base):
    __tablename__ = "communes"

    insee: Mapped[str] = mapped_column(String(5), primary_key=True)
    name: Mapped[str] = mapped_column(String(150))
    departement: Mapped[str] = mapped_column(String(3), index=True)
    region: Mapped[str] = mapped_column(String(2), index=True)
    population: Mapped[int] = mapped_column(Integer, server_default="0")
    geom: Mapped[object] = mapped_column(Geometry("MULTIPOLYGON", srid=4326, spatial_index=True))
    centroid: Mapped[object] = mapped_column(Geometry("POINT", srid=4326, spatial_index=False))


class Practitioner(Base):
    """Un lieu d'exercice d'un praticien (une ligne par praticien × adresse)."""
    __tablename__ = "practitioners"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    # Empreinte de (RPPS, spécialité, adresse) : clé d'upsert de l'ETL.
    site_key: Mapped[str] = mapped_column(String(32), unique=True)
    rpps: Mapped[str] = mapped_column(String(20), index=True)
    last_name: Mapped[str] = mapped_column(String(100))
    first_name: Mapped[str] = mapped_column(String(100))
    # Slug de app.referentiel.SPECIALTIES ; le code RPPS d'origine est conservé.
    specialty: Mapped[str] = mapped_column(String(30))
    rpps_code: Mapped[str] = mapped_column(String(10))
    address: Mapped[str] = mapped_column(String(300))
    postal_code: Mapped[str] = mapped_column(String(5))
    city: Mapped[str] = mapped_column(String(150))
    insee: Mapped[str | None] = mapped_column(String(5), ForeignKey("communes.insee"), index=True)
    # Indexée par spécialité : voir app.database.specialty_index_ddl.
    geom: Mapped[object] = mapped_column(Geometry("POINT", srid=4326, spatial_index=False))
    # Coordonnées dupliquées en nombres simples, tenues à jour par PostgreSQL :
    # le calcul de distance de la carte les lit sans décoder la géométrie.
    lon: Mapped[float] = mapped_column(Float, Computed("ST_X(geom)", persisted=True))
    lat: Mapped[float] = mapped_column(Float, Computed("ST_Y(geom)", persisted=True))
    # Score de géocodage (0 à 1) ; 0 = repli sur le centre de la commune.
    geocoding_score: Mapped[float] = mapped_column(Float, server_default="0")
    # Présente uniquement dans le RPPS à accès restreint (habilitation ANS).
    birth_year: Mapped[int | None] = mapped_column(Integer)
    updated_at: Mapped[datetime] = mapped_column(TZDateTime, server_default=func.now())


class AccessScore(Base):
    """Indicateur APL de la DREES, par commune et spécialité."""
    __tablename__ = "access_scores"

    insee: Mapped[str] = mapped_column(String(5), ForeignKey("communes.insee"), primary_key=True)
    specialty: Mapped[str] = mapped_column(String(30), primary_key=True)
    apl: Mapped[float] = mapped_column(Float)
    # Un jeu de scores par millésime : la carte utilise le plus récent, les
    # précédents servent à l'évolution.
    year: Mapped[int] = mapped_column(Integer, primary_key=True)


class CommuneIsochrone(Base):
    """Zone atteignable depuis le centre d'une commune en N minutes."""
    __tablename__ = "commune_isochrones"

    insee: Mapped[str] = mapped_column(String(5), ForeignKey("communes.insee"), primary_key=True)
    transport: Mapped[str] = mapped_column(String(10), primary_key=True)
    minutes: Mapped[int] = mapped_column(Integer, primary_key=True)
    geom: Mapped[object] = mapped_column(Geometry("MULTIPOLYGON", srid=4326, spatial_index=False))
    computed_at: Mapped[datetime] = mapped_column(TZDateTime, server_default=func.now())


class License(Base):
    """Licence d'accès : une clé API et son périmètre de régions.

    La clé complète n'est jamais stockée. On garde son préfixe public (qui
    sert à la retrouver) et l'empreinte SHA-256 de son secret.
    """
    __tablename__ = "licenses"

    key_prefix: Mapped[str] = mapped_column(String(11), primary_key=True)
    key_hash: Mapped[str] = mapped_column(String(64))
    label: Mapped[str] = mapped_column(String(200))
    plan: Mapped[str] = mapped_column(String(20))
    allowed_regions: Mapped[list[str]] = mapped_column(ARRAY(String(2)))
    contact_email: Mapped[str | None] = mapped_column(String(200))
    active: Mapped[bool] = mapped_column(default=True, server_default="true")
    created_at: Mapped[datetime] = mapped_column(TZDateTime, server_default=func.now())
    expires_at: Mapped[datetime | None] = mapped_column(TZDateTime)
    rotated_from: Mapped[str | None] = mapped_column(String(11))


class AuditLog(Base):
    """Journal des actions d'administration (création, rotation, révocation)."""
    __tablename__ = "audit_log"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    at: Mapped[datetime] = mapped_column(TZDateTime, server_default=func.now(), index=True)
    actor: Mapped[str] = mapped_column(String(11))
    action: Mapped[str] = mapped_column(String(20))
    target: Mapped[str | None] = mapped_column(String(11))
    details: Mapped[str | None] = mapped_column(String(500))


class DataSource(Base):
    """Dernier import réussi de chaque source : sert à afficher la fraîcheur des données."""
    __tablename__ = "data_sources"

    name: Mapped[str] = mapped_column(String(30), primary_key=True)
    imported_at: Mapped[datetime] = mapped_column(TZDateTime, server_default=func.now())
    # Date de publication par la source, quand elle est connue.
    source_date: Mapped[date | None] = mapped_column(Date)
    rows: Mapped[int] = mapped_column(Integer)
    details: Mapped[str | None] = mapped_column(String(300))


class IndicatorHistory(Base):
    """Photo mensuelle de l'offre de soins, par commune et par spécialité.

    Chaque import du RPPS remplace les praticiens : sans cette table, on ne
    pourrait pas dire comment un territoire évolue. Une ligne absente signifie
    « aucun praticien à moins de 20 km ce mois-là ».
    """
    __tablename__ = "indicator_history"

    month: Mapped[date] = mapped_column(Date, primary_key=True)       # premier jour du mois
    insee: Mapped[str] = mapped_column(String(5), primary_key=True)
    specialty: Mapped[str] = mapped_column(String(30), primary_key=True)
    local: Mapped[int] = mapped_column(Integer)          # praticiens installés dans la commune
    within_5km: Mapped[int] = mapped_column(Integer)     # à vol d'oiseau du centre de la commune
    within_10km: Mapped[int] = mapped_column(Integer)
    within_20km: Mapped[int] = mapped_column(Integer)


class IsochroneHistory(Base):
    """Photo mensuelle en temps de trajet : praticiens atteignables depuis la commune.

    Une ligne par isochrone précalculée (transport, durée). Ligne absente = zéro.
    """
    __tablename__ = "isochrone_history"

    month: Mapped[date] = mapped_column(Date, primary_key=True)
    insee: Mapped[str] = mapped_column(String(5), primary_key=True)
    specialty: Mapped[str] = mapped_column(String(30), primary_key=True)
    transport: Mapped[str] = mapped_column(String(10), primary_key=True)
    minutes: Mapped[int] = mapped_column(Integer, primary_key=True)
    reachable: Mapped[int] = mapped_column(Integer)
