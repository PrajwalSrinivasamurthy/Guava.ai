"""Checking the API key that callers of the service present.

Only SHA-256 hashes of keys are stored on the server, so reading its configuration never
reveals a usable key. Each key belongs to one knowledge base, which is how the service knows
which agent is asking. Several hashes can be active for one knowledge base, which lets a key
be rotated without downtime: add the new hash, switch the caller over, then remove the old one.
"""

import hashlib
import hmac
from typing import Mapping


def hash_key(key: str) -> str:
    return hashlib.sha256(key.encode("utf-8")).hexdigest()


class ApiKeyVerifier:
    def __init__(self, hashes_by_knowledge_base: Mapping[str, tuple[str, ...]]):
        self._entries = [(known, name) for name, hashes in hashes_by_knowledge_base.items() for known in hashes]

    def identify(self, key: str | None) -> str | None:
        """The name of the knowledge base the key belongs to, or None for an unknown key.
        Every stored hash is compared, so the time taken doesn't reveal which one matched."""
        if not key:
            return None
        candidate = hash_key(key)
        found = None
        for known, name in self._entries:
            if hmac.compare_digest(candidate, known):
                found = name
        return found
