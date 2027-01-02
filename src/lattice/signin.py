"""Who a person's own token names: an ID token from an OpenID Connect provider, such as Pocket ID at home or Microsoft at work,
checked against the provider's published keys. Badge's door signs people in at the gateway and passes it on.

Whoever signed in reads every namespace, and ``sign_in.roles`` says which groups may change something. They are only themselves,
whatever ``by`` a request gives. Services go on with their tokens (:mod:`.config`).
"""
from __future__ import annotations

from typing import Any

import requests

from .config import SignIn, Who
from .id_token import BlockingProvider


class People:
    def __init__(self, cfg: SignIn, get=None):
        self.cfg = cfg
        self.provider = BlockingProvider(cfg.issuer, cfg.audience, cfg.name_claim, get or self._get)

    def _get(self, url: str) -> Any:
        r = requests.get(url, timeout=self.cfg.timeout)     # what it raises is an OSError, as the provider's reader expects
        r.raise_for_status()
        return r.json()

    def who(self, token: str) -> Who:
        """Raises SignInError when the token proves nobody, and ProviderDown when there is no telling."""
        name, claims = self.provider.person(token)
        groups = claims.get(self.cfg.roles_claim) or []
        rights = {r for g in (groups if isinstance(groups, list) else [groups]) for r in self.cfg.roles.get(str(g), [])}
        return Who(person=name, edits="edit" in rights)
