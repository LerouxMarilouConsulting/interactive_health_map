"""Projection démographique : quelle part des praticiens exercera encore dans N ans ?

Modèle de départ en retraite : la probabilité d'être encore en activité à
l'âge `a` suit une courbe logistique S(a) = 1 / (1 + exp((a − μ) / σ)),
avec μ = 67 ans (âge médian de cessation) et σ = 2,5 ans.

Un praticien présent dans le RPPS exerce aujourd'hui. Ce qu'on cherche est donc
une probabilité conditionnelle : exercer encore dans `h` ans SACHANT qu'on
exerce maintenant, soit S(a + h) / S(a). Elle vaut 1 pour h = 0 : la carte
« aujourd'hui » compte chaque praticien pour un.

Quand l'âge est inconnu (RPPS en accès libre), on prend l'espérance de ce
rapport sur la pyramide d'âge de la spécialité.

μ, σ et les pyramides sont des hypothèses de travail, à recaler sur les
données DREES avant tout usage en appui d'une décision.
"""
import math
from functools import cache

from app.referentiel import SPECIALTIES

RETIREMENT_MU = 67.0
RETIREMENT_SIGMA = 2.5
MAX_HORIZON = 15

# Bornes d'âge des praticiens en activité.
AGE_MIN, AGE_MAX = 27.0, 80.0


def survival(age: float) -> float:
    return 1.0 / (1.0 + math.exp((age - RETIREMENT_MU) / RETIREMENT_SIGMA))


def retention(age: float, years_ahead: int) -> float:
    """P(exerce encore dans `years_ahead` ans | exerce aujourd'hui à `age`)."""
    return survival(age + years_ahead) / survival(age)


@cache
def mean_retention(specialty: str, years_ahead: int) -> float:
    """Rétention moyenne d'une spécialité quand l'âge individuel est inconnu.

    Intégration numérique sur une loi normale tronquée à [AGE_MIN, AGE_MAX] :
    résultat exact et reproductible, sans tirage aléatoire.
    """
    if years_ahead == 0:
        return 1.0
    spec = SPECIALTIES[specialty]
    steps = 400
    width = (AGE_MAX - AGE_MIN) / steps
    total = weight_sum = 0.0
    for i in range(steps):
        age = AGE_MIN + (i + 0.5) * width
        weight = math.exp(-0.5 * ((age - spec.age_median) / spec.age_sd) ** 2)
        total += weight * retention(age, years_ahead)
        weight_sum += weight
    return total / weight_sum
