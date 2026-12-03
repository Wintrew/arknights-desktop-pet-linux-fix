"""Persist receiver opt-ins keyed by the authenticated file-transfer identity."""
import json
from time import time

from lan import node_id


GROUP = "lan/trustedSenders"
TRUST_LIFETIME = 7 * 24 * 60 * 60


class TrustedSenders:
    def __init__(self, settings):
        self.settings = settings

    def get(self, peer):
        if not node_id(peer):
            return None
        key = f"{GROUP}/{peer}"
        raw = self.settings.value(key)
        if raw is None:
            return None
        try:
            name, last_active = json.loads(raw)
            if (isinstance(name, str) and name and type(last_active) in (float, int)
                    and 0 <= time() - last_active < TRUST_LIFETIME):
                return name, last_active
        except (TypeError, ValueError):
            pass
        self.revoke(peer)
        return None

    def grant(self, peer, name):
        if not node_id(peer):
            raise ValueError("无效的设备身份")
        self.settings.setValue(f"{GROUP}/{peer}", json.dumps([name, time()], ensure_ascii=False))
        self.settings.sync()

    def completed(self, peer):
        # A completed transfer can only renew an unexpired, unrevoked grant.
        current = self.get(peer)
        if current:
            self.grant(peer, current[0])

    def revoke(self, peer):
        self.settings.remove(f"{GROUP}/{peer}")
        self.settings.sync()

    def entries(self):
        self.settings.beginGroup(GROUP)
        try:
            peers = self.settings.childKeys()
        finally:
            self.settings.endGroup()
        rows = []
        for peer in peers:
            current = self.get(peer)
            if current:
                rows.append((peer, current[0], current[1] + TRUST_LIFETIME))
        return sorted(rows, key=lambda row: (row[1].casefold(), row[0]))
