"""Clés API : génération, découpage, empreinte.

Format : `dm_<8 hex>_<43 caractères>`.
- `dm_<8 hex>` est le préfixe public : stocké en clair, il identifie la licence.
- la suite est le secret (256 bits d'aléa) : seule son empreinte SHA-256 est
  stockée. La clé complète n'est montrée qu'une fois, à la création.

Pourquoi SHA-256 et pas bcrypt : bcrypt est conçu pour ralentir l'attaque de
mots de passe humains, peu aléatoires. Un secret de 256 bits tirés au hasard
ne se devine pas, donc une empreinte rapide suffit. La vérification coûte
quelques microsecondes, ne bloque pas le serveur, et se passe de cache : une
révocation prend effet à la requête suivante.
"""
import hashlib
import hmac
import re
import secrets

_KEY_RE = re.compile(r"(dm_[0-9a-f]{8})_([A-Za-z0-9_-]{43})")


def hash_secret(secret: str) -> str:
    return hashlib.sha256(secret.encode()).hexdigest()


def generate_key() -> tuple[str, str, str]:
    """Renvoie (clé complète, préfixe, empreinte du secret)."""
    prefix = f"dm_{secrets.token_hex(4)}"
    secret = secrets.token_urlsafe(32)
    return f"{prefix}_{secret}", prefix, hash_secret(secret)


def split_key(key: str) -> tuple[str, str] | None:
    """Renvoie (préfixe, secret), ou None si la clé est mal formée."""
    match = _KEY_RE.fullmatch(key)
    return (match.group(1), match.group(2)) if match else None


def secret_matches(secret: str, key_hash: str) -> bool:
    return hmac.compare_digest(hash_secret(secret), key_hash)
