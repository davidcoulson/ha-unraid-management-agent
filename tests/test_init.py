"""Test the Unraid Management Agent integration setup."""

from __future__ import annotations

import re
import sys
from pathlib import Path
from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch

import aiohttp
import pytest
from homeassistant import config_entries
from homeassistant.config_entries import ConfigEntryState
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import issue_registry as ir

from custom_components.unraid_management_agent import (
    _async_migrate_legacy_entity_unique_ids,
    _make_vm_key,
)
from custom_components.unraid_management_agent.api import UnraidConnectionError
from custom_components.unraid_management_agent.const import DOMAIN
from custom_components.unraid_management_agent.coordinator import UnraidData
from custom_components.unraid_management_agent.frontend import _REGISTERED


async def test_setup_entry_success(
    hass: HomeAssistant,
    mock_config_entry,
    mock_async_unraid_client,
    mock_websocket_client,
) -> None:
    """Test successful setup of config entry."""
    with (
        patch(
            "custom_components.unraid_management_agent.UnraidClient",
            return_value=mock_async_unraid_client,
        ),
        patch(
            "custom_components.unraid_management_agent.UnraidWebSocketClient",
            return_value=mock_websocket_client,
        ),
    ):
        await hass.config_entries.async_setup(mock_config_entry.entry_id)
        await hass.async_block_till_done()

    assert mock_config_entry.state == ConfigEntryState.LOADED
    # Verify runtime_data is set
    assert mock_config_entry.runtime_data is not None
    assert mock_config_entry.runtime_data.coordinator is not None
    assert mock_config_entry.runtime_data.client is not None

    # Verify health check was called
    mock_async_unraid_client.health_check.assert_called_once()


async def test_setup_entry_connection_error(
    hass: HomeAssistant, mock_config_entry, mock_async_unraid_client
) -> None:
    """Test setup failure due to connection error."""
    mock_async_unraid_client.health_check.side_effect = UnraidConnectionError(
        "Connection failed"
    )

    with patch(
        "custom_components.unraid_management_agent.UnraidClient",
        return_value=mock_async_unraid_client,
    ):
        await hass.config_entries.async_setup(mock_config_entry.entry_id)
        await hass.async_block_till_done()

    assert mock_config_entry.state == ConfigEntryState.SETUP_RETRY


async def test_setup_entry_unexpected_error(
    hass: HomeAssistant, mock_config_entry, mock_async_unraid_client
) -> None:
    """Test setup failure due to unexpected error."""
    mock_async_unraid_client.health_check.side_effect = Exception("Unexpected error")

    with patch(
        "custom_components.unraid_management_agent.UnraidClient",
        return_value=mock_async_unraid_client,
    ):
        await hass.config_entries.async_setup(mock_config_entry.entry_id)
        await hass.async_block_till_done()

    assert mock_config_entry.state == ConfigEntryState.SETUP_RETRY


async def test_unload_entry(
    hass: HomeAssistant,
    mock_config_entry,
    mock_async_unraid_client,
    mock_websocket_client,
) -> None:
    """Test unloading a config entry."""
    with (
        patch(
            "custom_components.unraid_management_agent.UnraidClient",
            return_value=mock_async_unraid_client,
        ),
        patch(
            "custom_components.unraid_management_agent.UnraidWebSocketClient",
            return_value=mock_websocket_client,
        ),
    ):
        await hass.config_entries.async_setup(mock_config_entry.entry_id)
        await hass.async_block_till_done()

    assert mock_config_entry.state == ConfigEntryState.LOADED

    await hass.config_entries.async_unload(mock_config_entry.entry_id)
    await hass.async_block_till_done()

    assert mock_config_entry.state == ConfigEntryState.NOT_LOADED
    # Verify client was closed
    mock_async_unraid_client.close.assert_called_once()


async def test_reload_entry(
    hass: HomeAssistant,
    mock_config_entry,
    mock_async_unraid_client,
    mock_websocket_client,
) -> None:
    """Test reloading a config entry."""
    with (
        patch(
            "custom_components.unraid_management_agent.UnraidClient",
            return_value=mock_async_unraid_client,
        ),
        patch(
            "custom_components.unraid_management_agent.UnraidWebSocketClient",
            return_value=mock_websocket_client,
        ),
    ):
        await hass.config_entries.async_setup(mock_config_entry.entry_id)
        await hass.async_block_till_done()

    assert mock_config_entry.state == ConfigEntryState.LOADED

    with (
        patch(
            "custom_components.unraid_management_agent.UnraidClient",
            return_value=mock_async_unraid_client,
        ),
        patch(
            "custom_components.unraid_management_agent.UnraidWebSocketClient",
            return_value=mock_websocket_client,
        ),
    ):
        await hass.config_entries.async_reload(mock_config_entry.entry_id)
        await hass.async_block_till_done()

    assert mock_config_entry.state == ConfigEntryState.LOADED


async def test_services_registered(
    hass: HomeAssistant,
    mock_config_entry,
    mock_async_unraid_client,
    mock_websocket_client,
) -> None:
    """Test services are registered after setup."""
    with (
        patch(
            "custom_components.unraid_management_agent.UnraidClient",
            return_value=mock_async_unraid_client,
        ),
        patch(
            "custom_components.unraid_management_agent.UnraidWebSocketClient",
            return_value=mock_websocket_client,
        ),
    ):
        await hass.config_entries.async_setup(mock_config_entry.entry_id)
        await hass.async_block_till_done()

    # Verify services are registered
    assert hass.services.has_service(DOMAIN, "container_start")
    assert hass.services.has_service(DOMAIN, "container_stop")
    assert hass.services.has_service(DOMAIN, "container_restart")
    assert hass.services.has_service(DOMAIN, "vm_start")
    assert hass.services.has_service(DOMAIN, "vm_stop")
    assert hass.services.has_service(DOMAIN, "array_start")
    assert hass.services.has_service(DOMAIN, "array_stop")
    assert hass.services.has_service(DOMAIN, "parity_check_start")
    assert hass.services.has_service(DOMAIN, "parity_check_stop")


def test_make_vm_key_uses_identifier_when_name_changes() -> None:
    """Test VM key prefers the backend identifier when it differs from the display name."""
    assert (
        _make_vm_key("Windows Server 2016", "Home Assistant") == "windows_server_2016"
    )


