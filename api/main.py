"""API REST de ContentFlow sobre Azure Cosmos DB (API para MongoDB).

Expone las colecciones de la plataforma para que otras aplicaciones (la app web,
un servicio de moderación o el propio flujo analítico) las lean y modifiquen sin
conocer la base de datos. Cubre las cuatro operaciones CRUD y entrega KPIs
calculados en la base con pipelines de agregación.

    uvicorn api.main:app --reload          # desde la raíz del proyecto
    http://127.0.0.1:8000/docs              # documentación interactiva (Swagger)

Los documentos creados por la API llevan origen = "api" para distinguirlos de los
datos originales del caso; DELETE /mantenimiento/datos-api los elimina todos.
"""
from __future__ import annotations

import os
import uuid
from contextlib import asynccontextmanager
from datetime import datetime
from pathlib import Path
from typing import Literal

from dotenv import load_dotenv
from fastapi import FastAPI, HTTPException, Query, Response
from pydantic import BaseModel, Field
from pymongo import MongoClient
from pymongo.database import Database

RAIZ = Path(__file__).resolve().parents[1]
load_dotenv(RAIZ / ".env")

CATEGORIAS = Literal["Tecnología", "Deportes", "Entretenimiento", "Educación", "Cultura"]
TIPOS_PUB = Literal["Texto", "Imagen", "Video"]
TIPOS_REACCION = Literal["Me gusta", "Me encanta", "Me entristece", "Me enoja"]

estado: dict[str, object] = {}


@asynccontextmanager
async def ciclo_vida(_app: FastAPI):
    cliente = MongoClient(os.environ["MONGO_URI"], serverSelectionTimeoutMS=20000)
    estado["cliente"] = cliente
    estado["db"] = cliente[os.environ.get("MONGO_DB", "contentflow")]
    yield
    cliente.close()


app = FastAPI(
    title="ContentFlow API",
    version="1.0.0",
    description="CRUD y KPIs de ContentFlow sobre Azure Cosmos DB (API MongoDB). "
    "Los registros creados aquí quedan marcados con origen='api'.",
    lifespan=ciclo_vida,
)


def db() -> Database:
    return estado["db"]  # type: ignore[return-value]


def ahora() -> str:
    # mismo formato que los datos originales (texto ISO sin zona horaria)
    return datetime.now().replace(microsecond=0).isoformat()


def nuevo_id(prefijo: str) -> str:
    return f"{prefijo}_api_{uuid.uuid4().hex[:8]}"


def existe(coleccion: str, _id: str) -> None:
    if db()[coleccion].count_documents({"_id": _id}, limit=1) == 0:
        raise HTTPException(404, f"No existe {_id} en {coleccion}")


# ---------------------------------------------------------------- modelos de entrada
class PublicacionNueva(BaseModel):
    usuario_id: str = Field(examples=["user_12"])
    contenido: str = Field(min_length=1, max_length=2000, examples=["Lanzamos la guía de IA para principiantes"])
    categoria: CATEGORIAS
    tipo: TIPOS_PUB
    hashtags: list[str] = Field(default_factory=list, examples=[["#ia", "#tecnologia"]])


class PublicacionCambios(BaseModel):
    contenido: str | None = Field(default=None, min_length=1, max_length=2000)
    categoria: CATEGORIAS | None = None
    tipo: TIPOS_PUB | None = None
    hashtags: list[str] | None = None


class ComentarioNuevo(BaseModel):
    usuario_id: str = Field(examples=["user_40"])
    publicacion_id: str = Field(examples=["pub_10"])
    comentario: str = Field(min_length=1, max_length=1000, examples=["Muy buen contenido"])


class ComentarioCambios(BaseModel):
    comentario: str | None = Field(default=None, min_length=1, max_length=1000)
    likes: int | None = Field(default=None, ge=0)


class ReaccionNueva(BaseModel):
    usuario_id: str = Field(examples=["user_40"])
    publicacion_id: str = Field(examples=["pub_10"])
    tipo_reaccion: TIPOS_REACCION


