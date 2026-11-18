from fastapi import HTTPException
from src.db.database import get_pool, build_dynamic_query
from src.core.config import BASE_URL
from datetime import datetime, timezone
from pathlib import Path
import base64
import hashlib
import shutil
import uuid
import os 

# Cambiar import
from src.services.latex_service import (
    sanitize_latex,
    compile_latex_to_pdf,
    markdown_to_latex,
    escribir_fragmento_latex,
)
from src.services.notificaciones_service import crear_notificacion_y_notificar

# Funciona tanto en Docker (/app) como fuera (directorio del proyecto)
BASE_DIR        = Path(os.getenv("DATA_DIR", "data"))
PLANTILLA_DIR   = BASE_DIR / "plantillas" / "Ordenes"
ORDENES_OUT_DIR = BASE_DIR / "ordenes"

ORDENES_OUT_DIR.mkdir(parents=True, exist_ok=True)

# ── Directorios ───────────────────────────────────────────────────────────────

# BASE_DIR        = Path("data")
# PLANTILLA_DIR   = BASE_DIR / "plantillas" / "Ordenes"
# ORDENES_OUT_DIR = BASE_DIR / "ordenes"

# ORDENES_OUT_DIR.mkdir(parents=True, exist_ok=True)


# ── Funciones existentes ──────────────────────────────────────────────────────

async def search(params: dict, limit: int = 10, offset: int = 0):
    pool = await get_pool()
    if pool is None:
        raise HTTPException(status_code=500, detail="DB no inicializada")

    WHITELIST = [
        "idOrden", "tipo",
        "fechaInicio", "fechaFin",
        "realizadoPor", "verificadoPor",
        "externo", "realizadoPorExterno",
    ]

    where_str, values = build_dynamic_query(params, WHITELIST)

    sql = f"""
        SELECT * FROM public."Mantenimiento"
        {where_str}
        ORDER BY "idMantenimiento"
        LIMIT ${len(values) + 1} OFFSET ${len(values) + 2}
    """

    full_values = [*values, limit, offset]
    rows = await pool.fetch(sql, *full_values)

    if not rows:
        raise HTTPException(status_code=404, detail="Mantenimiento no encontrado")

    return [dict(row) for row in rows]


async def mantto_exists(mantto):
    pool = await get_pool()
    async with pool.acquire() as conn:
        row = await conn.fetchrow(
            'SELECT 1 FROM public."Mantenimiento" WHERE "idOrden"=$1',
            mantto.idOrden,
        )
        return row is not None


async def id_exist(id):
    pool = await get_pool()
    async with pool.acquire() as conn:
        row = await conn.fetchrow(
            'SELECT 1 FROM public."Mantenimiento" WHERE "idMantenimiento"=$1',
            id,
        )
        return row is not None


async def get_Mtto(idMantenimiento):
    pool = await get_pool()
    if pool is None:
        raise HTTPException(status_code=500, detail="DB no inicializada")

    async with pool.acquire() as conn:
        row = await conn.fetchrow(
            'SELECT * FROM public."Mantenimiento" WHERE "idMantenimiento"=$1',
            idMantenimiento,
        )
        if row is None:
            raise HTTPException(status_code=404, detail="Mantenimiento no encontrado")
        return dict(row)


async def update(id, data):
    pool = await get_pool()
    if pool is None:
        raise HTTPException(status_code=500, detail="DB no inicializada")

    if not await id_exist(id):
        raise HTTPException(status_code=404, detail="Mantenimiento no encontrado")

    if not data:
        raise HTTPException(status_code=400, detail="Nada para actualizar")

    update_data = ", ".join(
        [f'"{k}" = ${i+1}' for i, k in enumerate(data.keys())]
    )
    query = f'UPDATE public."Mantenimiento" SET {update_data} WHERE "idMantenimiento" = ${len(data)+1}'
    values = list(data.values())
    values.append(id)

    async with pool.acquire() as conn:
        await conn.execute(query, *values)
        return {"status": "Mantenimiento actualizado con exito"}


async def set_mantto(mantto):
    pool = await get_pool()
    if pool is None:
        raise HTTPException(status_code=500, detail="DB no inicializada")

    if await mantto_exists(mantto):
        raise HTTPException(status_code=400, detail="Este equipo ya se encuentra en mantenimiento")

    now = datetime.now(timezone.utc)

    async with pool.acquire() as conn:
        await conn.fetchrow(
            """
            INSERT INTO public."Mantenimiento"(
                "idOrden", tipo, "fechaInicio",
                "realizadoPor", externo, "realizadoPorExterno"
            )
            VALUES ($1, $2, $3, $4, $5, $6)
            """,
            mantto.idOrden,
            mantto.tipo,
            now,
            mantto.rPor,
            mantto.externo,
            mantto.rPorExt,
        )
        return {"status": "Mantenimiento agregado con exito."}


