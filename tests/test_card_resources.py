"""Setup points Sextant's dashboard resources at the running version's path."""
import asyncio
import types

import sextant


class _Resources:
    def __init__(self, items):
        self.items = {i["id"]: dict(i) for i in items}

    async def async_get_info(self):
        return {"resources": len(self.items)}

    def async_items(self):
        return list(self.items.values())

    async def async_update_item(self, item_id, updates):
        self.items[item_id].update(updates)


def test_card_resources_follow_the_running_version(hass, monkeypatch):
    monkeypatch.setattr(sextant, "_CODE_VERSION", "9.9.9")
    res = _Resources([
        {"id": "a", "type": "module", "url": "/sextant/v/1.0/sextant-where-card.js"},
        {"id": "b", "type": "module", "url": "/sextant/sextant-room-chip.js?v=3"},
        {"id": "c", "type": "module", "url": "/sextant/v/1.0/no-such-file.js"},       # not ours: left alone
        {"id": "d", "type": "module", "url": "/hacsfiles/mushroom/mushroom.js"},
        {"id": "e", "type": "module", "url": "/sextant/v/9.9.9/sextant-conditional-card.js"},
    ])
    hass.data["lovelace"] = types.SimpleNamespace(resources=res)
    asyncio.run(sextant._bump_card_resources(hass))
    assert {k: v["url"] for k, v in res.items.items()} == {
        "a": "/sextant/v/9.9.9/sextant-where-card.js",
        "b": "/sextant/v/9.9.9/sextant-room-chip.js",
        "c": "/sextant/v/1.0/no-such-file.js",
        "d": "/hacsfiles/mushroom/mushroom.js",
        "e": "/sextant/v/9.9.9/sextant-conditional-card.js",
    }


def test_yaml_resources_and_no_lovelace_are_left_alone(hass):
    asyncio.run(sextant._bump_card_resources(hass))   # no lovelace data: nothing to do, no error
    hass.data["lovelace"] = types.SimpleNamespace(resources=types.SimpleNamespace(async_items=lambda: []))
    asyncio.run(sextant._bump_card_resources(hass))   # YAML mode has no async_update_item