# ---------------------------------------------------------------- salud
@app.get("/salud", tags=["Estado"], summary="Verifica la conexión con Cosmos DB")
def salud() -> dict:
    db().command("ping")
    return {
        "estado": "ok",
        "base": db().name,
        "colecciones": {c: db()[c].estimated_document_count() for c in
                        ["usuarios", "publicaciones", "reacciones", "comentarios", "campanas"]},
    }


# ---------------------------------------------------------------- publicaciones (CRUD)
@app.post("/publicaciones", status_code=201, tags=["Publicaciones"], summary="Crear publicación (C)")
def crear_publicacion(p: PublicacionNueva) -> dict:
    existe("usuarios", p.usuario_id)
    doc = {"_id": nuevo_id("pub"), **p.model_dump(), "fecha_publicacion": ahora(), "origen": "api"}
    db().publicaciones.insert_one(doc)
    return doc


@app.get("/publicaciones", tags=["Publicaciones"], summary="Listar publicaciones con filtros (R)")
def listar_publicaciones(
    categoria: CATEGORIAS | None = None,
    tipo: TIPOS_PUB | None = None,
    hashtag: str | None = Query(default=None, examples=["#ia"]),
    usuario_id: str | None = None,
    desde: str | None = Query(default=None, description="Fecha ISO mínima, p. ej. 2025-03-01"),
    limite: int = Query(default=20, ge=1, le=200),
) -> list[dict]:
    filtro: dict = {}
    if categoria:
        filtro["categoria"] = categoria
    if tipo:
        filtro["tipo"] = tipo
    if hashtag:
        filtro["hashtags"] = hashtag  # coincide con un elemento del arreglo
    if usuario_id:
        filtro["usuario_id"] = usuario_id
    if desde:
        filtro["fecha_publicacion"] = {"$gte": desde}
    return list(db().publicaciones.find(filtro).sort("fecha_publicacion", -1).limit(limite))


@app.get("/publicaciones/{pub_id}", tags=["Publicaciones"], summary="Detalle con autor e interacciones (R)")
def detalle_publicacion(pub_id: str) -> dict:
    pipeline = [
        {"$match": {"_id": pub_id}},
        {"$lookup": {"from": "usuarios", "localField": "usuario_id", "foreignField": "_id", "as": "autor"}},
        {"$lookup": {"from": "reacciones", "localField": "_id", "foreignField": "publicacion_id", "as": "reacciones"}},
        {"$lookup": {"from": "comentarios", "localField": "_id", "foreignField": "publicacion_id", "as": "comentarios"}},
        {"$project": {
            "contenido": 1, "categoria": 1, "tipo": 1, "hashtags": 1, "fecha_publicacion": 1,
            "autor": {"$arrayElemAt": [{"$map": {"input": "$autor", "as": "a",
                                                 "in": {"_id": "$$a._id", "pais": "$$a.pais"}}}, 0]},
            "total_reacciones": {"$size": "$reacciones"},
            "total_comentarios": {"$size": "$comentarios"},
            "likes_comentarios": {"$sum": "$comentarios.likes"},
        }},
    ]
    res = list(db().publicaciones.aggregate(pipeline))
    if not res:
        raise HTTPException(404, f"No existe {pub_id} en publicaciones")
    return res[0]


@app.patch("/publicaciones/{pub_id}", tags=["Publicaciones"], summary="Actualizar publicación (U)")
def actualizar_publicacion(pub_id: str, cambios: PublicacionCambios) -> dict:
    datos = cambios.model_dump(exclude_none=True)
    if not datos:
        raise HTTPException(422, "No se envió ningún campo para actualizar")
    datos["fecha_modificacion"] = ahora()
    r = db().publicaciones.update_one({"_id": pub_id}, {"$set": datos})
    if r.matched_count == 0:
        raise HTTPException(404, f"No existe {pub_id} en publicaciones")
    return db().publicaciones.find_one({"_id": pub_id})