# ── Finalizar ─────────────────────────────────────────────────────────────────

async def finalizar_mantenimiento(
    id_orden: int,
    verificado_por: int | None,
    id_usuario_actual: int,
    firma_tecnico_b64: str | None = None,
    firma_usuario_b64: str | None = None,
) -> dict:
    pool = await get_pool()
    if pool is None:
        raise HTTPException(status_code=500, detail="DB no inicializada")

    async with pool.acquire() as conn:

        # ── 1. Obtener mantenimiento por idOrden ──────────────────────────
        mantto = await conn.fetchrow(
            """
            SELECT * FROM public."Mantenimiento"
            WHERE "idOrden" = $1
            """,
            id_orden,
        )
        if mantto is None:
            raise HTTPException(status_code=404, detail="Mantenimiento no encontrado.")

        if mantto["bloqueado"]:
            raise HTTPException(status_code=409, detail="Este mantenimiento ya fue finalizado.")

        if mantto["realizadoPor"] != id_usuario_actual:
            raise HTTPException(
                status_code=403,
                detail="Solo el técnico asignado puede finalizar este mantenimiento.",
            )

        # ── 2. Obtener datos completos para el PDF ────────────────────────
        datos = await conn.fetchrow(
            """
            SELECT
                ot."folio",
                ot."descripcionFallo",
                ot."diagnostico",
                ot."descripcionServicio",
                ot."observaciones",
                ot."tipoOrden",
                ot."creadoPorUsuario",
                ot."creadoPorReportante",
                m."fechaInicio",
                m."fechaCierre",
                u."nombre" || ' ' || COALESCE(u."apellido", '') AS tecnico_nombre,
                e."nombre"       AS equipo_nombre,
                e."marca"        AS equipo_marca,
                e."modelo"       AS equipo_modelo,
                ei."numeroSerie" AS equipo_serie,
                ei."numeroGE"    AS equipo_ge,
                ei."UUID"        AS equipo_uuid,
                a_eq.nombre      AS equipo_area,
                COALESCE(u_sol."nombre" || ' ' || COALESCE(u_sol."apellido", ''), r."nombre") AS solicitante_nombre,
                COALESCE(u_sol."email", r."correo", r."telefono")                             AS solicitante_contacto,
                COALESCE(a_sol.nombre, 'Externo')                                             AS solicitante_area
            FROM public."Mantenimiento" m
            JOIN public."OrdenTrabajo"    ot    ON ot."idOrden"           = m."idOrden"
            JOIN public."EquipoInstalado" ei    ON ei."idEquipoInstalado" = ot."idEquipoInstalado"
            JOIN public."Equipo"          e     ON e."idEquipo"           = ei."idEquipo"
            JOIN public."Area"            a_eq  ON a_eq."idArea"          = ei."idArea"
            JOIN public."Usuario"         u     ON u."idUsuario"          = m."realizadoPor"
            LEFT JOIN public."Usuario"    u_sol ON u_sol."idUsuario"      = ot."creadoPorUsuario"
            LEFT JOIN public."Area"       a_sol ON a_sol."idArea"         = u_sol."idArea"
            LEFT JOIN public."Reportante" r     ON r."idReportante"       = ot."creadoPorReportante"
            WHERE m."idOrden" = $1
            """,
            id_orden,
        )

        if datos is None:
            raise HTTPException(status_code=422, detail="No se pudieron obtener los datos de la orden.")

        folio = datos["folio"]
        if not folio:
            raise HTTPException(status_code=422, detail="La orden no tiene folio asignado.")

        now = datetime.now(timezone.utc)

        # ── 3. Generar PDF ────────────────────────────────────────────────
        ruta_pdf, hash_pdf = await _generar_pdf(
            datos, folio, now, firma_tecnico_b64, firma_usuario_b64
        )

        # ── 4. Actualizar Mantenimiento ───────────────────────────────────
        await conn.execute(
            """
            UPDATE public."Mantenimiento"
            SET "bloqueado"     = true,
                "fechaCierre"   = $1,
                "hashPDF"       = $2,
                "rutaPDF"       = $3,
                "verificadoPor" = $4
            WHERE "idOrden" = $5
            """,
            now,
            hash_pdf,
            str(ruta_pdf),
            verificado_por,
            id_orden,
        )

        # ── 5. Actualizar OrdenTrabajo ────────────────────────────────────
        await conn.execute(
            """
            UPDATE public."OrdenTrabajo"
            SET "estado"      = 'finalizada',
                "fechaCierre" = $1
            WHERE "idOrden" = $2
            """,
            now,
            id_orden,
        )

        # ── 6. Sincronizar PlanMantenimiento ──────────────────────────────
        tipo_orden = datos["tipoOrden"]
        if tipo_orden in ("preventiva", "inspeccion"):
            await conn.execute(
                """
                UPDATE public."PlanMantenimiento"
                SET "ultimaEjecucion" = $1,
                    "idOrdenGenerada" = NULL
                WHERE "idOrdenGenerada" = $2
                """,
                now.date(),
                id_orden,
            )

    # ── 7. Notificar admins ───────────────────────────────────────────────
    await _notificar_admins_finalizada(pool, id_orden, folio)

    return {
        "idMantenimiento": mantto["idMantenimiento"],
        "idOrden":         id_orden,
        "folio":           folio,
        "hashPDF":         hash_pdf,
        "rutaPDF":         str(ruta_pdf),
        "urlPreview": f"{BASE_URL}/mantenimientos/orden/{id_orden}/pdf",
        "mensaje":         f"Orden {folio} finalizada correctamente.",
    }