async def test_migrate_legacy_unique_ids_skips_when_no_data(
    hass: HomeAssistant,
    mock_config_entry,
) -> None:
    """Test legacy unique ID migration exits early when coordinator data is unavailable."""
    coordinator = MagicMock()
    coordinator.data = None

    await _async_migrate_legacy_entity_unique_ids(hass, mock_config_entry, coordinator)


async def test_migrate_legacy_vm_unique_id_skips_when_target_exists(
    hass: HomeAssistant,
    mock_config_entry,
) -> None:
    """Test legacy VM migration does not rewrite entities when the target unique ID already exists."""
    coordinator = MagicMock()
    vm = MagicMock()
    vm.id = "Windows Server 2016"
    vm.name = "Home Assistant"
    coordinator.data = UnraidData(vms=[vm])

    source_entry = MagicMock(
        domain="switch",
        unique_id=f"{mock_config_entry.entry_id}_vm_switch_Windows Server 2016",
        entity_id="switch.cube_vm_home_assistant_old",
    )
    target_entry = MagicMock(
        domain="switch",
        unique_id=f"{mock_config_entry.entry_id}_vm_windows_server_2016",
        entity_id="switch.cube_vm_home_assistant",
    )
    registry = MagicMock()

    with (
        patch(
            "custom_components.unraid_management_agent.er.async_get",
            return_value=registry,
        ),
        patch(
            "custom_components.unraid_management_agent.er.async_entries_for_config_entry",
            return_value=[source_entry, target_entry],
        ),
    ):
        await _async_migrate_legacy_entity_unique_ids(
            hass, mock_config_entry, coordinator
        )

    registry.async_update_entity.assert_not_called()


async def test_migrate_legacy_vm_unique_id_handles_registry_update_error(
    hass: HomeAssistant,
    mock_config_entry,
) -> None:
    """Test legacy VM migration tolerates registry update errors."""
    coordinator = MagicMock()
    vm = MagicMock()
    vm.id = "Windows Server 2016"
    vm.name = "Home Assistant"
    coordinator.data = UnraidData(vms=[vm])

    source_entry = MagicMock(
        domain="switch",
        unique_id=f"{mock_config_entry.entry_id}_vm_switch_Windows Server 2016",
        entity_id="switch.cube_vm_home_assistant_old",
    )
    registry = MagicMock()
    registry.async_update_entity.side_effect = ValueError("duplicate entity")

    with (
        patch(
            "custom_components.unraid_management_agent.er.async_get",
            return_value=registry,
        ),
        patch(
            "custom_components.unraid_management_agent.er.async_entries_for_config_entry",
            return_value=[source_entry],
        ),
    ):
        await _async_migrate_legacy_entity_unique_ids(
            hass, mock_config_entry, coordinator
        )

    registry.async_update_entity.assert_called_once_with(
        "switch.cube_vm_home_assistant_old",
        new_unique_id=f"{mock_config_entry.entry_id}_vm_windows_server_2016",
    )


async def test_migrate_legacy_gpu_unique_ids(
    hass: HomeAssistant,
    mock_config_entry,
) -> None:
    """Test legacy single-GPU unique IDs are migrated to index 0 IDs."""
    coordinator = MagicMock()
    gpu0 = MagicMock()
    gpu0.index = 0
    coordinator.data = UnraidData(gpu=[gpu0])

    source_entries = [
        MagicMock(
            domain="sensor",
            unique_id=f"{mock_config_entry.entry_id}_gpu_utilization",
            entity_id="sensor.unraid_test_gpu_utilization",
        ),
        MagicMock(
            domain="sensor",
            unique_id=f"{mock_config_entry.entry_id}_gpu_temperature",
            entity_id="sensor.unraid_test_gpu_temperature",
        ),
        MagicMock(
            domain="sensor",
            unique_id=f"{mock_config_entry.entry_id}_gpu_power",
            entity_id="sensor.unraid_test_gpu_power",
        ),
        MagicMock(
            domain="sensor",
            unique_id=f"{mock_config_entry.entry_id}_gpu_energy",
            entity_id="sensor.unraid_test_gpu_energy",
        ),
    ]
    registry = MagicMock()

    with (
        patch(
            "custom_components.unraid_management_agent.er.async_get",
            return_value=registry,
        ),
        patch(
            "custom_components.unraid_management_agent.er.async_entries_for_config_entry",
            return_value=source_entries,
        ),
    ):
        await _async_migrate_legacy_entity_unique_ids(
            hass, mock_config_entry, coordinator
        )

    expected_calls = [
        (
            ("sensor.unraid_test_gpu_utilization",),
            {"new_unique_id": f"{mock_config_entry.entry_id}_gpu_0_utilization"},
        ),
        (
            ("sensor.unraid_test_gpu_temperature",),
            {"new_unique_id": f"{mock_config_entry.entry_id}_gpu_0_temperature"},
        ),
        (
            ("sensor.unraid_test_gpu_power",),
            {"new_unique_id": f"{mock_config_entry.entry_id}_gpu_0_power"},
        ),
        (
            ("sensor.unraid_test_gpu_energy",),
            {"new_unique_id": f"{mock_config_entry.entry_id}_gpu_0_energy"},
        ),
    ]
    assert registry.async_update_entity.call_count == 4
    for args, kwargs in expected_calls:
        assert any(
            call.args == args and call.kwargs == kwargs
            for call in registry.async_update_entity.call_args_list
        )


async def test_migrate_legacy_gpu_unique_ids_skips_when_target_exists(
    hass: HomeAssistant,
    mock_config_entry,
) -> None:
    """Test GPU migration is skipped when indexed target unique ID already exists."""
    coordinator = MagicMock()
    gpu0 = MagicMock()
    gpu0.index = 0
    coordinator.data = UnraidData(gpu=[gpu0])

    source_entry = MagicMock(
        domain="sensor",
        unique_id=f"{mock_config_entry.entry_id}_gpu_utilization",
        entity_id="sensor.unraid_test_gpu_utilization",
    )
    target_entry = MagicMock(
        domain="sensor",
        unique_id=f"{mock_config_entry.entry_id}_gpu_0_utilization",
        entity_id="sensor.unraid_test_gpu_0_utilization",
    )
    registry = MagicMock()

    with (
        patch(
            "custom_components.unraid_management_agent.er.async_get",
            return_value=registry,
        ),
        patch(
            "custom_components.unraid_management_agent.er.async_entries_for_config_entry",
            return_value=[source_entry, target_entry],
        ),
    ):
        await _async_migrate_legacy_entity_unique_ids(
            hass, mock_config_entry, coordinator
        )

    assert registry.async_update_entity.call_count == 0


