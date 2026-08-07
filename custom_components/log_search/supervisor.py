"""Supervisor API client for HA Log Search."""

from __future__ import annotations

import asyncio
import logging
import os
from typing import Any
from urllib.parse import quote

from aiohttp import ClientSession, ClientTimeout

from .const import SUPERVISOR_URL
from .parser import strip_ansi

_LOGGER = logging.getLogger(__name__)
REQUEST_TIMEOUT = ClientTimeout(total=20)


class SupervisorLogClient:
    def __init__(self, session: ClientSession, source_lines: int) -> None:
        self._session = session
        self._source_lines = source_lines

        self._token = os.environ.get("SUPERVISOR_TOKEN")
        supervisor = os.environ.get("SUPERVISOR", "").strip()

        if supervisor:
            if supervisor.startswith(("http://", "https://")):
                self._base_url = supervisor.rstrip("/")
            else:
                self._base_url = f"http://{supervisor.rstrip('/')}"
        else:
            self._base_url = SUPERVISOR_URL

    @property
    def available(self) -> bool:
        return bool(self._token)

    @property
    def headers(self) -> dict[str, str]:
        return {
            "Authorization": f"Bearer {self._token}",
            "Accept": "text/plain",
        }

    async def _get_json(self, path: str) -> Any:
        url = f"{self._base_url}{path}"

        async with self._session.get(
            url,
            headers=self.headers,
            timeout=REQUEST_TIMEOUT,
        ) as response:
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

        async with self._session.get(
            url,
            headers=self.headers,
            params=params,
            timeout=REQUEST_TIMEOUT,
        ) as response:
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
