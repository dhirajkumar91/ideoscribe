import json

from fastapi import APIRouter, File, Form, HTTPException, UploadFile
from pydantic import ValidationError

from api.schemas.research_gap import ResearchGapConfig
from api.services.quick_tools import (
    MAX_PDF_BYTES,
    analyze_paper,
    run_cross_paper,
    run_research_gap,
)
from auth.ai_limit import check_daily_ai_limit

router = APIRouter()


def _upload_payload(upload: UploadFile):
    return upload.filename or "research_paper.pdf", upload.file.read(MAX_PDF_BYTES + 1)


@router.post("/paper-analysis")
def paper_analysis(file: UploadFile = File(...)):
    check_daily_ai_limit()
    return analyze_paper(*_upload_payload(file))


@router.post("/research-gap")
def research_gap(
    files: list[UploadFile] = File(...),
    config: str | None = Form(default=None),
):
    config_data = None
    if config:
        try:
            config_data = ResearchGapConfig.model_validate(json.loads(config)).model_dump()
        except (json.JSONDecodeError, ValidationError, TypeError) as error:
            raise HTTPException(status_code=422, detail=f"Invalid research-gap config: {error}") from error
    check_daily_ai_limit()
    return run_research_gap([_upload_payload(upload) for upload in files], config_data)


@router.post("/cross-paper-analysis")
def cross_paper_analysis(files: list[UploadFile] = File(...)):
    check_daily_ai_limit()
    return run_cross_paper([_upload_payload(upload) for upload in files])