async def test_async_reload_entry(
    hass: HomeAssistant,
    mock_config_entry,
) -> None:
    """Test reloading entry."""
    with patch.object(
        hass.config_entries, "async_reload", new_callable=AsyncMock
    ) as mock_reload:
        from custom_components.unraid_management_agent import async_reload_entry

        await async_reload_entry(hass, mock_config_entry)
        mock_reload.assert_called_once_with(mock_config_entry.entry_id)


async def test_services_calls_and_actions(
    hass: HomeAssistant,
    mock_config_entry,
    mock_async_unraid_client,
    mock_websocket_client,
) -> None:
    """Test container and system services execution."""
    with (
        patch(
            "custom_components.unraid_management_agent.UnraidClient",
            return_value=mock_async_unraid_client,
        ),
        patch(
            "custom_components.unraid_management_agent.UnraidWebSocketClient",
            return_value=mock_websocket_client,
        ),
    ):
        await hass.config_entries.async_setup(mock_config_entry.entry_id)
        await hass.async_block_till_done()

    # container_start
    await hass.services.async_call(
        DOMAIN,
        "container_start",
        {"container_id": "test_container"},
        blocking=True,
    )
    mock_async_unraid_client.start_container.assert_called_once_with("test_container")

    # container_remove
    await hass.services.async_call(
        DOMAIN,
        "container_remove",
        {"container_id": "test_container", "remove_image": True},
        blocking=True,
    )
    mock_async_unraid_client.remove_container.assert_called_once_with(
        "test_container", remove_image=True
    )

    # container_set_autostart
    await hass.services.async_call(
        DOMAIN,
        "container_set_autostart",
        {"container_id": "test_container", "enabled": True},
        blocking=True,
    )
    mock_async_unraid_client.set_container_autostart.assert_called_once_with(
        "test_container", enabled=True
    )

    # vm_start
    await hass.services.async_call(
        DOMAIN,
        "vm_start",
        {"vm_id": "test_vm"},
        blocking=True,
    )
    mock_async_unraid_client.start_vm.assert_called_once_with("test_vm")

    # array_start
    await hass.services.async_call(
        DOMAIN,
        "array_start",
        {},
        blocking=True,
    )
    mock_async_unraid_client.start_array.assert_called_once()


async def test_services_error_handling(
    hass: HomeAssistant,
    mock_config_entry,
    mock_async_unraid_client,
    mock_websocket_client,
) -> None:
    """Test services handle exceptions by raising HomeAssistantError."""
    with (
        patch(
            "custom_components.unraid_management_agent.UnraidClient",
            return_value=mock_async_unraid_client,
        ),
        patch(
            "custom_components.unraid_management_agent.UnraidWebSocketClient",
            return_value=mock_websocket_client,
        ),
    ):
        await hass.config_entries.async_setup(mock_config_entry.entry_id)
        await hass.async_block_till_done()

    mock_async_unraid_client.start_container.side_effect = Exception("API error")
    with pytest.raises(HomeAssistantError):
        await hass.services.async_call(
            DOMAIN,
            "container_start",
            {"container_id": "test_container"},
            blocking=True,
        )

    # Test service call when no config entries exist
    with (
        patch.object(hass.config_entries, "async_entries", return_value=[]),
        pytest.raises(HomeAssistantError),
    ):
        await hass.services.async_call(
            DOMAIN,
            "container_stop",
            {"container_id": "test_container"},
            blocking=True,
        )


@pytest.mark.usefixtures(
    "mock_unraid_client_class", "mock_unraid_websocket_client_class"
)
async def test_setup_removes_legacy_repair_issues(
    hass: HomeAssistant, mock_config_entry
) -> None:
    """Repair issues and I/O error acknowledgements of older versions are removed."""
    for issue_id in (
        "disk_health_disk1_high_temp",
        f"disk_health_{mock_config_entry.entry_id}_disk1_io_errors",
        f"connection_{mock_config_entry.entry_id}",
    ):
        ir.async_create_issue(
            hass,
            DOMAIN,
            issue_id,
            is_fixable=True,
            severity=ir.IssueSeverity.WARNING,
            translation_key="disk_high_temperature",
        )
    ir.async_create_issue(
        hass,
        DOMAIN,
        "future_notice",
        is_fixable=False,
        severity=ir.IssueSeverity.WARNING,
        translation_key="future_notice",
    )
    ir.async_create_issue(
        hass,
        "other_domain",
        "disk_health_disk1_high_temp",
        is_fixable=False,
        severity=ir.IssueSeverity.WARNING,
        translation_key="other",
    )
    hass.config_entries.async_update_entry(
        mock_config_entry,
        options={**mock_config_entry.options, "acknowledged_disk_io_errors": {"S": 3}},
    )

    assert await hass.config_entries.async_setup(mock_config_entry.entry_id)
    await hass.async_block_till_done()

    issues = ir.async_get(hass).issues
    # Only the legacy repairs are removed, not other issues of the integration
    assert [key for key in issues if key[0] == DOMAIN] == [(DOMAIN, "future_notice")]
    assert ("other_domain", "disk_health_disk1_high_temp") in issues
    assert "acknowledged_disk_io_errors" not in mock_config_entry.options


PACKAGE = "custom_components.unraid_management_agent"
BASE_URL = "http://192.168.1.100:8043/api/v1"


@pytest.fixture
def keep_modules(monkeypatch):
    """Put the originally imported modules back so other tests' patches still hit them."""
    # A reload that succeeds registers the new flow class for good; undo it for other tests.
    # A rollback must undo it itself: test_a_late_setup_error... asserts that directly.
    if old_flow := config_entries.HANDLERS.get(DOMAIN):
        monkeypatch.setitem(config_entries.HANDLERS, DOMAIN, old_flow)
    saved = {n: m for n, m in sys.modules.items() if n.startswith(PACKAGE)}
    yield
    for name in [n for n in sys.modules if n.startswith(PACKAGE)]:
        del sys.modules[name]
    sys.modules.update(saved)
    setattr(sys.modules["custom_components"], DOMAIN, saved[PACKAGE])