@app.delete("/publicaciones/{pub_id}", tags=["Publicaciones"], summary="Eliminar publicación y sus interacciones (D)")
def eliminar_publicacion(pub_id: str) -> dict:
    existe("publicaciones", pub_id)
    # sin claves foráneas en NoSQL: la integridad la mantiene la aplicación
    reac = db().reacciones.delete_many({"publicacion_id": pub_id}).deleted_count
    com = db().comentarios.delete_many({"publicacion_id": pub_id}).deleted_count
    camp = db().campanas.update_many({"publicaciones_asociadas": pub_id},
                                     {"$pull": {"publicaciones_asociadas": pub_id}}).modified_count
    db().publicaciones.delete_one({"_id": pub_id})
    return {"eliminada": pub_id, "reacciones_eliminadas": reac, "comentarios_eliminados": com,
            "campanas_actualizadas": camp}


# ---------------------------------------------------------------- comentarios y reacciones
@app.post("/comentarios", status_code=201, tags=["Interacciones"], summary="Crear comentario (C)")
def crear_comentario(c: ComentarioNuevo) -> dict:
    existe("usuarios", c.usuario_id)
    existe("publicaciones", c.publicacion_id)
    doc = {"_id": nuevo_id("comm"), **c.model_dump(), "fecha": ahora(), "likes": 0, "origen": "api"}
    db().comentarios.insert_one(doc)
    return doc


@app.get("/publicaciones/{pub_id}/comentarios", tags=["Interacciones"], summary="Comentarios de una publicación (R)")
def comentarios_de(pub_id: str, orden: Literal["recientes", "likes"] = "recientes") -> list[dict]:
    campo = "fecha" if orden == "recientes" else "likes"
    return list(db().comentarios.find({"publicacion_id": pub_id}).sort(campo, -1))


@app.patch("/comentarios/{com_id}", tags=["Interacciones"], summary="Editar comentario o sus likes (U)")
def actualizar_comentario(com_id: str, cambios: ComentarioCambios) -> dict:
    datos = cambios.model_dump(exclude_none=True)
    if not datos:
        raise HTTPException(422, "No se envió ningún campo para actualizar")
    r = db().comentarios.update_one({"_id": com_id}, {"$set": datos})
    if r.matched_count == 0:
        raise HTTPException(404, f"No existe {com_id} en comentarios")
    return db().comentarios.find_one({"_id": com_id})


@app.post("/comentarios/{com_id}/like", tags=["Interacciones"], summary="Sumar un like (U atómico con $inc)")
def like_comentario(com_id: str) -> dict:
    r = db().comentarios.update_one({"_id": com_id}, {"$inc": {"likes": 1}})
    if r.matched_count == 0:
        raise HTTPException(404, f"No existe {com_id} en comentarios")
    return db().comentarios.find_one({"_id": com_id}, {"likes": 1})


@app.delete("/comentarios/{com_id}", status_code=204, tags=["Interacciones"], summary="Eliminar comentario (D)")
def eliminar_comentario(com_id: str) -> Response:
    if db().comentarios.delete_one({"_id": com_id}).deleted_count == 0:
        raise HTTPException(404, f"No existe {com_id} en comentarios")
    return Response(status_code=204)


@app.post("/reacciones", status_code=201, tags=["Interacciones"], summary="Registrar reacción (C)")
def crear_reaccion(r: ReaccionNueva) -> dict:
    existe("usuarios", r.usuario_id)
    existe("publicaciones", r.publicacion_id)
    doc = {"_id": nuevo_id("react"), **r.model_dump(), "fecha": ahora(), "origen": "api"}
    db().reacciones.insert_one(doc)
    return doc


@app.delete("/reacciones/{react_id}", status_code=204, tags=["Interacciones"], summary="Eliminar reacción (D)")
def eliminar_reaccion(react_id: str) -> Response:
    if db().reacciones.delete_one({"_id": react_id}).deleted_count == 0:
        raise HTTPException(404, f"No existe {react_id} en reacciones")
    return Response(status_code=204)


