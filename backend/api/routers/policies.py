"""HR policy documents (read-only; the policy agent arrives in Phase 7)."""
from fastapi import APIRouter

from api.deps import AUTHENTICATED
from hrms.policy_manager import PolicyManager

router = APIRouter(prefix="/api/policies", tags=["policies"], dependencies=AUTHENTICATED)
policies = PolicyManager()


@router.get("", summary="Available policy documents")
def list_policies() -> list[dict]:
    return policies.list_policies()


@router.get("/{name}", summary="One policy document (Markdown)")
def get_policy(name: str) -> dict:
    return policies.get_policy(name)