async def _setup_over_http(hass: HomeAssistant, entry, aioclient_mock) -> None:
    """Set the entry up with only the HTTP layer faked, which a re-import keeps."""
    aioclient_mock.get(f"{BASE_URL}/health", json={"status": "ok"})
    aioclient_mock.get(f"{BASE_URL}/system", json={"hostname": "unraid-test"})
    # Every other endpoint: the coordinator treats a failed fetch as "no data"
    aioclient_mock.get(re.compile(f"{BASE_URL}/.*"), status=404)
    # The websocket fake patches the old coordinator module, so run without one
    hass.config_entries.async_update_entry(entry, options={"enable_websocket": False})
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    assert entry.state is ConfigEntryState.LOADED


async def test_reload_code_replaces_the_modules(
    hass: HomeAssistant, mock_config_entry, aioclient_mock, keep_modules, monkeypatch
) -> None:
    """reload_code re-imports the package, runs async_setup again, sets the entry up."""
    await _setup_over_http(hass, mock_config_entry, aioclient_mock)
    old = sys.modules[PACKAGE]
    # The running code reports itself as the previous version
    monkeypatch.setattr(old, "_CODE_VERSION", "2000.1.1.1")
    old_coordinator = mock_config_entry.runtime_data.coordinator
    # async_setup must bring it back
    hass.services.async_remove(DOMAIN, "container_start")
    events = []
    hass.bus.async_listen("hot_reload", lambda event: events.append(event.data))

    await hass.services.async_call(DOMAIN, "reload_code", {}, blocking=True)
    await hass.async_block_till_done()

    new = sys.modules[PACKAGE]
    assert new is not old
    assert events == [
        {
            "domain": DOMAIN,
            "ok": True,
            "version": new._CODE_VERSION,
            "previous_version": "2000.1.1.1",
            "error": None,
        }
    ]
    assert mock_config_entry.state is ConfigEntryState.LOADED
    coordinator = mock_config_entry.runtime_data.coordinator
    assert coordinator is not old_coordinator
    assert type(coordinator) is new.UnraidDataUpdateCoordinator
    assert type(coordinator) is not old.UnraidDataUpdateCoordinator
    assert hass.services.has_service(DOMAIN, "reload_code")
    handler = hass.services.async_services_internal()[DOMAIN]["container_start"]
    assert handler.job.target.__globals__ is vars(new)


async def test_reload_code_reports_new_code_that_does_not_set_up(
    hass: HomeAssistant, mock_config_entry, aioclient_mock, keep_modules
) -> None:
    """A failed setup after the re-import is an error, and the action stays to retry with."""
    await _setup_over_http(hass, mock_config_entry, aioclient_mock)
    aioclient_mock.clear_requests()
    aioclient_mock.get(f"{BASE_URL}/health", exc=aiohttp.ClientConnectionError("down"))
    events = []
    hass.bus.async_listen("hot_reload", lambda event: events.append(event.data))

    with pytest.raises(HomeAssistantError, match="did not set up again") as raised:
        await hass.services.async_call(DOMAIN, "reload_code", {}, blocking=True)
    await hass.async_block_till_done()

    [event] = events
    assert event["ok"] is False
    assert event["error"] == str(raised.value)

    assert mock_config_entry.state is ConfigEntryState.SETUP_RETRY
    assert hass.services.has_service(DOMAIN, "reload_code")


def test_marketplace_restart_cleanup_matches_only_the_running_version(
    hass: HomeAssistant, monkeypatch
):
    """Only Marketplace's restart repairs for this version of this integration are dropped."""
    from homeassistant.helpers import issue_registry as ir

    import custom_components.unraid_management_agent as integration

    monkeypatch.setattr(integration, "_CODE_VERSION", "1.2.3")
    kept = {
        ("marketplace", "restart_required_1_tags/1.2.4"),
        ("marketplace", "restart_required_2_tags/1.2.3"),
        ("marketplace", "critical_x"),
        ("unraid_management_agent", "restart_required_x"),
    }
    for domain, issue_id, issue_domain in (
        ("marketplace", "restart_required_1_tags/1.2.3", "unraid_management_agent"),
        ("marketplace", "restart_required_1_tags/v1.2.3", "unraid_management_agent"),
        ("marketplace", "restart_required_1_tags/1.2.4", "unraid_management_agent"),
        ("marketplace", "restart_required_2_tags/1.2.3", "ssh"),
        ("marketplace", "critical_x", "unraid_management_agent"),
        ("unraid_management_agent", "restart_required_x", "unraid_management_agent"),
    ):
        ir.async_create_issue(
            hass,
            domain,
            issue_id,
            is_fixable=False,
            severity=ir.IssueSeverity.WARNING,
            translation_key="x",
            issue_domain=issue_domain,
        )
    integration._clear_marketplace_restart(hass)
    assert set(ir.async_get(hass).issues) == kept


def test_code_version_is_the_manifest_version() -> None:
    """The version the cleanup compares with is the one in manifest.json."""
    import json
    from pathlib import Path

    import custom_components.unraid_management_agent as integration

    manifest = Path(integration.__file__).parent / "manifest.json"
    assert json.loads(manifest.read_text())["version"] == integration._CODE_VERSION


def _restart_repairs(hass: HomeAssistant) -> None:
    for domain, issue_id, issue_domain in (
        ("marketplace", "restart_required_1_tags/1.2.3", "unraid_management_agent"),
        ("marketplace", "restart_required_1_tags/1.2.4", "unraid_management_agent"),
        ("marketplace", "restart_required_2_tags/1.2.3", "ssh"),
        ("marketplace", "critical_x/1.2.3", "unraid_management_agent"),
    ):
        ir.async_create_issue(
            hass,
            domain,
            issue_id,
            is_fixable=False,
            severity=ir.IssueSeverity.WARNING,
            translation_key="x",
            issue_domain=issue_domain,
        )


KEPT_REPAIRS = {
    ("marketplace", "restart_required_2_tags/1.2.3"),
    ("marketplace", "critical_x/1.2.3"),
}


async def test_same_python_clears_every_restart_repair_for_us(
    hass: HomeAssistant, monkeypatch
) -> None:
    """A different signature leaves them; the same one (frontend-only) drops ours only."""
    import custom_components.unraid_management_agent as integration

    _restart_repairs(hass)
    monkeypatch.setattr(integration, "_RUNNING_CODE", "old")
    monkeypatch.setattr(integration, "_code_signature", lambda: "new")
    await integration._clear_restart_if_same_code(hass)
    assert len(ir.async_get(hass).issues) == 4
    monkeypatch.setattr(integration, "_code_signature", lambda: "old")
    await integration._clear_restart_if_same_code(hass)
    assert set(ir.async_get(hass).issues) == KEPT_REPAIRS