async def _generar_pdf(
    datos: dict,
    folio: str,
    now: datetime,
    firma_tecnico_b64: str | None = None,
    firma_usuario_b64: str | None = None,
) -> tuple[Path, str]:
    id_trabajo   = str(uuid.uuid4())
    path_trabajo = ORDENES_OUT_DIR / id_trabajo

    print(f"[CWD] {os.getcwd()}")
    print(f"[PLANTILLA] {PLANTILLA_DIR.resolve()}")
    print(f"[PLANTILLA exists] {PLANTILLA_DIR.exists()}")
    print(f"[PLANTILLA contenido] {list(PLANTILLA_DIR.iterdir()) if PLANTILLA_DIR.exists() else 'NO EXISTE'}")

    try:
        # 1. Copiar plantilla — solo una vez, antes de todo
        shutil.copytree(PLANTILLA_DIR, path_trabajo)

        print(f"[LATEX] PLANTILLA_DIR: {PLANTILLA_DIR}")
        print(f"[LATEX] path_trabajo: {path_trabajo}")
        print(f"[LATEX] contenido copiado: {list(path_trabajo.iterdir())}")
        src_dir = path_trabajo / "src"
        print(f"[LATEX] src existe: {src_dir.exists()}")
        if src_dir.exists():
            print(f"[LATEX] contenido src: {list(src_dir.iterdir())}")

        # Decodificar firmas efímeras si se enviaron
        tiene_firma_tecnico = False
        if firma_tecnico_b64:
            try:
                raw_b64 = firma_tecnico_b64.split(",")[-1]
                img_bytes = base64.b64decode(raw_b64)
                (src_dir / "firma_tecnico.png").write_bytes(img_bytes)
                tiene_firma_tecnico = True
            except Exception as e:
                print(f"[WARN] Error decodificando firma técnico: {e}")

        tiene_firma_usuario = False
        if firma_usuario_b64:
            try:
                raw_b64 = firma_usuario_b64.split(",")[-1]
                img_bytes = base64.b64decode(raw_b64)
                (src_dir / "firma_usuario.png").write_bytes(img_bytes)
                tiene_firma_usuario = True
            except Exception as e:
                print(f"[WARN] Error decodificando firma usuario: {e}")

        # 2. Inyectar variables simples
        _escribir_variables(
            datos,
            folio,
            now,
            path_trabajo / "src" / "variables.tex",
            tiene_firma_tecnico=tiene_firma_tecnico,
            tiene_firma_usuario=tiene_firma_usuario,
        )

        # 3. Fragmentos markdown → LaTeX
        escribir_fragmento_latex(datos["descripcionFallo"]    or "", src_dir / "fallo.tex")
        escribir_fragmento_latex(datos["diagnostico"]         or "", src_dir / "diagnostico.tex")
        escribir_fragmento_latex(datos["descripcionServicio"] or "", src_dir / "servicio.tex")
        escribir_fragmento_latex(datos["observaciones"]       or "", src_dir / "observaciones.tex")

        master_tex = path_trabajo / "main.tex"

        print(f"[LATEX] exists master: {master_tex.exists()}")
        print(f"[LATEX] exists src/preambulo: {(path_trabajo / 'src' / 'preambulo.tex').exists()}")
        print(f"[LATEX] exists src/variables: {(path_trabajo / 'src' / 'variables.tex').exists()}")
        print(f"[LATEX] exists src/fallo: {(path_trabajo / 'src' / 'fallo.tex').exists()}")

        # 4. Compilar dos pasadas
        ok, msg = await compile_latex_to_pdf(str(master_tex), str(path_trabajo))
        if not ok:
            raise HTTPException(
                status_code=500,
                detail=f"Error de compilación LaTeX: {msg}",
            )
        await compile_latex_to_pdf(str(master_tex), str(path_trabajo))

        pdf_temp = path_trabajo / "main.pdf"
        if not pdf_temp.exists():
            raise HTTPException(status_code=500, detail="El PDF no fue generado.")

        hash_pdf   = _sha256(pdf_temp)
        folio_safe = folio.replace("/", "-")
        ruta_final = ORDENES_OUT_DIR / f"{folio_safe}.pdf"
        shutil.move(str(pdf_temp), str(ruta_final))

        return ruta_final, hash_pdf

    finally:
        if path_trabajo.exists():
            shutil.rmtree(path_trabajo, ignore_errors=True)


