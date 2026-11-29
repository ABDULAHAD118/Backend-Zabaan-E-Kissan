"""
Plant disease detection router.
POST /disease/predict  – Upload a leaf image for disease classification.
GET  /disease/classes  – List all supported disease class names.
"""
import logging
from typing import Optional
from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from starlette.concurrency import run_in_threadpool
from ..dependencies import Identity, get_db, get_identity, get_ml_model
from ..services import account_service as acc
from ..services import disease_service
from ..schemas.disease import PredictionResponse
from ..core import config
logger = logging.getLogger(__name__)
router = APIRouter(prefix="/disease", tags=["Disease Detection"])
_ALLOWED_CONTENT_TYPES = {"image/jpeg", "image/jpg", "image/png", "image/webp"}
@router.get("/classes", summary="List all supported disease class names")
async def get_classes():
    return {"total": len(config.CLASS_NAMES), "classes": config.CLASS_NAMES}
@router.post(
    "/predict",
    response_model=PredictionResponse,
    summary="Detect plant disease from a leaf image",
    description=(
        "Upload a plant leaf image (JPEG / PNG / WebP) and receive a disease "
        "classification with confidence score, severity, and treatment recommendations."
    ),
)
async def predict(
    file: UploadFile = File(..., description="Plant leaf image (JPG or PNG)"),
    client_id: Optional[str] = Form(None, max_length=64, description="App-side scan id, kept in history"),
    model=Depends(get_ml_model),
    identity: Identity = Depends(get_identity),
):
    if model is None:
        raise HTTPException(
            status_code=503,
            detail="Disease detection model is not loaded yet. Please try again shortly.",
        )
    if file.content_type not in _ALLOWED_CONTENT_TYPES:
        raise HTTPException(
            status_code=400,
            detail=(
                f"Unsupported file type '{file.content_type}'. "
                "Please upload a JPEG, PNG, or WebP image."
            ),
        )
    image_bytes = await file.read()
    if not image_bytes:
        raise HTTPException(status_code=400, detail="Uploaded file is empty.")
    # Before counting a guest scan, so a wrong photo doesn't use up a free try
    if not await run_in_threadpool(disease_service.looks_like_plant, image_bytes):
        raise HTTPException(status_code=422, detail={
            "code": "not_plant",
            "message": "This doesn't look like a plant. Take a clear photo of a crop leaf and try again.",
        })

    db = get_db().db
    if identity.guest_id:
        try:
            acc.consume_guest_quota(db, identity.guest_id, "scan")
        except acc.GuestLimitReached as exc:
            raise HTTPException(status_code=403, detail=exc.detail())
    try:
        result = disease_service.run_inference(model, image_bytes)
    except Exception:
        if identity.guest_id:
            acc.refund_guest_quota(db, identity.guest_id, "scan")
        raise
    response = PredictionResponse(**result)
    if identity.user_id:
        acc.save_scan(db, identity.user_id, response.model_dump(), client_id)
    return response