async def test_a_new_repair_is_cleared_by_the_listener(
    hass: HomeAssistant, mock_config_entry, aioclient_mock, monkeypatch
) -> None:
    """Marketplace raises its repair after setup: the listener drops it when the Python is unchanged."""
    import custom_components.unraid_management_agent as integration

    await _setup_over_http(hass, mock_config_entry, aioclient_mock)
    monkeypatch.setattr(
        integration, "_code_signature", lambda: integration._RUNNING_CODE
    )
    _restart_repairs(hass)
    await hass.async_block_till_done()
    assert set(ir.async_get(hass).issues) == KEPT_REPAIRS


def test_signature_follows_python_and_requirements(tmp_path, monkeypatch) -> None:
    """Python in a subpackage and a requirements change both change the signature."""
    import custom_components.unraid_management_agent as integration

    (tmp_path / "sub").mkdir()
    (tmp_path / "a.py").write_text("x = 1")
    (tmp_path / "sub" / "b.py").write_text("y = 2")
    manifest = tmp_path / "manifest.json"
    manifest.write_text('{"requirements": []}')
    monkeypatch.setattr(integration, "__file__", str(tmp_path / "__init__.py"))
    base = integration._code_signature()
    manifest.write_text('{"requirements": ["foo==1"]}')
    assert integration._code_signature() != base
    manifest.write_text('{"requirements": []}')
    assert integration._code_signature() == base
    (tmp_path / "sub" / "b.py").write_text("y = 3")
    assert integration._code_signature() != base
    (tmp_path / "manifest.json").unlink()
    assert integration._code_signature() is None


async def test_two_entries_register_one_listener(
    hass: HomeAssistant, mock_config_entry, aioclient_mock
) -> None:
    """A second entry's setup keeps the listener; the last unload removes it, another loaded entry keeps it."""
    import custom_components.unraid_management_agent as integration

    await _setup_over_http(hass, mock_config_entry, aioclient_mock)
    first = hass.data[DOMAIN]["repair_unsub"]
    integration._listen_for_restart_repairs(hass)
    assert hass.data[DOMAIN]["repair_unsub"] is first
    other = type("E", (), {"state": ConfigEntryState.LOADED})()
    with patch.object(
        type(hass.config_entries),
        "async_entries",
        return_value=[mock_config_entry, other],
    ):
        assert await hass.config_entries.async_unload(mock_config_entry.entry_id)
    assert "repair_unsub" in hass.data[DOMAIN]
    assert await hass.config_entries.async_setup(mock_config_entry.entry_id)
    assert await hass.config_entries.async_unload(mock_config_entry.entry_id)
    assert "repair_unsub" not in hass.data[DOMAIN]


async def test_same_code_clear_registers_the_frontend_again(
    hass: HomeAssistant, monkeypatch
) -> None:
    """A frontend-only update gets its new card digest; different Python does not."""
    import custom_components.unraid_management_agent as integration

    monkeypatch.setattr(integration, "_RUNNING_CODE", "same")
    monkeypatch.setattr(integration, "_code_signature", lambda: "other")
    hass.data[integration._REGISTERED] = True
    with patch.object(integration, "async_register_frontend", AsyncMock()) as register:
        await integration._clear_restart_if_same_code(hass)
        register.assert_not_awaited()
        monkeypatch.setattr(integration, "_code_signature", lambda: "same")
        await integration._clear_restart_if_same_code(hass)
        register.assert_awaited_once_with(hass)
    assert integration._REGISTERED not in hass.data


@pytest.fixture
def edit_code():
    """Rewrite a real package file for one test; the original bytes come back after."""
    saved: dict[Path, bytes] = {}

    def _edit(name: str, text: str) -> None:
        path = Path(sys.modules[PACKAGE].__file__).parent / name
        saved.setdefault(path, path.read_bytes())
        path.write_text(text)

    def _append(name: str, text: str) -> None:
        path = Path(sys.modules[PACKAGE].__file__).parent / name
        _edit(name, (saved.get(path) or path.read_bytes()).decode() + text)

    _append.reset = lambda name: _edit(
        name, saved[Path(sys.modules[PACKAGE].__file__).parent / name].decode()
    )
    yield _append
    for path, data in saved.items():
        path.write_bytes(data)


async def test_a_syntax_error_unloads_nothing(
    hass: HomeAssistant, mock_config_entry, aioclient_mock, keep_modules, edit_code
) -> None:
    """A file that does not compile is reported before anything is unloaded."""
    await _setup_over_http(hass, mock_config_entry, aioclient_mock)
    old = sys.modules[PACKAGE]
    # The card stays registered: the old async_setup runs again and finds it done
    hass.data[_REGISTERED] = registered = True
    edit_code("const.py", "\nX = (\n")

    with pytest.raises(HomeAssistantError, match=r"const.py line \d+.*unchanged"):
        await hass.services.async_call(DOMAIN, "reload_code", {}, blocking=True)

    assert mock_config_entry.state is ConfigEntryState.LOADED
    assert sys.modules[PACKAGE] is old
    assert hass.data.get(_REGISTERED) == registered


async def test_an_import_error_puts_the_previous_code_back(
    hass: HomeAssistant, mock_config_entry, aioclient_mock, keep_modules, edit_code
) -> None:
    """New code that fails to import rolls back; a fixed reload works afterwards."""
    await _setup_over_http(hass, mock_config_entry, aioclient_mock)
    old = sys.modules[PACKAGE]
    # The card stays registered: the old async_setup runs again and finds it done
    hass.data[_REGISTERED] = registered = True
    edit_code("const.py", "\nNAME = no_such_name\n")

    with pytest.raises(HomeAssistantError, match="previous code is running again"):
        await hass.services.async_call(DOMAIN, "reload_code", {}, blocking=True)
    await hass.async_block_till_done()

    assert mock_config_entry.state is ConfigEntryState.LOADED
    assert sys.modules[PACKAGE] is old
    assert hass.services.has_service(DOMAIN, "reload_code")
    assert hass.data.get(_REGISTERED) == registered

    edit_code.reset("const.py")
    await hass.services.async_call(DOMAIN, "reload_code", {}, blocking=True)
    await hass.async_block_till_done()
    assert sys.modules[PACKAGE] is not old
    assert mock_config_entry.state is ConfigEntryState.LOADED


