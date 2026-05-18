from pydantic import BaseModel
from datetime import datetime
from typing import Optional


class MattoRequest(BaseModel):
    idOrden: int
    tipo: str
    rPor: int
    externo: bool
    rPorExt: int


class MattoUpdate(BaseModel):
    tipo: Optional[str] = None
    fechaInicio: Optional[datetime] = None
    fechaFin: Optional[datetime] = None
    realizadoPor: Optional[int] = None
    verificadoPor: Optional[int] = None
    realizadoPorExterno: Optional[int] = None


class MattoParams(BaseModel):
    idOrden: Optional[int] = None
    tipo: Optional[str] = None
    fechaInicio: Optional[datetime] = None
    fechaFin: Optional[datetime] = None
    realizadoPor: Optional[int] = None
    verificadoPor: Optional[int] = None
    externo: Optional[bool] = None
    realizadoPorExterno: Optional[int] = None


class FinalizarRequest(BaseModel):
    """
    Body para POST /mantenimientos/{idMantenimiento}/finalizar
    Lo ejecuta el técnico/ingeniero asignado a la orden.

    Campos:
    -------
    verificadoPor : Optional[int]
        FK → Usuario.idUsuario del ingeniero/encargado que verifica.
        Opcional.
    """
    verificadoPor: Optional[int] = None


class FinalizarResponse(BaseModel):
    idMantenimiento: int
    idOrden: int
    folio: str
    hashPDF: str
    rutaPDF: str
    urlPreview: str
    mensaje: str