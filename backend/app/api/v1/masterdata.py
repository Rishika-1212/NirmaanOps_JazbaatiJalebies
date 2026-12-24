"""Projects, sites, materials, vendors, workers, equipment, tasks and contract rates."""

from typing import Any
from uuid import UUID

from fastapi import APIRouter
from fastapi.responses import JSONResponse

from app.api.deps import App, CurrentPrincipal, IdempotencyKey, envelope_for, read, respond, write
from app.application import buying, masterdata

router = APIRouter(tags=["master data"])
PATHS = {
    "projects": "/projects", "sites": "/sites", "materials": "/materials", "vendors": "/vendors",
    "workers": "/workers", "site_equipment": "/equipment", "tasks": "/tasks",
    "contract_rates": "/contract-rates",
}


def _update_route(path: str, entity: str, command: str) -> None:
    patch: Any = masterdata.UPDATE_MODELS[entity]
    async def update(id: UUID, body: patch, app: App, principal: CurrentPrincipal,
                     key: IdempotencyKey) -> JSONResponse:
        payload = {"id": str(id), "changes": body.model_dump(mode="json", exclude_unset=True)}
        return respond(await app.execute(envelope_for(app, principal, key, command, payload),
                                         principal))

    update.__name__ = f"update_{entity}"
    router.add_api_route(f"{path}/{{id}}", update, methods=["PATCH"])


read(router, "/vendors/{vendor_id}/reliability", buying.vendor_reliability)
for _entity, _path in PATHS.items():
    _name = masterdata.MASTER[_entity][0]
    read(router, _path, masterdata.list_master, entity=_entity)
    write(router, "POST", _path, f"{_name}.create", 201)
    read(router, f"{_path}/{{id}}", masterdata.get_master, entity=_entity)
    _update_route(_path, _entity, f"{_name}.update")