# ---------------------------------------------------------------- usuarios y campañas (lectura)
def usuario_publico(u: dict) -> dict:
    """Privacidad: del correo solo se expone el dominio, igual que en el ETL."""
    u = dict(u)
    correo = u.pop("correo", None)
    u["dominio_correo"] = correo.split("@", 1)[1] if correo and "@" in correo else None
    return u


@app.get("/usuarios", tags=["Usuarios"], summary="Listar usuarios con filtros (R)")
def listar_usuarios(
    pais: str | None = None,
    dispositivo: str | None = Query(default=None, examples=["Móvil"]),
    registrado_desde: str | None = Query(default=None, description="Fecha ISO, ej. 2025-01-01"),
    limite: int = Query(default=20, ge=1, le=500),
) -> list[dict]:
    filtro: dict = {}
    if pais:
        filtro["pais"] = pais
    if dispositivo:
        filtro["dispositivo"] = dispositivo
    if registrado_desde:
        filtro["fecha_registro"] = {"$gte": registrado_desde}
    return [usuario_publico(u) for u in db().usuarios.find(filtro).limit(limite)]


@app.get("/usuarios/{usuario_id}", tags=["Usuarios"], summary="Perfil con su actividad (R)")
def obtener_usuario(usuario_id: str) -> dict:
    u = db().usuarios.find_one({"_id": usuario_id})
    if not u:
        raise HTTPException(404, f"No existe {usuario_id} en usuarios")
    filtro = {"usuario_id": usuario_id}
    perfil = usuario_publico(u)
    perfil["actividad"] = {
        "publicaciones": db().publicaciones.count_documents(filtro),
        "reacciones": db().reacciones.count_documents(filtro),
        "comentarios": db().comentarios.count_documents(filtro),
    }
    perfil["activo"] = (perfil["actividad"]["reacciones"] + perfil["actividad"]["comentarios"]) > 0
    return perfil


@app.get("/campanas", tags=["Campañas"], summary="Listar campañas con filtros (R)")
def listar_campanas(
    objetivo: Literal["Captar nuevos usuarios", "Aumentar engagement", "Promover contenido"] | None = None,
    vigente_en: str | None = Query(default=None, description="Campañas activas en esa fecha ISO"),
    publicacion_id: str | None = Query(default=None, description="Campañas que incluyen esa publicación"),
    limite: int = Query(default=20, ge=1, le=500),
) -> list[dict]:
    filtro: dict = {}
    if objetivo:
        filtro["objetivo"] = objetivo
    if vigente_en:
        filtro["fecha_inicio"] = {"$lte": vigente_en}
        filtro["fecha_fin"] = {"$gte": vigente_en}
    if publicacion_id:
        filtro["publicaciones_asociadas"] = publicacion_id  # busca dentro del arreglo
    return list(db().campanas.find(filtro).limit(limite))


@app.get("/campanas/{camp_id}", tags=["Campañas"], summary="Campaña con sus publicaciones (R)")
def obtener_campana(camp_id: str) -> dict:
    pipeline = [
        {"$match": {"_id": camp_id}},
        {"$lookup": {"from": "publicaciones", "localField": "publicaciones_asociadas",
                     "foreignField": "_id", "as": "publicaciones"}},
        {"$project": {"publicaciones.contenido": 0}},
    ]
    res = list(db().campanas.aggregate(pipeline))
    if not res:
        raise HTTPException(404, f"No existe {camp_id} en campanas")
    return res[0]


