"""HR policy documents: read for everyone; upload and re-index for HR (the Policy agent searches this index)."""
from fastapi import APIRouter, Request
from pydantic import BaseModel, ConfigDict, Field

from api.deps import AUTHENTICATED
from api.limiter import limiter
from hrms.policy_manager import PolicyManager

router = APIRouter(prefix="/api/policies", tags=["policies"], dependencies=AUTHENTICATED)
policies = PolicyManager()


class PolicyUpload(BaseModel):
    """A policy document as Markdown text."""

    model_config = ConfigDict(extra="forbid")
    content: str = Field(..., min_length=1, max_length=250_000)



@router.get("", summary="Available policy documents")
def list_policies() -> list[dict]:
    return policies.list_policies()


@router.get("/index/status", summary="Search index status (HR only)")
def index_status() -> dict:
    return policies.index_status()


@router.post("/index", summary="Rebuild the search index (HR only)")
@limiter.limit("10/minute")
def reindex(request: Request) -> dict:
    return policies.reindex()


@router.get("/{name}", summary="One policy document (Markdown)")
def get_policy(name: str) -> dict:
    return policies.get_policy(name)


@router.put("/{name}", summary="Create or replace a policy document and re-index (HR only)")
@limiter.limit("10/minute")
def save_policy(request: Request, name: str, body: PolicyUpload) -> dict:
    return policies.save_policy(name, body.content)