def _escribir_variables(
    datos: dict,
    folio: str,
    now: datetime,
    path: Path,
    tiene_firma_tecnico: bool = False,
    tiene_firma_usuario: bool = False,
):
    """
    Solo escribe variables simples — nombres, fechas, folio, datos del equipo.
    Los campos markdown se escriben como archivos separados.
    """
    def fmt_fecha(dt) -> str:
        if dt is None:
            return "---"
        if hasattr(dt, "strftime"):
            return dt.strftime("%d/%m/%Y")
        return str(dt)

    cmd_firma_tec = (
        "\\includegraphics[height=1.4cm,keepaspectratio]{src/firma_tecnico.png}"
        if tiene_firma_tecnico
        else "\\rule{0pt}{1.4cm}"
    )
    cmd_firma_usr = (
        "\\includegraphics[height=1.4cm,keepaspectratio]{src/firma_usuario.png}"
        if tiene_firma_usuario
        else "\\rule{0pt}{1.4cm}"
    )

    lineas = [
        f"\\newcommand{{\\folio}}{{{sanitize_latex(folio)}}}",
        f"\\newcommand{{\\fechaInicio}}{{{fmt_fecha(datos['fechaInicio'])}}}",
        f"\\newcommand{{\\fechaCierre}}{{{fmt_fecha(now)}}}",
        f"\\newcommand{{\\tecnico}}{{{sanitize_latex(datos['tecnico_nombre'])}}}",
        f"\\newcommand{{\\usuario}}{{{sanitize_latex(datos['solicitante_nombre'] or '')}}}",
        f"\\newcommand{{\\solicitanteNombre}}{{{sanitize_latex(datos['solicitante_nombre'] or '')}}}",
        f"\\newcommand{{\\solicitanteArea}}{{{sanitize_latex(datos['solicitante_area'] or '')}}}",
        f"\\newcommand{{\\solicitanteContacto}}{{{sanitize_latex(datos['solicitante_contacto'] or '')}}}",
        f"\\newcommand{{\\equipoNombre}}{{{sanitize_latex(datos['equipo_nombre'] or '')}}}",
        f"\\newcommand{{\\equipoMarca}}{{{sanitize_latex(datos['equipo_marca'] or '')}}}",
        f"\\newcommand{{\\equipoModelo}}{{{sanitize_latex(datos['equipo_modelo'] or '')}}}",
        f"\\newcommand{{\\equipoSerie}}{{{sanitize_latex(datos['equipo_serie'] or '')}}}",
        f"\\newcommand{{\\equipoArea}}{{{sanitize_latex(datos['equipo_area'] or '')}}}",
        f"\\newcommand{{\\equipoGE}}{{{sanitize_latex(str(datos['equipo_ge'] or ''))}}}",
        f"\\newcommand{{\\equipoUUID}}{{{sanitize_latex(str(datos['equipo_uuid'] or ''))}}}",
        f"\\newcommand{{\\firmaTecnicoGrafica}}{{{cmd_firma_tec}}}",
        f"\\newcommand{{\\firmaUsuarioGrafica}}{{{cmd_firma_usr}}}",
    ]

    with open(path, "w", encoding="utf-8") as f:
        f.write("\n".join(lineas))


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(8192), b""):
            h.update(chunk)
    return h.hexdigest()


async def _notificar_admins_finalizada(pool, id_orden: int, folio: str):
    try:
        async with pool.acquire() as conn:
            admins = await conn.fetch(
                """
                SELECT "idUsuario" FROM public."Usuario"
                WHERE "idRol" = 1
                  AND "activo" = true
                  AND "isDeleted" = false
                """
            )
        for admin in admins:
            await crear_notificacion_y_notificar(
                pool=pool,
                user_id=admin["idUsuario"],
                mensaje=f"Orden {folio} finalizada y PDF generado.",
                tipo="orden_finalizada",
                data_incremental={
                    "evento":  "orden_finalizada",
                    "folio":   folio,
                    "idOrden": id_orden,
                },
            )
    except Exception as e:
        print(f"[WARN] Notificación fallida para orden finalizada {folio}: {e}")