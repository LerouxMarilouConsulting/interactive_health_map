"""Tests unitaires, sans base de données."""
import pytest

from app.cache import Cache
from app.projection import mean_retention, retention
from app.referentiel import PLANS, REGIONS, RPPS_CODE_TO_SPECIALTY, SPECIALTIES
from app.scoring import MapQuery, build_map
from app.security import generate_key, hash_secret, secret_matches, split_key

# --- Clés API --------------------------------------------------------------

def test_generated_key_round_trip():
    key, prefix, key_hash = generate_key()
    assert split_key(key) == (prefix, key[len(prefix) + 1:])
    assert secret_matches(key[len(prefix) + 1:], key_hash)
    assert not secret_matches("x" * 43, key_hash)
    # L'empreinte stockée ne contient pas le secret.
    assert key[len(prefix) + 1:] not in key_hash and len(key_hash) == 64


def test_keys_are_unique():
    assert len({generate_key()[0] for _ in range(200)}) == 200


@pytest.mark.parametrize("key", [
    "", "dm_", "dm_12345678", "dm_1234567_" + "a" * 43, "dm_GGGGGGGG_" + "a" * 43,
    "dm_12345678_" + "a" * 42, "xx_12345678_" + "a" * 43, "dm_12345678_" + "a" * 43 + "\n",
    "dm_12345678_" + "a" * 42 + "!",
])
def test_malformed_keys_are_rejected(key):
    assert split_key(key) is None


def test_secret_may_contain_separators():
    secret = "ab_cd-ef" + "x" * 35
    assert split_key(f"dm_0a1b2c3d_{secret}") == ("dm_0a1b2c3d", secret)
    assert hash_secret(secret) == hash_secret(secret)


# --- Projection ------------------------------------------------------------

def test_no_projection_means_everyone_counts():
    assert retention(72, 0) == 1.0
    assert all(mean_retention(s, 0) == 1.0 for s in SPECIALTIES)


def test_retention_decreases_with_horizon_and_age():
    assert 1 > retention(50, 5) > retention(50, 10) > retention(50, 15) > 0
    assert retention(40, 10) > retention(55, 10) > retention(65, 10)
    # Un praticien de 40 ans exerce presque sûrement encore dans 10 ans.
    assert retention(40, 10) > 0.99


def test_mean_retention_is_plausible_and_reproducible():
    values = [mean_retention("generaliste", h) for h in range(16)]
    assert values == sorted(values, reverse=True)
    assert 0.5 < values[10] < 0.9
    # Spécialité plus âgée : érosion plus forte.
    assert mean_retention("gynecologie-medicale", 10) < mean_retention("pediatrie", 10)


# --- Référentiels ----------------------------------------------------------

def test_referentiel_is_consistent():
    assert len(REGIONS) == 18
    codes = [c for s in SPECIALTIES.values() for c in s.rpps_codes]
    assert len(codes) == len(set(codes)) == len(RPPS_CODE_TO_SPECIALTY)
    assert RPPS_CODE_TO_SPECIALTY["SM54"] == "generaliste"
    assert [s.slug for s in SPECIALTIES.values() if s.has_apl] == ["generaliste"]
    assert [p.slug for p in PLANS.values() if p.admin] == ["admin"]
    assert PLANS["free"].allows_specialty("generaliste") and not PLANS["free"].allows_specialty("orl")


# --- Assemblage de la carte ------------------------------------------------

# insee, nom, dép., région, population, lat, lon, n, n_known, known_value
ROWS = [
    ["01001", "A", "01", "84", 1000, 46.0, 5.0, 3, 0, 0.0],
    ["01002", "B", "01", "84", 400, 46.1, 5.1, 1, 0, 0.0],
]
DATA = {"rows": ROWS, "supply": [4, 0, 0.0], "ages": False}