@pytest.mark.parametrize("failure", [False, config_entries.OperationNotAllowed("nope")])
async def test_a_refused_unload_sets_the_earlier_entries_up_again(
    hass: HomeAssistant, mock_config_entry, aioclient_mock, keep_modules, failure
) -> None:
    """If the second entry will not unload, the first is set up again, not left unloaded."""
    from pytest_homeassistant.common import MockConfigEntry

    from tests.conftest import MOCK_CONFIG, MOCK_OPTIONS

    second = MockConfigEntry(
        domain=DOMAIN,
        title="Second",
        data=MOCK_CONFIG,
        options=MOCK_OPTIONS,
        unique_id="second",
        entry_id="second_entry_id",
    )
    second.add_to_hass(hass)
    hass.config_entries.async_update_entry(second, options={"enable_websocket": False})
    await _setup_over_http(hass, mock_config_entry, aioclient_mock)  # sets both up
    assert second.state is ConfigEntryState.LOADED
    old = sys.modules[PACKAGE]
    real_unload = hass.config_entries.async_unload

    async def unload(entry_id: str, *args: Any, **kwargs: Any) -> bool:
        if entry_id == second.entry_id:
            if isinstance(failure, Exception):
                raise failure
            return failure
        return await real_unload(entry_id, *args, **kwargs)

    with (
        patch.object(hass.config_entries, "async_unload", unload),
        pytest.raises(HomeAssistantError, match=r"Second did not unload|nope"),
    ):
        await hass.services.async_call(DOMAIN, "reload_code", {}, blocking=True)
    await hass.async_block_till_done()

    assert mock_config_entry.state is ConfigEntryState.LOADED
    assert second.state is ConfigEntryState.LOADED
    assert sys.modules[PACKAGE] is old
    with pytest.raises(HomeAssistantError, match="last rollback left"):
        await hass.services.async_call(
            DOMAIN, "reload_code", {}, blocking=True
        )  # latched


async def test_a_refused_unload_reports_entries_that_stay_down(
    hass: HomeAssistant, mock_config_entry, aioclient_mock, keep_modules
) -> None:
    """An earlier entry that cannot be set up again is named in the error."""
    from pytest_homeassistant.common import MockConfigEntry

    from tests.conftest import MOCK_CONFIG, MOCK_OPTIONS

    second = MockConfigEntry(
        domain=DOMAIN,
        title="Second",
        data=MOCK_CONFIG,
        options=MOCK_OPTIONS,
        unique_id="second",
        entry_id="second_entry_id",
    )
    second.add_to_hass(hass)
    hass.config_entries.async_update_entry(second, options={"enable_websocket": False})
    await _setup_over_http(hass, mock_config_entry, aioclient_mock)
    real_unload = hass.config_entries.async_unload

    async def unload(entry_id: str, *args: Any, **kwargs: Any) -> bool:
        return entry_id != second.entry_id and await real_unload(
            entry_id, *args, **kwargs
        )

    with (
        patch.object(hass.config_entries, "async_unload", unload),
        patch.object(
            hass.config_entries, "async_setup", AsyncMock(side_effect=[False, OSError])
        ),
        pytest.raises(HomeAssistantError, match=r"did not set up again either"),
    ):
        await hass.services.async_call(DOMAIN, "reload_code", {}, blocking=True)


async def test_a_late_setup_error_puts_the_previous_code_back(
    hass: HomeAssistant, mock_config_entry, aioclient_mock, keep_modules, edit_code
) -> None:
    """New code that fails after setting the entry up is replaced by the old code."""
    await _setup_over_http(hass, mock_config_entry, aioclient_mock)
    old = sys.modules[PACKAGE]
    entity_count = len(hass.states.async_entity_ids())
    listeners = hass.bus.async_listeners()["repairs_issue_registry_updated"]
    old_flow = config_entries.HANDLERS[DOMAIN]
    edit_code(
        "__init__.py",
        "\n\n_real_setup_entry = async_setup_entry\n\n\n"
        "async def async_setup_entry(hass, entry):\n"
        "    await _real_setup_entry(hass, entry)\n"
        "    raise RuntimeError('boom')\n",
    )

    with pytest.raises(HomeAssistantError, match="previous code is running again"):
        await hass.services.async_call(DOMAIN, "reload_code", {}, blocking=True)
    await hass.async_block_till_done()

    assert mock_config_entry.state is ConfigEntryState.LOADED
    assert sys.modules[PACKAGE] is old
    assert config_entries.HANDLERS[DOMAIN] is old_flow
    assert getattr(sys.modules["custom_components"], DOMAIN) is old
    assert type(mock_config_entry.runtime_data.coordinator).__module__.startswith(
        PACKAGE
    )
    handler = hass.services.async_services_internal()[DOMAIN]["container_start"]
    assert handler.job.target.__globals__ is vars(old)
    assert len(hass.states.async_entity_ids()) == entity_count
    assert hass.bus.async_listeners()["repairs_issue_registry_updated"] == listeners


async def test_reload_code_refuses_to_overlap(
    hass: HomeAssistant, mock_config_entry, aioclient_mock, keep_modules
) -> None:
    """A second call while one is running is refused, and the flag clears after."""
    await _setup_over_http(hass, mock_config_entry, aioclient_mock)
    events = []
    hass.bus.async_listen("hot_reload", lambda event: events.append(event.data))
    hass.data["unraid_management_agent_reloading"] = True
    with pytest.raises(HomeAssistantError, match="already reloading"):
        await hass.services.async_call(DOMAIN, "reload_code", {}, blocking=True)
    await hass.async_block_till_done()
    assert [(e["ok"], e["error"]) for e in events] == [
        (False, f"{DOMAIN} is already reloading its code")
    ]
    hass.data.pop("unraid_management_agent_reloading")
    await hass.services.async_call(DOMAIN, "reload_code", {}, blocking=True)
    assert "unraid_management_agent_reloading" not in hass.data


async def _two_entries(
    hass: HomeAssistant, mock_config_entry: Any, aioclient_mock: Any
) -> Any:
    """Set the fixture's entry and a second one up, over HTTP only."""
    from pytest_homeassistant.common import MockConfigEntry

    from tests.conftest import MOCK_CONFIG, MOCK_OPTIONS

    second = MockConfigEntry(
        domain=DOMAIN,
        title="Second",
        data=MOCK_CONFIG,
        options=MOCK_OPTIONS,
        unique_id="second",
        entry_id="second_entry_id",
    )
    second.add_to_hass(hass)
    hass.config_entries.async_update_entry(second, options={"enable_websocket": False})
    await _setup_over_http(hass, mock_config_entry, aioclient_mock)
    return second