# ---------------------------------------------------------------- KPIs calculados en la base
@app.get("/kpis/resumen", tags=["KPIs"], summary="KPIs generales calculados en Cosmos DB")
def kpis_resumen() -> dict:
    reac = db().reacciones.count_documents({})
    com = db().comentarios.count_documents({})
    pubs = db().publicaciones.count_documents({})
    activos = db().reacciones.distinct("usuario_id")
    activos = set(activos) | set(db().comentarios.distinct("usuario_id"))
    usuarios = db().usuarios.count_documents({})
    return {
        "interacciones": reac + com,
        "reacciones": reac,
        "comentarios": com,
        "publicaciones": pubs,
        "engagement_por_publicacion": round((reac + com) / pubs, 2) if pubs else 0,
        "usuarios_activos": len(activos),
        "pct_usuarios_activos": round(100 * len(activos) / usuarios, 1) if usuarios else 0,
        "calculado": ahora(),
    }


@app.get("/kpis/categorias", tags=["KPIs"], summary="Interacciones por categoría")
def kpis_categorias() -> list[dict]:
    pipeline = [
        {"$lookup": {"from": "reacciones", "localField": "_id", "foreignField": "publicacion_id", "as": "r"}},
        {"$lookup": {"from": "comentarios", "localField": "_id", "foreignField": "publicacion_id", "as": "c"}},
        {"$group": {"_id": "$categoria", "publicaciones": {"$sum": 1},
                    "interacciones": {"$sum": {"$add": [{"$size": "$r"}, {"$size": "$c"}]}}}},
        {"$sort": {"interacciones": -1}},
    ]
    return [{"categoria": d["_id"], "publicaciones": d["publicaciones"], "interacciones": d["interacciones"],
             "promedio": round(d["interacciones"] / d["publicaciones"], 2)}
            for d in db().publicaciones.aggregate(pipeline)]


@app.get("/kpis/top-usuarios", tags=["KPIs"], summary="Usuarios más activos")
def kpis_top_usuarios(limite: int = Query(default=10, ge=1, le=50)) -> list[dict]:
    conteo: dict[str, int] = {}
    for col in ("reacciones", "comentarios"):
        for d in db()[col].aggregate([{"$group": {"_id": "$usuario_id", "n": {"$sum": 1}}}]):
            conteo[d["_id"]] = conteo.get(d["_id"], 0) + d["n"]
    top = sorted(conteo.items(), key=lambda kv: (-kv[1], kv[0]))[:limite]
    paises = {u["_id"]: u.get("pais") for u in db().usuarios.find({"_id": {"$in": [k for k, _ in top]}}, {"pais": 1})}
    return [{"usuario_id": k, "pais": paises.get(k), "interacciones": n} for k, n in top]


@app.get("/kpis/campanas/{camp_id}", tags=["KPIs"], summary="Avance de una campaña contra su meta")
def kpi_campana(camp_id: str) -> dict:
    c = db().campanas.find_one({"_id": camp_id})
    if not c:
        raise HTTPException(404, f"No existe {camp_id} en campanas")
    pubs = c.get("publicaciones_asociadas", [])
    ventana = {"$gte": c["fecha_inicio"], "$lte": c["fecha_fin"]}
    reac = db().reacciones.count_documents({"publicacion_id": {"$in": pubs}, "fecha": ventana})
    com = db().comentarios.count_documents({"publicacion_id": {"$in": pubs}, "fecha": ventana})
    meta = c.get("metricas_objetivo", {})
    meta_total = int(meta.get("likes", 0)) + int(meta.get("comentarios", 0))
    return {
        "campana": c["_id"], "nombre": c["nombre"], "objetivo": c["objetivo"],
        "ventana": [c["fecha_inicio"], c["fecha_fin"]], "publicaciones": len(pubs),
        "reacciones": reac, "comentarios": com, "meta_reacciones_y_comentarios": meta_total,
        "pct_logro": round(100 * (reac + com) / meta_total, 2) if meta_total else None,
    }


# ---------------------------------------------------------------- mantenimiento
@app.delete("/mantenimiento/datos-api", tags=["Mantenimiento"], summary="Borra todo lo creado por la API")
def limpiar_datos_api() -> dict:
    return {c: db()[c].delete_many({"origen": "api"}).deleted_count
            for c in ("publicaciones", "comentarios", "reacciones")}
