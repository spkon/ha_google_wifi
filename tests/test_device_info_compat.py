"""Keep large registries off Home Assistant's deprecated DeviceInfo mapping path."""

import pytest
from homeassistant.helpers import device_registry
from test_ha import real_hass as real_hass
from test_stabilization_ha import network_fixture, setup_fixture


class AttributeOnlyDeviceInfo:
    """Model the current constructor while rejecting deprecated mapping access."""

    def __init__(self, **values):
        vars(self).update(values)

    def __getitem__(self, key):
        raise AssertionError(f"Deprecated DeviceInfo read: {key}")

    def __setitem__(self, key, value):
        raise AssertionError(f"Deprecated DeviceInfo write: {key}")


@pytest.mark.parametrize("info_type", [AttributeOnlyDeviceInfo, dict], ids=["attributes", "legacy-dict"])
@pytest.mark.parametrize("kind,item_id,key", [
    ("network", "home", "connected_clients"),
    ("point", "point", "firmware"),
    ("client", "client0", "ip_address"),
])
async def test_device_metadata_and_current_name_without_mapping_access(
    real_hass, monkeypatch, info_type, kind, item_id, key
):
    from custom_components.google_wifi_insights import entity as entity_module

    entry = await setup_fixture(real_hass, monkeypatch, {"networks": {"home": network_fixture()}})
    coordinator = entry.runtime_data
    network = coordinator.data["networks"]["home"]
    item = network if kind == "network" else network["points" if kind == "point" else "clients"][item_id]
    item["firmware"] = "fixture-version"
    item["ha_device_id"] = "fixture-matched-device"
    initial_name = item["name"]
    monkeypatch.setattr(entity_module, "DeviceInfo", info_type)

    wifi = entity_module.WifiEntity(coordinator, entry, "home", kind, item_id, item, key)
    # This object is inspected directly; a platform normally attaches its HA context.
    wifi.hass = real_hass
    info = wifi.device_info if isinstance(wifi.device_info, dict) else vars(wifi.device_info)
    scope = f"{entry.entry_id}:home"
    identifier = scope if kind == "network" else f"{scope}:{kind}:{item_id}"
    assert info["identifiers"] == {(entity_module.DOMAIN, identifier)}
    assert info["name"] == initial_name
    assert info["manufacturer"] == (None if kind == "client" else "Google")
    assert wifi.unique_id == f"{scope}:{kind}:{item_id}:{key}"

    if kind != "network":
        parent = device_registry.async_get(real_hass).async_get_device_by_identifier(
            (entity_module.DOMAIN, scope), entry.entry_id
        )
        assert info["via_device_id"] == parent.id
    if kind == "point":
        assert info["sw_version"] == "fixture-version"
    if kind == "client":
        assert info["configuration_url"] == "homeassistant://config/devices/device/fixture-matched-device"

    # A dict.get fallback is evaluated eagerly. The strict model catches that
    # regression even while the provider supplies a perfectly valid name.
    for current, expected in [(initial_name, initial_name), ("Renamed example", "Renamed example"), (None, None)]:
        item["name"] = current
        assert wifi.capability_attributes["device_name"] == expected
    item.pop("name")
    assert wifi.capability_attributes["device_name"] == initial_name
    assert wifi.extra_state_attributes["gwi_scope"] == scope
    assert wifi.extra_state_attributes["gwi_kind"] == kind
    assert wifi.unique_id == f"{scope}:{kind}:{item_id}:{key}"
    assert await real_hass.config_entries.async_unload(entry.entry_id)