_FAIL_SECOND = (
    "\n\n_real_setup_entry = async_setup_entry\n\n\n"
    "async def async_setup_entry(hass, entry):\n"
    "    if entry.title == 'Second':\n"
    "        raise RuntimeError('boom')\n"
    "    return await _real_setup_entry(hass, entry)\n"
)


async def test_a_refused_unload_in_the_rollback_keeps_the_new_code(
    hass: HomeAssistant, mock_config_entry, aioclient_mock, keep_modules, edit_code
) -> None:
    """New code stays (and reload_code is refused) when it cannot be unloaded for a rollback."""
    second = await _two_entries(hass, mock_config_entry, aioclient_mock)
    old = sys.modules[PACKAGE]
    edit_code("__init__.py", _FAIL_SECOND)
    real_unload = hass.config_entries.async_unload

    async def unload(entry_id: str, *args: Any, **kwargs: Any) -> bool:
        if entry_id == second.entry_id and sys.modules[PACKAGE] is not old:
            return False
        return await real_unload(entry_id, *args, **kwargs)

    with (
        patch.object(hass.config_entries, "async_unload", unload),
        pytest.raises(
            HomeAssistantError, match=r"\['Second'\] did not unload"
        ) as raised,
    ):
        await hass.services.async_call(DOMAIN, "reload_code", {}, blocking=True)
    await hass.async_block_till_done()

    assert "did not set up again" not in str(raised.value)
    assert mock_config_entry.state is ConfigEntryState.LOADED  # back, on the new code
    new = sys.modules[PACKAGE]
    assert new is not old
    with pytest.raises(HomeAssistantError, match="restart Home Assistant"):
        await hass.services.async_call(DOMAIN, "reload_code", {}, blocking=True)
    assert sys.modules[PACKAGE] is new


# Fails after the platforms are up, so there is something to clean up
_FAIL_SECOND_LATE = (
    "\n\n_real_setup_entry = async_setup_entry\n\n\n"
    "async def async_setup_entry(hass, entry):\n"
    "    ok = await _real_setup_entry(hass, entry)\n"
    "    if entry.title == 'Second':\n"
    "        raise RuntimeError('boom')\n"
    "    return ok\n"
)


async def test_failed_platform_cleanup_in_the_rollback_keeps_the_new_code(
    hass: HomeAssistant, mock_config_entry, aioclient_mock, keep_modules, edit_code
) -> None:
    """A platform of the failed entry that will not unload blocks the module swap."""
    second = await _two_entries(hass, mock_config_entry, aioclient_mock)
    old = sys.modules[PACKAGE]
    edit_code("__init__.py", _FAIL_SECOND_LATE)
    real = hass.config_entries.async_forward_entry_unload

    async def forward_unload(entry: Any, platform: str) -> bool:
        if entry is second and sys.modules[PACKAGE] is not old:
            return False
        return await real(entry, platform)

    with (
        patch.object(hass.config_entries, "async_forward_entry_unload", forward_unload),
        patch.object(
            hass.config_entries, "async_setup", wraps=hass.config_entries.async_setup
        ) as setup,
        pytest.raises(HomeAssistantError, match="new code is still running"),
    ):
        await hass.services.async_call(DOMAIN, "reload_code", {}, blocking=True)

    assert sys.modules[PACKAGE] is not old
    # Once for the new code's failed setup; the fallback does not set it up again.
    assert [c.args[0] for c in setup.call_args_list].count(second.entry_id) == 1


async def test_entries_with_the_same_title_are_told_apart(
    hass: HomeAssistant, mock_config_entry, aioclient_mock, keep_modules, edit_code
) -> None:
    """Only the entry whose platform cleanup failed is held back; its namesake comes back."""
    second = await _two_entries(hass, mock_config_entry, aioclient_mock)
    hass.config_entries.async_update_entry(second, title=mock_config_entry.title)
    old = sys.modules[PACKAGE]
    edit_code(
        "__init__.py",
        _FAIL_SECOND_LATE.replace(
            "entry.title == 'Second'", "entry.entry_id == 'second_entry_id'"
        ),
    )
    real = hass.config_entries.async_forward_entry_unload

    async def forward_unload(entry: Any, platform: str) -> bool:
        if entry is second and sys.modules[PACKAGE] is not old:
            return False
        return await real(entry, platform)

    with (
        patch.object(hass.config_entries, "async_forward_entry_unload", forward_unload),
        pytest.raises(HomeAssistantError, match="new code is still running") as raised,
    ):
        await hass.services.async_call(DOMAIN, "reload_code", {}, blocking=True)

    assert "did not set up again" not in str(raised.value)
    assert (
        mock_config_entry.state is ConfigEntryState.LOADED
    )  # same title, set up again


async def test_a_setup_that_raises_after_the_swap_rolls_back(
    hass: HomeAssistant, mock_config_entry, aioclient_mock, keep_modules
) -> None:
    """If setting an entry up raises, the old code is restored and every entry comes back."""
    second = await _two_entries(hass, mock_config_entry, aioclient_mock)
    old = sys.modules[PACKAGE]
    real_setup = hass.config_entries.async_setup

    async def setup(entry_id: str) -> bool:
        if entry_id == second.entry_id and sys.modules[PACKAGE] is not old:
            msg = "boom"
            raise RuntimeError(msg)
        return await real_setup(entry_id)

    with (
        patch.object(hass.config_entries, "async_setup", setup),
        pytest.raises(HomeAssistantError, match="previous code is running again"),
    ):
        await hass.services.async_call(DOMAIN, "reload_code", {}, blocking=True)
    await hass.async_block_till_done()

    assert sys.modules[PACKAGE] is old
    assert mock_config_entry.state is ConfigEntryState.LOADED
    assert second.state is ConfigEntryState.LOADED


