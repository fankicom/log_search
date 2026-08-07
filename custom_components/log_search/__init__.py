"""HA Log Search custom integration."""

from __future__ import annotations

import asyncio
from datetime import timedelta
import logging
from typing import Any

import voluptuous as vol

from homeassistant.const import ATTR_FRIENDLY_NAME
from homeassistant.core import Event, HomeAssistant, ServiceCall, callback
import homeassistant.helpers.config_validation as cv
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.event import (
    async_track_state_change_event,
    async_track_time_interval,
)
from homeassistant.util import dt as dt_util

from .const import (
    CONF_FILTER_ENTITY,
    CONF_MAX_RESULTS,
    CONF_REFRESH_INTERVAL,
    CONF_RESULT_ENTITY,
    CONF_SOURCE_LINES,
    DEFAULT_FILTER_ENTITY,
    DEFAULT_MAX_RESULTS,
    DEFAULT_REFRESH_INTERVAL,
    DEFAULT_RESULT_ENTITY,
    DEFAULT_SOURCE_LINES,
    DOMAIN,
    SERVICE_CLEAR,
    SERVICE_SEARCH,
)
from .parser import build_html, build_markdown, make_result
from .search import compile_search
from .supervisor import SupervisorLogClient

_LOGGER = logging.getLogger(__name__)

CONFIG_SCHEMA = vol.Schema(
    {
        DOMAIN: vol.Schema(
            {
                vol.Optional(CONF_FILTER_ENTITY, default=DEFAULT_FILTER_ENTITY): cv.entity_id,
                vol.Optional(CONF_RESULT_ENTITY, default=DEFAULT_RESULT_ENTITY): cv.entity_id,
                vol.Optional(CONF_SOURCE_LINES, default=DEFAULT_SOURCE_LINES): vol.All(
                    vol.Coerce(int), vol.Range(min=10, max=10000)
                ),
                vol.Optional(CONF_MAX_RESULTS, default=DEFAULT_MAX_RESULTS): vol.All(
                    vol.Coerce(int), vol.Range(min=1, max=1000)
                ),
                vol.Optional(CONF_REFRESH_INTERVAL, default=DEFAULT_REFRESH_INTERVAL): vol.All(
                    vol.Coerce(int), vol.Range(min=2, max=3600)
                ),
            }
        )
    },
    extra=vol.ALLOW_EXTRA,
)

SERVICE_SEARCH_SCHEMA = vol.Schema({vol.Optional("pattern"): cv.string})


