"""Async client for the TubeArchivist REST API."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any
from urllib.parse import quote

import httpx

DEFAULT_TIMEOUT = 30.0


@dataclass(frozen=True, slots=True)
class QueueResult:
    """Result of a successful ``POST /api/download/`` call."""

    task_id: str | None
    message: str


@dataclass(frozen=True, slots=True)
class TaskStartResult:
    """Result of a successful ``POST /api/task/by-name/<name>/`` call."""

    task_id: str | None
    message: str


class TAError(Exception):
    """A user-facing TubeArchivist error."""

    def __init__(self, message: str, *, status: int | None = None) -> None:
        super().__init__(message)
        self.message = message
        self.status = status


class TAClient:
    """Small async wrapper around the TubeArchivist API."""

    def __init__(
        self,
        *,
        host: str,
        token: str,
        timeout: float = DEFAULT_TIMEOUT,
        verify_ssl: bool = True,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self._client = httpx.AsyncClient(
            base_url=host.rstrip("/"),
            headers={
                "Authorization": f"Token {token}",
                "Accept": "application/json",
            },
            timeout=httpx.Timeout(timeout),
            verify=verify_ssl,
            transport=transport,
        )

    async def __aenter__(self) -> TAClient:
        return self

    async def __aexit__(self, *exc_info: object) -> None:
        await self.close()

    async def close(self) -> None:
        await self._client.aclose()

    async def _request(self, method: str, path: str, **kwargs: Any) -> httpx.Response:
        try:
            return await self._client.request(method, path, **kwargs)
        except httpx.TimeoutException as exc:
            raise TAError("TubeArchivist request timed out.") from exc
        except httpx.HTTPError as exc:
            raise TAError(f"Could not reach TubeArchivist: {exc}") from exc

    @staticmethod
    def _json(response: httpx.Response) -> Any:
        try:
            return response.json()
        except ValueError as exc:
            raise TAError(
                "TubeArchivist returned an invalid JSON response.",
                status=response.status_code,
            ) from exc

    @staticmethod
    def _detail(response: httpx.Response) -> str:
        try:
            data = response.json()
        except ValueError:
            text = response.text.strip()
            return text[:200] if text else ""
        if isinstance(data, dict):
            for key in ("detail", "message", "error"):
                value = data.get(key)
                if isinstance(value, str) and value.strip():
                    return value.strip()
        return ""

    def _error(self, response: httpx.Response) -> TAError:
        status = response.status_code
        detail = self._detail(response)
        if status == 400:
            message = "TubeArchivist rejected the request (400)"
        elif status == 401:
            message = "TubeArchivist authentication failed (401). Check TA_API_TOKEN."
        elif status == 403:
            message = (
                "TubeArchivist denied the request (403). "
                "The API token needs admin permissions."
            )
        elif status == 404:
            message = "TubeArchivist resource not found (404)"
        elif status >= 500:
            message = f"TubeArchivist server error ({status})"
        else:
            message = f"TubeArchivist request failed ({status})"
        if detail:
            message = f"{message}: {detail}"
        return TAError(message, status=status)

    async def add_to_queue(
        self,
        youtube_ids: Sequence[str],
        *,
        autostart: bool = True,
        flat: bool = False,
    ) -> QueueResult:
        if not youtube_ids:
            raise ValueError("youtube_ids must not be empty")

        params: dict[str, str] = {}
        if autostart:
            params["autostart"] = "true"
        if flat:
            params["flat"] = "true"

        payload = {
            "data": [
                {"youtube_id": youtube_id, "status": "pending"}
                for youtube_id in youtube_ids
            ]
        }
        response = await self._request("POST", "/api/download/", params=params, json=payload)
        if response.status_code not in (200, 201):
            raise self._error(response)

        task_id, message = self._parse_task_start(response, "add to queue task started")
        return QueueResult(task_id=task_id, message=message)

    def _parse_task_start(
        self, response: httpx.Response, default_message: str
    ) -> tuple[str | None, str]:
        data = self._json(response)
        if not isinstance(data, dict):
            raise TAError(
                "Unexpected response from TubeArchivist.",
                status=response.status_code,
            )

        task_id = data.get("task_id")
        if task_id is not None and not isinstance(task_id, str):
            task_id = str(task_id)
        message = data.get("message")
        if not isinstance(message, str) or not message.strip():
            message = default_message
        return task_id or None, message.strip()

    async def start_task(self, task_name: str) -> TaskStartResult:
        encoded = quote(task_name, safe="")
        detail = ""
        for path in (f"/api/task/by-name/{encoded}/", f"/api/task-name/{encoded}/"):
            response = await self._request("POST", path)
            if response.status_code == 404:
                detail = self._detail(response)
                continue
            if response.status_code not in (200, 201):
                raise self._error(response)
            task_id, message = self._parse_task_start(response, "task started")
            return TaskStartResult(task_id=task_id, message=message)
        message = f"TubeArchivist could not start task {task_name} (404)"
        if detail:
            message = f"{message}: {detail}"
        raise TAError(message, status=404)

    async def get_queue(self) -> list[dict[str, Any]]:
        response = await self._request("GET", "/api/download/", params={"filter": "pending"})
        if response.status_code == 404:
            return []
        if response.status_code != 200:
            raise self._error(response)

        data = self._json(response)
        if isinstance(data, dict):
            items = data.get("data")
        elif isinstance(data, list):
            items = data
        else:
            items = None
        if not items:
            return []
        return [item for item in items if isinstance(item, dict)]

    async def get_task(self, task_id: str) -> dict[str, Any]:
        encoded = quote(task_id, safe="")
        for path in (f"/api/task/by-id/{encoded}/", f"/api/task-id/{encoded}/"):
            response = await self._request("GET", path)
            if response.status_code == 404:
                continue
            if response.status_code != 200:
                raise self._error(response)
            data = self._json(response)
            if isinstance(data, dict):
                return data
            raise TAError(
                "Unexpected task response from TubeArchivist.",
                status=response.status_code,
            )
        raise TAError(f"Task {task_id} was not found in TubeArchivist.", status=404)

    async def get_tasks_by_name(self, task_name: str) -> list[dict[str, Any]]:
        encoded = quote(task_name, safe="")
        for path in (f"/api/task/by-name/{encoded}/", f"/api/task-name/{encoded}/"):
            response = await self._request("GET", path)
            if response.status_code == 404:
                continue
            if response.status_code != 200:
                raise self._error(response)
            data = self._json(response)
            if isinstance(data, list):
                return [item for item in data if isinstance(item, dict)]
            if isinstance(data, dict):
                return [data]
            return []
        raise TAError(f"Task name {task_name} was not found in TubeArchivist.", status=404)

    async def item_exists(self, kind: str, key: str) -> bool:
        prefix = {
            "video": "/api/video/",
            "playlist": "/api/playlist/",
            "channel": "/api/channel/",
        }.get(kind)
        if prefix is None:
            return False
        encoded = quote(key, safe="")
        response = await self._request("GET", f"{prefix}{encoded}/")
        if response.status_code == 200:
            return True
        if response.status_code == 404:
            return False
        raise self._error(response)

    async def ping(self) -> dict[str, Any]:
        response = await self._request("GET", "/api/ping/")
        if response.status_code != 200:
            raise self._error(response)
        data = self._json(response)
        if not isinstance(data, dict):
            raise TAError(
                "Unexpected ping response from TubeArchivist.",
                status=response.status_code,
            )
        return data