async def test_an_entry_removed_during_the_reload_is_skipped(
    hass: HomeAssistant, mock_config_entry, aioclient_mock, keep_modules
) -> None:
    """An entry that is gone when its turn comes is not set up, and the reload still works."""
    second = await _two_entries(hass, mock_config_entry, aioclient_mock)
    old = sys.modules[PACKAGE]
    real_setup = hass.config_entries.async_setup

    async def setup(entry_id: str) -> bool:
        ok = await real_setup(entry_id)
        if entry_id == mock_config_entry.entry_id and sys.modules[PACKAGE] is not old:
            await hass.config_entries.async_remove(second.entry_id)
        return ok

    with patch.object(hass.config_entries, "async_setup", setup):
        await hass.services.async_call(DOMAIN, "reload_code", {}, blocking=True)
    await hass.async_block_till_done()

    assert sys.modules[PACKAGE] is not old
    assert mock_config_entry.state is ConfigEntryState.LOADED
    assert hass.config_entries.async_get_entry(second.entry_id) is None


async def test_a_loaded_entry_whose_entities_survive_its_unload_blocks_the_swap(
    hass: HomeAssistant, mock_config_entry, aioclient_mock, keep_modules, edit_code
) -> None:
    """HA swallows an entity's removal error: success with entities left must not be trusted."""
    await _two_entries(hass, mock_config_entry, aioclient_mock)
    old = sys.modules[PACKAGE]
    edit_code("__init__.py", _FAIL_SECOND)
    real = hass.config_entries.async_unload_platforms

    async def keep_entities(entry: Any, platforms: Any) -> bool:
        if entry is mock_config_entry and sys.modules[PACKAGE] is not old:
            return True  # reports success, removes nothing
        return await real(entry, platforms)

    with (
        patch.object(hass.config_entries, "async_unload_platforms", keep_entities),
        pytest.raises(HomeAssistantError, match="new code is still running"),
    ):
        await hass.services.async_call(DOMAIN, "reload_code", {}, blocking=True)
    assert sys.modules[PACKAGE] is not old


async def test_entities_left_by_the_first_unload_stop_the_reload(
    hass: HomeAssistant, mock_config_entry, aioclient_mock, keep_modules
) -> None:
    """An unload that reports success but leaves entities must not let the modules be swapped."""
    second = await _two_entries(hass, mock_config_entry, aioclient_mock)
    old = sys.modules[PACKAGE]
    real = hass.config_entries.async_unload_platforms

    async def keep_entities(entry: Any, platforms: Any) -> bool:
        return True if entry is second else await real(entry, platforms)

    with (
        patch.object(hass.config_entries, "async_unload_platforms", keep_entities),
        pytest.raises(HomeAssistantError, match="left entities behind"),
    ):
        await hass.services.async_call(DOMAIN, "reload_code", {}, blocking=True)
    assert sys.modules[PACKAGE] is old
    assert (
        mock_config_entry.state is ConfigEntryState.LOADED
    )  # the earlier entry came back


async def test_an_entry_added_during_the_reload_is_rolled_back_too(
    hass: HomeAssistant, mock_config_entry, aioclient_mock, keep_modules, edit_code
) -> None:
    """A server added while the new code runs is unloaded and set up again on the old code."""
    from pytest_homeassistant.common import MockConfigEntry

    from tests.conftest import MOCK_CONFIG, MOCK_OPTIONS

    second = await _two_entries(hass, mock_config_entry, aioclient_mock)
    old = sys.modules[PACKAGE]
    edit_code("__init__.py", _FAIL_SECOND)
    added = MockConfigEntry(
        domain=DOMAIN,
        title="Added",
        data=MOCK_CONFIG,
        options={**MOCK_OPTIONS, "enable_websocket": False},
        unique_id="added",
        entry_id="added_entry_id",
    )
    real_setup = hass.config_entries.async_setup

    async def setup(entry_id: str) -> bool:
        if entry_id == second.entry_id and sys.modules[PACKAGE] is not old:
            # The user adds a server (set up on the new code) just before this one fails
            added.add_to_hass(hass)
            await real_setup(added.entry_id)
        return await real_setup(entry_id)

    with (
        patch.object(hass.config_entries, "async_setup", setup),
        pytest.raises(HomeAssistantError, match="previous code is running again"),
    ):
        await hass.services.async_call(DOMAIN, "reload_code", {}, blocking=True)
    await hass.async_block_till_done()

    assert sys.modules[PACKAGE] is old
    assert added.state is ConfigEntryState.LOADED
    assert type(added.runtime_data.coordinator) is old.UnraidDataUpdateCoordinator


async def test_reload_code_replaces_the_integration_record(
    hass: HomeAssistant, mock_config_entry, aioclient_mock, keep_modules
) -> None:
    """The cached Integration is rescanned, so a platform file new in the update can load."""
    from homeassistant.loader import DATA_INTEGRATIONS

    await _setup_over_http(hass, mock_config_entry, aioclient_mock)
    old_record = hass.data[DATA_INTEGRATIONS][DOMAIN]

    await hass.services.async_call(DOMAIN, "reload_code", {}, blocking=True)
    await hass.async_block_till_done()

    assert hass.data[DATA_INTEGRATIONS][DOMAIN] is not old_record


async def test_reload_code_rollback_restores_the_integration_record(
    hass: HomeAssistant, mock_config_entry, aioclient_mock, keep_modules
) -> None:
    """New code that does not set up puts the old Integration record back."""
    from homeassistant.loader import DATA_INTEGRATIONS

    await _setup_over_http(hass, mock_config_entry, aioclient_mock)
    old_record = hass.data[DATA_INTEGRATIONS][DOMAIN]
    aioclient_mock.clear_requests()
    aioclient_mock.get(f"{BASE_URL}/health", status=401)

    with pytest.raises(HomeAssistantError):
        await hass.services.async_call(DOMAIN, "reload_code", {}, blocking=True)

    assert hass.data[DATA_INTEGRATIONS][DOMAIN] is old_record


async def test_reload_code_refuses_when_the_domain_is_not_rescanned(
    hass: HomeAssistant, mock_config_entry, aioclient_mock, keep_modules
) -> None:
    """If Home Assistant no longer accepts the files, nothing is unloaded."""
    await _setup_over_http(hass, mock_config_entry, aioclient_mock)

    async def none_found(hass):
        return {}

    with (
        patch(f"{PACKAGE}.async_get_custom_components", none_found, create=True),
        pytest.raises(HomeAssistantError, match="does not accept"),
    ):
        await hass.services.async_call(DOMAIN, "reload_code", {}, blocking=True)

    assert mock_config_entry.state is ConfigEntryState.LOADED
