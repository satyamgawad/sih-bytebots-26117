"""Reproducible local correctness/latency check; no Ollama, Qdrant or user data."""

import asyncio
import json
import tempfile
from io import BytesIO
from pathlib import Path
from time import perf_counter

from fastapi import UploadFile

from app.data_analysis.service import LocalSpreadsheetAnalysisService
from app.documents.service import DocumentIngestionService


def main():
    with tempfile.TemporaryDirectory(prefix="sih-benchmark-") as folder:
        root = Path(folder)
        content = "Name,Age,Gender,City\n" + "\n".join(f"Member {i},{20 + i % 50},{'Male' if i % 2 == 0 else 'Female'},City {i % 4}" for i in range(10000))
        documents = DocumentIngestionService(root, 50)
        document = asyncio.run(documents.ingest_document(UploadFile(filename="benchmark.csv", file=BytesIO(content.encode()))))
        service = LocalSpreadsheetAnalysisService(root)
        records = []
        for attempt in range(2):
            start = perf_counter()
            result = service.analyze(document.document_id, "Find male members aged 26-49, sort age descending, show count and average age")
            duration = round((perf_counter() - start) * 1000, 2)
            assert len(result.all_rows) == 2400
            assert result.statistics["Average Age"] == "37"
            assert all(float(a[1]) >= float(b[1]) for a, b in zip(result.all_rows, result.all_rows[1:]))
            records.append({"run": "cold" if attempt == 0 else "cached", "source_rows": 10000, "matching_rows": len(result.all_rows), "milliseconds": duration, "correct": True})
        print(json.dumps(records, indent=2))


if __name__ == "__main__":
    main()
