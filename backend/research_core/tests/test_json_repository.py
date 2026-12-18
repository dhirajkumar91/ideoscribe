import json
import os
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path
from uuid import UUID

import pytest

from research_core.exceptions import RepositoryStorageError
from adapters.persistence.json_file import JSONFileRepository


def paper_record(*, document="paper.pdf", source_hash=None):
    metadata = {"analysis_id": None, "created_at": datetime.now(timezone.utc).isoformat(), "status": "success", "provider": {"provider": "mock", "model": "test-model", "usage": None}}
    source_metadata = {"requested_model": "test-model", "prompt_version": "paper-analysis-v1"}
    if source_hash:
        source_metadata["source_sha256"] = source_hash
    return {
        "metadata": metadata,
        "document_name": document,
        "source_metadata": source_metadata,
        "analysis": {
            "paper_title": document,
            "research_objectives": [], "problem_statement": "", "methodology": [],
            "algorithms": [], "datasets": [], "evaluation_metrics": [], "major_findings": [],
            "limitations": [], "unanswered_questions": [], "future_research_directions": [],
            "supporting_evidence": [],
        },
    }


def report_record(source_ids=None):
    return {
        "metadata": {"analysis_id": None, "created_at": datetime.now(timezone.utc).isoformat(), "status": "success", "provider": {"provider": "mock", "model": "test-model", "usage": None}},
        "configuration_applied": {},
        "source_analysis_ids": source_ids or [],
        "report": {"research_domain": "testing", "potential_research_gaps": []},
    }


def test_save_and_retrieve_all_record_types_and_utc_timestamps(tmp_path):
    repository = JSONFileRepository(tmp_path)
    paper_input = paper_record(source_hash="a" * 64)
    paper_input["analysis"]["GEMINI_API_KEY"] = "must-never-be-persisted"
    paper_input["analysis"]["notes"] = "GEMINI_API_KEY=sample-secret-value"
    paper_id = repository.save_paper_analysis(paper_input)
    gap_id = repository.save_gap_analysis(report_record([paper_id]))
    comparison_id = repository.save_comparison(report_record([paper_id]))

    assert UUID(paper_id) and UUID(gap_id) and UUID(comparison_id)
    assert repository.get_paper_analysis(paper_id)["metadata"]["analysis_id"] == paper_id
    assert repository.get_gap_analysis(gap_id)["source_analysis_ids"] == [paper_id]
    assert repository.get_comparison(comparison_id)["source_analysis_ids"] == [paper_id]
    assert repository.analysis_exists(paper_id) is True
    assert repository.analysis_exists("not-a-uuid") is False

    records = json.loads((tmp_path / "research_records.json").read_text(encoding="utf-8"))["records"]
    assert records[paper_id]["created_at"].endswith("Z")
    assert records[paper_id]["source_metadata"]["document_name"] == "paper.pdf"
    assert "GEMINI_API_KEY" not in json.dumps(records)
    stored_text = json.dumps(repository.get_paper_analysis(paper_id))
    assert "GEMINI_API_KEY" not in stored_text
    assert "sample-secret-value" not in stored_text


def test_data_survives_repository_recreation_and_idempotent_paper_save(tmp_path):
    first = JSONFileRepository(tmp_path)
    record = paper_record(source_hash="b" * 64)
    canonical_id = first.save_paper_analysis(record)
    assert first.save_paper_analysis(record) == canonical_id

    restarted = JSONFileRepository(tmp_path)
    assert restarted.get_paper_analysis(canonical_id)["analysis"]["paper_title"] == "paper.pdf"
    assert restarted.find_paper_analysis("b" * 64, model="test-model", prompt_version="paper-analysis-v1")["metadata"]["analysis_id"] == canonical_id
    assert len(restarted.list_paper_analyses()["items"]) == 1


