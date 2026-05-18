from fastapi import APIRouter, Query, Depends, HTTPException
from fastapi.responses import FileResponse
from pathlib import Path
from typing import Optional

from src.models.mantenimiento import (
    MattoRequest, MattoParams, MattoUpdate,
    FinalizarRequest, FinalizarResponse,
)
from src.services.mantenimiento_service import (
    set_mantto, search, get_Mtto, update,
    finalizar_mantenimiento,
    ORDENES_OUT_DIR,
)
from src.services.auth_service import require_role

router = APIRouter(prefix="/mantenimientos", tags=["mantenimientos"])


@router.get("/")
async def buscar_mantenimiento(
    filters: MattoParams = Depends(),
    limit: int = Query(10, ge=1, le=50),
    page: int = Query(1, ge=1),
    current_user: dict = Depends(require_role(3)),
):
    offset = (page - 1) * limit
    query_data = filters.model_dump(exclude_none=True)
    return await search(query_data, limit, offset)


@router.get("/{idMantenimiento}")
async def obtener_mantenimiento(
    idMantenimiento: int,
    current_user: dict = Depends(require_role(3)),
):
    return await get_Mtto(idMantenimiento)


@router.patch("/{idMantenimiento}")
async def update_matto(
    idMantenimiento: int,
    filter: MattoUpdate = Depends(),
    current_user: dict = Depends(require_role(3)),
):
    data = filter.model_dump(exclude_none=True)
    return await update(idMantenimiento, data)


@router.post("/")
async def mantenimiento(
    mantto: MattoRequest,
    current_user: dict = Depends(require_role(3)),
):
    return await set_mantto(mantto)


@router.post(
    "/{idMantenimiento}/finalizar",
    response_model=FinalizarResponse,
    status_code=200,
    summary="Finalizar mantenimiento, generar PDF y bloquear registro",
)
async def finalizar_mantenimiento_route(
    idMantenimiento: int,
    body: FinalizarRequest,
    current_user: dict = Depends(require_role(3)),
):
    """
    Finaliza el mantenimiento, compila el PDF con LaTeX,
    hashea el documento y bloquea el registro.

    Acceso:
    -------
    Requiere rol 3 (Ingeniero) o superior.
    Solo el técnico asignado puede finalizar su propio mantenimiento.
    """
    return await finalizar_mantenimiento(
        id_mantenimiento=idMantenimiento,
        verificado_por=body.verificadoPor,
        id_usuario_actual=current_user["idUsuario"],
    )


@router.get(
    "/{idMantenimiento}/pdf",
    summary="Previsualizar PDF de la orden de mantenimiento",
)
async def preview_pdf(
    idMantenimiento: int,
    current_user: dict = Depends(require_role(3)),
):
    """
    Sirve el PDF generado para previsualización en el navegador.
    """
    mantto = await get_Mtto(idMantenimiento)

    if not mantto.get("rutaPDF"):
        raise HTTPException(status_code=404, detail="Este mantenimiento no tiene PDF generado.")

    ruta = Path(mantto["rutaPDF"])
    if not ruta.exists():
        raise HTTPException(status_code=404, detail="Archivo PDF no encontrado en disco.")

    return FileResponse(
        path=str(ruta),
        media_type="application/pdf",
        filename=ruta.name,
        headers={"Content-Disposition": "inline"},
    )