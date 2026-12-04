"""Supervisor API client for HA Log Search."""

from __future__ import annotations

import asyncio
import logging
import os
from typing import Any
from urllib.parse import quote

from aiohttp import ClientSession, ClientTimeout, UnixConnector

from .parser import strip_ansi

_LOGGER = logging.getLogger(__name__)
REQUEST_TIMEOUT = ClientTimeout(total=20)


class SupervisorLogClient:
    def __init__(self, source_lines: int) -> None:
        self._source_lines = source_lines
        self._socket_path = os.environ.get("SUPERVISOR_SOCKET")
        self._base_url = "http://localhost"

    @property
    def available(self) -> bool:
        return bool(self._socket_path)

    def _session(self) -> ClientSession:
        """Erstellt eine Session, die über den Supervisor-Unix-Socket verbindet."""
        return ClientSession(
            connector=UnixConnector(path=self._socket_path),
            timeout=REQUEST_TIMEOUT,
        )

    async def _get_json(self, path: str) -> Any:
        url = f"{self._base_url}{path}"

        async with self._session() as session:
            async with session.get(url) as response:
                response.raise_for_status()
                payload = await response.json()

        if isinstance(payload, dict) and "data" in payload:
            return payload["data"]

        return payload

    async def _get_log(self, path: str) -> str:
        url = f"{self._base_url}{path}"

        params = {
            "lines": str(self._source_lines),
            "no_colors": "",
            "verbose": "",
        }

        async with self._session() as session:
            async with session.get(url, params=params) as response:
                response.raise_for_status()
                text = await response.text()

        return strip_ansi(text)

    async def get_installed_addons(self) -> list[dict[str, str]]:
        data = await self._get_json("/addons")

        if isinstance(data, dict):
            addons = data.get("addons", [])
        elif isinstance(data, list):
            addons = data
        else:
            addons = []

        result: list[dict[str, str]] = []

        for addon in addons:
            if not isinstance(addon, dict):
                continue

            installed = addon.get("installed", True)
            if installed is False or installed is None:
                continue

            slug = addon.get("slug")
            if not slug:
                continue

            result.append(
                {
                    "slug": str(slug),
                    "name": str(addon.get("name") or slug),
                }
            )

        return result

    async def get_all_logs(self) -> tuple[list[tuple[str, str]], list[str]]:
        addons = await self.get_installed_addons()

        sources: list[tuple[str, str]] = [
            ("CORE", "/core/logs"),
            ("SUPERVISOR", "/supervisor/logs"),
            ("HOST", "/host/logs"),
        ]

        for addon in addons:
            sources.append(
                (
                    addon["name"],
                    f"/addons/{quote(addon['slug'], safe='')}/logs",
                )
            )

        responses = await asyncio.gather(
            *[self._get_log(path) for _, path in sources],
            return_exceptions=True,
        )

        logs: list[tuple[str, str]] = []
        failed: list[str] = []

        for (name, _path), response in zip(sources, responses, strict=True):
            if isinstance(response, BaseException):
                failed.append(name)
                _LOGGER.warning("Unable to read log source %s: %s", name, response)
                continue

            logs.append((name, response))

        return logs, failed
