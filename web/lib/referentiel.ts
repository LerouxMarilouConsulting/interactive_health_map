// Miroir de app/referentiel.py (régions et plans). À tenir synchronisé à la main :
// la page Tarifs est statique et ne peut pas interroger l'API au moment du build.

export const REGIONS: Record<string, string> = {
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
};

export interface Plan {
  slug: string;
  label: string;
  price: string;
  period: string;
  audience: string;
  features: string[];
  highlighted?: boolean;
}

// Ne lister ici que ce que le produit fait réellement (voir app/referentiel.py).
export const PLANS: Plan[] = [
  {
    slug: "free",
    label: "Gratuit",
    price: "0 €",
    period: "sans limite de durée",
    audience: "Pour découvrir l'outil sur un territoire.",
    features: ["1 région", "Médecine générale", "Carte par rayon", "Tableau d'exploration", "Sans export, projection ni suivi mensuel"],
  },
  {
    slug: "pro",
    label: "Pro régional",
    price: "290 €",
    period: "par mois",
    audience: "Collectivités, mutuelles régionales, bureaux d'études.",
    features: [
      "1 région",
      "Les 10 spécialités",
      "Carte par rayon",
      "Tableau d'exploration",
      "Suivi mensuel de l'évolution",
      "Projection à 15 ans",
      "Exports CSV, GeoJSON, Shapefile",
    ],
  },
  {
    slug: "ars",
    label: "ARS régionale",
    price: "1 500 €",
    period: "par mois",
    audience: "Agences régionales de santé, conseils départementaux.",
    features: [
      "1 région",
      "Tout le plan Pro",
      "Indicateur APL de la DREES",
      "Isochrones : temps de trajet réel",
    ],
    highlighted: true,
  },
  {
    slug: "multi",
    label: "Multi-régions",
    price: "4 900 €",
    period: "par mois",
    audience: "Acteurs présents sur plusieurs régions.",
    features: ["Plusieurs régions au choix", "Tout le plan ARS"],
  },
  {
    slug: "national",
    label: "National",
    price: "19 900 €",
    period: "par mois",
    audience: "État, fédérations, recherche.",
    features: ["Les 18 régions", "Tout le plan ARS"],
  },
];

export const PLAN_LABELS: Record<string, string> = {
  ...Object.fromEntries(PLANS.map((p) => [p.slug, p.label])),
  admin: "Administrateur",
};
