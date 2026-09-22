"""Create, query, and remove a synthetic local Qdrant collection for Phase 5 QA."""

from app.rag.qdrant import LocalQdrantClient


COLLECTION = "phase5_synthetic_smoke_test"


def main() -> None:
    client = LocalQdrantClient("http://127.0.0.1:6333")
    try:
        client.delete_collection(COLLECTION)
    except Exception:
        pass
    try:
        client.ensure_collection(COLLECTION, 3)
        client.upsert_points(
            COLLECTION,
            [
                {
                    "id": "00000000-0000-0000-0000-000000000005",
                    "vector": [0.2, 0.4, 0.6],
                    "payload": {"document_id": "synthetic-document", "text": "synthetic vector"},
                }
            ],
        )
        results = client.search(COLLECTION, [0.2, 0.4, 0.6], limit=1)
        assert results and results[0]["payload"]["document_id"] == "synthetic-document"
        print("Local Qdrant upsert/search verification passed.")
    finally:
        client.delete_collection(COLLECTION)


if __name__ == "__main__":
    main()
