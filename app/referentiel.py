"""Référentiels métier : régions, spécialités, plans commerciaux.

C'est le seul endroit à modifier pour ajouter une spécialité, corriger un
code RPPS ou faire évoluer l'offre. Tout le reste du code s'y réfère.
"""
from dataclasses import dataclass

# --- Régions (codes INSEE). 18 régions = 18 ARS : 13 en métropole, 5 outre-mer.
REGIONS: dict[str, str] = {
    "11": "Île-de-France",
    "24": "Centre-Val de Loire",
    "27": "Bourgogne-Franche-Comté",
    "28": "Normandie",
    "32": "Hauts-de-France",
    "44": "Grand Est",
    "52": "Pays de la Loire",
    "53": "Bretagne",
    "75": "Nouvelle-Aquitaine",
    "76": "Occitanie",
    "84": "Auvergne-Rhône-Alpes",
    "93": "Provence-Alpes-Côte d'Azur",
    "94": "Corse",
    "01": "Guadeloupe",
    "02": "Martinique",
    "03": "Guyane",
    "04": "La Réunion",
    "06": "Mayotte",
}

# Dans `License.allowed_regions`, signifie « toutes les régions ».
ALL_REGIONS = "*"


# --- Spécialités -----------------------------------------------------------

@dataclass(frozen=True)
class Specialty:
    slug: str
    label: str
    # Codes « savoir-faire » du RPPS (nomenclature ANS TRE_R38-SpecialiteOrdinale)
    # regroupés sous cette spécialité. Une même discipline porte plusieurs codes
    # selon la date et le régime de qualification du praticien.
    rpps_codes: tuple[str, ...]
    # Pyramide d'âge des praticiens en activité (médiane, écart-type), utilisée
    # quand l'année de naissance est inconnue. Ce sont des ORDRES DE GRANDEUR à
    # recaler sur les pyramides DREES détaillées, pas des valeurs officielles.
    age_median: float
    age_sd: float
    # La DREES ne publie l'APL que pour quelques professions ; parmi les
    # spécialités suivies ici, seule la médecine générale est couverte.
    has_apl: bool = False


SPECIALTIES: dict[str, Specialty] = {
    s.slug: s
    for s in (
        Specialty("generaliste", "Médecine générale", ("SM26", "SM53", "SM54"), 51, 12, has_apl=True),
        Specialty("pediatrie", "Pédiatrie", ("SM40",), 49, 11),
        Specialty("gynecologie-medicale", "Gynécologie médicale", ("SM19", "SM52"), 62, 9),
        Specialty("ophtalmologie", "Ophtalmologie", ("SM38", "SM85"), 56, 11),
        Specialty("psychiatrie", "Psychiatrie", ("SM42", "SM43", "SM92", "SM93"), 55, 11),
        Specialty("dermatologie", "Dermatologie", ("SM15",), 54, 11),
        Specialty("cardiologie", "Cardiologie", ("SM04", "SM73"), 53, 11),
        Specialty("rhumatologie", "Rhumatologie", ("SM48",), 54, 11),
        Specialty("orl", "ORL", ("SM34", "SM39"), 54, 11),
        Specialty("radiologie", "Radiologie", ("SM44", "SM74"), 52, 11),
    )
}

RPPS_CODE_TO_SPECIALTY: dict[str, str] = {
    code: s.slug for s in SPECIALTIES.values() for code in s.rpps_codes
}


# --- Modes de calcul et plans ----------------------------------------------

MODES = ("radius", "apl", "isochrone")
# Rayons (km) pour lesquels l'offre accessible est conservée chaque mois.
HISTORY_RADII = (5, 10, 20)
TRANSPORTS = ("driving", "cycling", "walking")


@dataclass(frozen=True)
class Plan:
    slug: str
    label: str
    price: str
    modes: tuple[str, ...]
    all_specialties: bool
    projection: bool
    exports: bool
    admin: bool = False
    # Accès à l'évolution mensuelle des indicateurs (GET /api/history).
    history: bool = True

    def allows_specialty(self, slug: str) -> bool:
        return self.all_specialties or slug == "generaliste"


_FULL = dict(modes=MODES, all_specialties=True, projection=True, exports=True)

PLANS: dict[str, Plan] = {
    p.slug: p
    for p in (
        Plan("free", "Gratuit", "0 €", ("radius",), False, False, False, history=False),
        Plan("pro", "Pro régional", "290 €/mois", ("radius",), True, True, True),
        Plan("ars", "ARS régionale", "1 500 €/mois", **_FULL),
        Plan("multi", "Multi-régions", "4 900 €/mois", **_FULL),
        Plan("national", "National", "19 900 €/mois", **_FULL),
        Plan("admin", "Administrateur", "—", **_FULL, admin=True),
    )
}