def test_data_survives_a_new_python_process(tmp_path):
    repository = JSONFileRepository(tmp_path)
    record_id = repository.save_paper_analysis(paper_record(document="restart.pdf"))
    code = (
        "import json,sys; from adapters.persistence.json_file import JSONFileRepository; "
        "r=JSONFileRepository(sys.argv[1]); d=r.get_paper_analysis(sys.argv[2]); "
        "print(json.dumps({'id':d['metadata']['analysis_id'],'title':d['analysis']['paper_title']}))"
    )
    result = subprocess.run(
        [sys.executable, "-c", code, str(tmp_path), record_id],
        cwd=Path(__file__).resolve().parents[2],
        env={**os.environ, "PYTHONDONTWRITEBYTECODE": "1"},
        check=True,
        capture_output=True,
        text=True,
    )
    assert json.loads(result.stdout) == {"id": record_id, "title": "restart.pdf"}


def test_missing_records_are_empty_and_corrupt_storage_is_actionable(tmp_path):
    repository = JSONFileRepository(tmp_path)
    assert repository.get_paper_analysis(str(UUID(int=1))) is None
    assert repository.list_paper_analyses()["total"] == 0
    repository.store_path.write_text("{broken", encoding="utf-8")
    with pytest.raises(RepositoryStorageError, match="corrupted"):
        repository.list_paper_analyses()


def test_structurally_invalid_stored_data_is_rejected(tmp_path):
    repository = JSONFileRepository(tmp_path)
    repository.store_path.write_text(json.dumps({"schema_version": 1, "records": {"broken": {}}}), encoding="utf-8")
    with pytest.raises(RepositoryStorageError, match="corrupted"):
        repository.analysis_exists("00000000-0000-0000-0000-000000000001")


def test_listing_pagination_and_validation(tmp_path):
    repository = JSONFileRepository(tmp_path)
    ids = [repository.save_paper_analysis(paper_record(document=f"paper-{index}.pdf")) for index in range(5)]
    first = repository.list_paper_analyses(offset=0, limit=2)
    second = repository.list_paper_analyses(offset=2, limit=2)
    assert first["total"] == 5 and len(first["items"]) == 2 and len(second["items"]) == 2
    assert not ({item["analysis_id"] for item in first["items"]} & {item["analysis_id"] for item in second["items"]})
    with pytest.raises(ValueError): repository.list_paper_analyses(offset=-1)
    with pytest.raises(ValueError): repository.list_paper_analyses(limit=501)
    assert set(ids) == {item["analysis_id"] for item in repository.list_paper_analyses(limit=10)["items"]}


def test_concurrent_writes_are_not_lost(tmp_path):
    repositories = [JSONFileRepository(tmp_path) for _ in range(8)]
    def save(index):
        return repositories[index % len(repositories)].save_gap_analysis(report_record([str(UUID(int=index + 1))]))
    with ThreadPoolExecutor(max_workers=8) as pool:
        ids = list(pool.map(save, range(48)))
    repository = JSONFileRepository(tmp_path)
    assert len(set(ids)) == 48
    assert all(repository.analysis_exists(record_id) for record_id in ids)
    stored = json.loads(repository.store_path.read_text(encoding="utf-8"))["records"]
    assert len(stored) == 48
    assert not list(Path(tmp_path).glob("*.tmp"))


def test_concurrent_process_writes_are_serialized(tmp_path):
    code = r'''import json,sys
from datetime import datetime,timezone
from adapters.persistence.json_file import JSONFileRepository
r=JSONFileRepository(sys.argv[1]); i=sys.argv[2]
d={"metadata":{"analysis_id":None,"created_at":datetime.now(timezone.utc).isoformat(),"status":"success","provider":{"provider":"mock","model":"m","usage":None}},"configuration_applied":{},"source_analysis_ids":[],"report":{"worker":i}}
print(r.save_gap_analysis(d))'''

    def run_worker(index):
        return subprocess.run(
            [sys.executable, "-c", code, str(tmp_path), str(index)],
            cwd=Path(__file__).resolve().parents[2],
            env={**os.environ, "PYTHONDONTWRITEBYTECODE": "1"},
            check=True,
            capture_output=True,
            text=True,
        ).stdout.strip()

    with ThreadPoolExecutor(max_workers=6) as pool:
        ids = list(pool.map(run_worker, range(6)))
    repository = JSONFileRepository(tmp_path)
    assert len(set(ids)) == 6
    assert all(repository.analysis_exists(record_id) for record_id in ids)
    assert len(json.loads(repository.store_path.read_text(encoding="utf-8"))["records"]) == 6