class LogSearchManager:
    def __init__(self, hass: HomeAssistant, config: dict[str, Any]) -> None:
        self.hass = hass
        self.filter_entity: str = config[CONF_FILTER_ENTITY]
        self.result_entity: str = config[CONF_RESULT_ENTITY]
        self.max_results: int = config[CONF_MAX_RESULTS]
        self.refresh_interval: int = config[CONF_REFRESH_INTERVAL]

        session = async_get_clientsession(hass)
        self.client = SupervisorLogClient(session, config[CONF_SOURCE_LINES])

        self._lock = asyncio.Lock()
        self._unsubscribers: list[Any] = []

    def current_pattern(self) -> str:
        state = self.hass.states.get(self.filter_entity)
        return "" if state is None else state.state.strip()

    async def async_start(self) -> None:
        if not self.client.available:
            self._set_error(
                "",
                "SUPERVISOR_TOKEN is not available. "
                "This integration requires Home Assistant OS/Supervised.",
            )
            return

        self._unsubscribers.append(
            async_track_state_change_event(
                self.hass,
                [self.filter_entity],
                self._async_filter_changed,
            )
        )

        self._unsubscribers.append(
            async_track_time_interval(
                self.hass,
                self._async_periodic_refresh,
                timedelta(seconds=self.refresh_interval),
            )
        )

        pattern = self.current_pattern()

        if pattern:
            self.hass.async_create_task(self.async_search(pattern))
        else:
            self.async_clear()

    @callback
    def _async_filter_changed(self, event: Event) -> None:
        new_state = event.data.get("new_state")
        pattern = new_state.state.strip() if new_state is not None else ""

        if pattern:
            self.hass.async_create_task(self.async_search(pattern))
        else:
            self.async_clear()

    async def _async_periodic_refresh(self, _now) -> None:
        pattern = self.current_pattern()
        if pattern:
            await self.async_search(pattern)

    async def async_search(self, pattern: str | None = None) -> None:
        pattern = (
            pattern if pattern is not None else self.current_pattern()
        ).strip()

        if not pattern:
            self.async_clear()
            return

        if self._lock.locked():
            return

        try:
            search = compile_search(pattern)
        except ValueError as err:
            self._set_error(pattern, str(err))
            return

        async with self._lock:
            started = dt_util.utcnow()

            try:
                logs, failed_sources = await self.client.get_all_logs()
            except Exception as err:  # noqa: BLE001
                _LOGGER.exception("HA Log Search failed")
                self._set_error(pattern, str(err))
                return

            matches: list[dict[str, Any]] = []

            for source, text in logs:
                for line in text.splitlines():
                    line = line.strip("\r")
                    if not line or not search.matches(line):
                        continue

                    matches.append(make_result(source, line))

            matches.sort(
                key=lambda item: (
                    item["_sort_ts"] is None,
                    item["_sort_ts"] if item["_sort_ts"] is not None else 0,
                )
            )

            total_matches = len(matches)

            if total_matches > self.max_results:
                matches = matches[-self.max_results :]

            for item in matches:
                item.pop("_sort_ts", None)

            highlights = search.highlight_patterns()
            html_output = build_html(matches, highlights)
            markdown_output = build_markdown(matches, highlights)

            finished = dt_util.utcnow()

            self.hass.states.async_set(
                self.result_entity,
                pattern[:255],
                {
                    ATTR_FRIENDLY_NAME: "HA Log Search Results",
                    "pattern": pattern,
                    "parsed_filter": search.as_dict(),
                    "count": len(matches),
                    "total_matches": total_matches,
                    "searched_sources": len(logs),
                    "failed_sources": failed_sources,
                    "last_update": finished.isoformat(),
                    "duration_ms": round(
                        (finished - started).total_seconds() * 1000
                    ),
                    "results": matches,
                    "html": html_output,
                    "markdown": markdown_output,
                },
            )

    @callback
    def async_clear(self) -> None:
        self.hass.states.async_set(
            self.result_entity,
            "",
            {
                ATTR_FRIENDLY_NAME: "HA Log Search Results",
                "pattern": "",
                "parsed_filter": {},
                "count": 0,
                "total_matches": 0,
                "searched_sources": 0,
                "failed_sources": [],
                "last_update": dt_util.utcnow().isoformat(),
                "results": [],
                "html": (
                    "<div style=\"padding:12px;color:var(--secondary-text-color);"
                    "font-style:italic;\">Suchbegriff eingeben</div>"
                ),
                "markdown": "<i>Suchbegriff eingeben</i>",
            },
        )

    @callback
    def _set_error(self, pattern: str, message: str) -> None:
        safe = (
            message.replace("&", "&amp;")
            .replace("<", "&lt;")
            .replace(">", "&gt;")
        )

        self.hass.states.async_set(
            self.result_entity,
            pattern[:255],
            {
                ATTR_FRIENDLY_NAME: "HA Log Search Results",
                "pattern": pattern,
                "parsed_filter": {},
                "count": 0,
                "total_matches": 0,
                "searched_sources": 0,
                "failed_sources": [],
                "last_update": dt_util.utcnow().isoformat(),
                "error": message,
                "results": [],
                "html": (
                    "<div style=\"padding:12px;color:var(--error-color);"
                    f"white-space:pre-wrap;\">{safe}</div>"
                ),
                "markdown": f"<b>Fehler:</b> {safe}",
            },
        )


async def async_setup(hass: HomeAssistant, config: dict[str, Any]) -> bool:
    conf = config.get(DOMAIN)

    if conf is None:
        return True

    manager = LogSearchManager(hass, conf)
    hass.data[DOMAIN] = manager

    await manager.async_start()

    async def async_handle_search(call: ServiceCall) -> None:
        await manager.async_search(call.data.get("pattern"))

    @callback
    def async_handle_clear(_call: ServiceCall) -> None:
        manager.async_clear()

    hass.services.async_register(
        DOMAIN,
        SERVICE_SEARCH,
        async_handle_search,
        schema=SERVICE_SEARCH_SCHEMA,
    )

    hass.services.async_register(
        DOMAIN,
        SERVICE_CLEAR,
        async_handle_clear,
    )

    return True
