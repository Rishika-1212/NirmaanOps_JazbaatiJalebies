"""Organisation onboarding: create a company and its first OWNER account."""

from __future__ import annotations

from typing import Annotated, Literal

from fastapi import APIRouter, Response
from pydantic import ConfigDict, Field, SecretStr

from app.api.v1.auth import HttpConfig, Service, SessionResponse, _session_response
from app.application.errors import AppError
from app.application.schemas import Name, Phone, Strict

INDUSTRY_MAP: dict[str, str] = {
    "RESIDENTIAL": "civil_rcc",
    "COMMERCIAL": "civil_rcc",
    "INFRASTRUCTURE": "road_earthwork",
    "INTERIORS": "mep_interiors",
    "civil_rcc": "civil_rcc",
    "road_earthwork": "road_earthwork",
    "mep_interiors": "mep_interiors",
}

IndustryChoice = Literal[
    "RESIDENTIAL",
    "COMMERCIAL",
    "INFRASTRUCTURE",
    "INTERIORS",
    "civil_rcc",
    "road_earthwork",
    "mep_interiors",
]


class OnboardingOwner(Strict):
    """Password keeps exact characters typed, including trailing spaces."""

    model_config = ConfigDict(str_strip_whitespace=False)

    name: Name
    phone: Phone
    password: Annotated[SecretStr, Field(min_length=1, max_length=128)]


class OnboardingRequest(Strict):
    org_name: Name
    industry_template: IndustryChoice
    payroll_cycle: Literal["WEEKLY", "FORTNIGHTLY", "MONTHLY"]
    voice_lang: Literal["mr", "hi", "en", "hinglish"] = "en"
    owner: OnboardingOwner | None = None


router = APIRouter(tags=["onboarding"])


@router.post("/onboarding", status_code=201)
async def complete_onboarding(
    body: OnboardingRequest, response: Response, service: Service, config: HttpConfig
) -> SessionResponse:
    if body.owner is None:
        raise AppError(
            400, "OWNER_REQUIRED",
            "Owner account details are required to set up a new company.",
            "error.onboarding.owner_required",
        )
    owner_name = body.owner.name.strip()
    if not owner_name:
        raise AppError(
            422, "VALIDATION_ERROR", "Enter the owner's name.", "error.validation.failed"
        )
    session = await service.onboard(
        org_name=body.org_name,
        industry_template=INDUSTRY_MAP[body.industry_template],
        payroll_cycle=body.payroll_cycle,
        voice_lang=body.voice_lang,
        owner_name=owner_name,
        owner_phone=body.owner.phone,
        owner_secret=body.owner.password.get_secret_value(),
    )
    return _session_response(response, config, session)