def test_build_map_applies_the_threshold():
    query = MapQuery(specialty="generaliste")
    result = build_map(DATA, query, threshold=2)
    assert [(c["count"], c["value"], c["desert"]) for c in result["communes"]] == [(3, 3.0, False), (1, 1.0, True)]
    assert result["stats"] == {
        "communes": 2, "communes_without_data": 0, "desert_communes": 1,
        "population": 1400, "desert_population": 400, "coverage_pct": 71.4,
        "practitioners": 4, "practitioners_projected": 4.0,
    }
    # Strictement inférieur au seuil : 3 praticiens avec un seuil de 3 n'est pas un désert.
    assert build_map(DATA, query, 3)["communes"][0]["desert"] is False


def test_build_map_projects_without_touching_the_database():
    """Les mêmes données servent tous les horizons tant qu'aucun âge n'est connu."""
    query = MapQuery(specialty="generaliste", years_ahead=10)
    rate = mean_retention("generaliste", 10)
    result = build_map(DATA, query, threshold=2)
    assert result["communes"][0]["value"] == round(3 * rate, 2)
    assert result["stats"]["practitioners_projected"] == round(4 * rate, 1)
    assert result["years_ahead"] == 10


def test_build_map_mixes_known_and_unknown_ages():
    # 3 praticiens dont 1 d'âge connu, qui pèse 0,25 à l'horizon demandé.
    data = {"rows": [["01001", "A", "01", "84", 1000, 46.0, 5.0, 3, 1, 0.25]], "supply": [3, 1, 0.25], "ages": True}
    result = build_map(data, MapQuery(specialty="generaliste", years_ahead=10), 2)
    assert result["communes"][0]["value"] == round(2 * mean_retention("generaliste", 10) + 0.25, 2)


def test_build_map_in_apl_mode_keeps_missing_scores_apart():
    data = {"rows": [["01001", "A", "01", "84", 1000, 46.0, 5.0, None, 0, 3.1],
                     ["01003", "C", "01", "84", 100, 46.2, 5.2, None, 0, None]],
            "supply": [4, 0, 0.0], "ages": False}
    result = build_map(data, MapQuery(specialty="generaliste", mode="apl", years_ahead=10), 2.5)
    assert [(c["value"], c["desert"]) for c in result["communes"]] == [(3.1, False), (None, None)]
    assert result["stats"]["communes_without_data"] == 1 and result["stats"]["population"] == 1000
    assert result["years_ahead"] == 0  # la projection ne s'applique pas à l'APL


def test_build_map_with_no_commune():
    empty = {"rows": [], "supply": [0, 0, 0.0], "ages": False}
    result = build_map(empty, MapQuery(specialty="generaliste"), 2)
    assert result["communes"] == [] and result["stats"]["coverage_pct"] is None


def test_cache_key_depends_only_on_relevant_parameters():
    base = MapQuery(specialty="generaliste", allowed_regions=("76", "84"))
    same = MapQuery(specialty="generaliste", allowed_regions=("84", "76"), minutes=45, transport="walking")
    assert Cache.key(*base.cache_parts()) == Cache.key(*same.cache_parts())

    for other in (
        MapQuery(specialty="pediatrie", allowed_regions=("76", "84")),
        MapQuery(specialty="generaliste", allowed_regions=("76",)),
        MapQuery(specialty="generaliste", allowed_regions=None),
        MapQuery(specialty="generaliste", allowed_regions=("76", "84"), radius_km=11),
        MapQuery(specialty="generaliste", allowed_regions=("76", "84"), region="76"),
        MapQuery(specialty="generaliste", allowed_regions=("76", "84"), mode="apl"),
    ):
        assert Cache.key(*other.cache_parts()) != Cache.key(*base.cache_parts())
    # L'horizon ne compte que lorsque des âges individuels sont connus.
    later = MapQuery(specialty="generaliste", allowed_regions=("76", "84"), years_ahead=5)
    assert Cache.key(*later.cache_parts()) == Cache.key(*base.cache_parts())
    assert (Cache.key(*later.cache_parts(with_horizon=True))
            != Cache.key(*base.cache_parts(with_horizon=True)))
    # Une licence sans région ne partage pas le cache d'une licence nationale.
    assert (Cache.key(*MapQuery(specialty="generaliste", allowed_regions=()).cache_parts())
            != Cache.key(*MapQuery(specialty="generaliste", allowed_regions=None).cache_parts()))
