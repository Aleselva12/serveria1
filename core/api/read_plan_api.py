"""Owner's single durable read plan. No model-supplied task definitions."""

import os
from typing import Literal
from uuid import UUID

from fastapi import APIRouter, HTTPException, Response
from pydantic import BaseModel, ConfigDict, Field

from core.domain import read_plan

router = APIRouter(prefix="/api/v1/runtime/read-plan", tags=["Orchestration"])


class Goal(BaseModel):
    model_config = ConfigDict(extra="forbid")
    objective: str = Field(min_length=1, max_length=500)
    path: str = Field(min_length=1, max_length=500)


def perform(call, *args):
    if os.getenv("CORA_RUNTIME_MODE") != "server":
        raise HTTPException(409, "Il piano richiede il server CORA.")
    try:
        return call(*args)
    except PermissionError as exc:
        raise HTTPException(403, "Operazione non autorizzata.") from exc
    except Exception as exc:
        raise HTTPException(
            409,
            "Controlla lo stato del piano e il file nella Libreria IA. Serve testo leggibile entro 12.000 caratteri.",
        ) from exc


@router.get("")
def current(response: Response):
    response.headers["Cache-Control"] = "no-store"
    return perform(read_plan.status)


@router.post("", status_code=202)
def create(goal: Goal):
    perform(read_plan.create, goal.objective, goal.path)
    return {"accepted": True}


@router.post("/{identifier}/{action}")
def change(identifier: UUID, action: Literal["retry", "clear"]):
    perform(read_plan.control, str(identifier), action)
    return {"accepted": True}
