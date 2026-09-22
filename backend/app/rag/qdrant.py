"""Small REST client restricted to a local Qdrant instance."""

from __future__ import annotations

import json
from time import perf_counter
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.parse import quote, urlparse
from urllib.request import Request, urlopen

from app.audit.service import LocalAuditService


class QdrantError(RuntimeError):
    """Base error for local vector-store operations."""


class NonLocalQdrantEndpointError(QdrantError):
    """Raised when an endpoint would direct document vectors off the machine."""


class QdrantUnavailableError(QdrantError):
    """Raised when the configured local Qdrant instance cannot be reached."""


class QdrantNotFoundError(QdrantError):
    """Raised for an absent local collection."""


class LocalQdrantClient:
    """Uses only loopback HTTP, matching the local-first RAG deployment."""

    _LOCAL_HOSTS = {"localhost", "127.0.0.1", "::1"}

    def __init__(
        self,
        base_url: str,
        timeout_seconds: int = 30,
        audit_service: LocalAuditService | None = None,
    ) -> None:
        parsed = urlparse(base_url)
        if (
            parsed.scheme != "http"
            or parsed.hostname not in self._LOCAL_HOSTS
            or parsed.username
            or parsed.password
        ):
            raise NonLocalQdrantEndpointError(
                "Qdrant must use an unauthenticated HTTP loopback endpoint."
            )
        self.base_url = base_url.rstrip("/")
        self.timeout_seconds = timeout_seconds
        self.audit_service = audit_service

    def ensure_collection(self, collection: str, vector_size: int) -> None:
        """Create a cosine collection when absent and reject dimension mismatches."""
        if vector_size <= 0:
            raise QdrantError("Vector size must be positive.")
        try:
            result = self._request("GET", f"/collections/{self._collection_path(collection)}")
        except QdrantNotFoundError:
            self._request(
                "PUT",
                f"/collections/{self._collection_path(collection)}",
                {"vectors": {"size": vector_size, "distance": "Cosine"}},
            )
            return

        try:
            configured_size = result["result"]["config"]["params"]["vectors"]["size"]
        except (KeyError, TypeError) as error:
            raise QdrantError("Qdrant returned an invalid collection configuration.") from error
        if configured_size != vector_size:
            raise QdrantError(
                "The existing Qdrant collection uses a different embedding dimension. "
                "Choose a matching model or recreate the local collection intentionally."
            )

    def upsert_points(self, collection: str, points: list[dict[str, Any]]) -> None:
        if not points:
            return
        self._request(
            "PUT",
            f"/collections/{self._collection_path(collection)}/points?wait=true",
            {"points": points},
        )

    def delete_document_points(self, collection: str, document_id: str) -> None:
        self._request(
            "POST",
            f"/collections/{self._collection_path(collection)}/points/delete?wait=true",
            {
                "filter": {
                    "must": [
                        {"key": "document_id", "match": {"value": document_id}},
                    ]
                }
            },
        )

    def delete_collection(self, collection: str) -> None:
        """Remove a collection; used only by the synthetic local verification script."""
        self._request("DELETE", f"/collections/{self._collection_path(collection)}")

    def probe(self) -> None:
        """Confirm that the local Qdrant HTTP service is reachable without changing data."""
        self._request("GET", "/collections")

    def search(self, collection: str, vector: list[float], limit: int, document_id: str | None = None) -> list[dict[str, Any]]:
        if not vector or limit <= 0:
            return []
        response = self._request(
            "POST",
            f"/collections/{self._collection_path(collection)}/points/query",
            {
                "query": vector,
                "limit": limit,
                "with_payload": True,
                "with_vector": False,
                **({"filter": {"must": [{"key": "document_id", "match": {"value": document_id}}]}} if document_id else {}),
            },
        )
        try:
            points = response["result"]["points"]
        except (KeyError, TypeError) as error:
            raise QdrantError("Qdrant returned an invalid search response.") from error
        if not isinstance(points, list):
            raise QdrantError("Qdrant returned invalid search points.")
        return points

    @staticmethod
    def _collection_path(collection: str) -> str:
        if not collection.replace("_", "").replace("-", "").isalnum():
            raise QdrantError("Invalid collection name.")
        return quote(collection, safe="_-")

    def _request(
        self,
        method: str,
        path: str,
        payload: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        started_at = perf_counter()
        data = json.dumps(payload).encode("utf-8") if payload is not None else None
        request = Request(
            f"{self.base_url}{path}",
            data=data,
            method=method,
            headers={"Content-Type": "application/json"},
        )
        try:
            with urlopen(request, timeout=self.timeout_seconds) as response:
                body = json.loads(response.read().decode("utf-8"))
        except HTTPError as error:
            self._record_outbound(method, path, "failed", started_at)
            if error.code == 404:
                raise QdrantNotFoundError("The requested local Qdrant collection was not found.") from error
            raise QdrantError(f"Qdrant returned HTTP {error.code}.") from error
        except (URLError, TimeoutError) as error:
            self._record_outbound(method, path, "failed", started_at)
            raise QdrantUnavailableError(
                "The local Qdrant service is unavailable. Start it with Docker Compose."
            ) from error
        except json.JSONDecodeError as error:
            self._record_outbound(method, path, "failed", started_at)
            raise QdrantError("Qdrant returned malformed JSON.") from error
        if not isinstance(body, dict):
            self._record_outbound(method, path, "failed", started_at)
            raise QdrantError("Qdrant returned an invalid response object.")
        self._record_outbound(method, path, "completed", started_at)
        return body

    def _record_outbound(self, method: str, path: str, status: str, started_at: float) -> None:
        """Keep endpoint-level local transport metadata, never vectors or document text."""
        if self.audit_service is None:
            return
        try:
            self.audit_service.record(
                category="outbound_request",
                component="qdrant",
                operation=f"{method} {path.split('?', maxsplit=1)[0]}",
                status="completed" if status == "completed" else "failed",
                inference_location="local_qdrant",
                duration_ms=round((perf_counter() - started_at) * 1000, 2),
                details={"destination_scope": "loopback"},
            )
        except (OSError, ValueError):
            return
