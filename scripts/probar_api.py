"""Recorre el ciclo CRUD completo contra la API en ejecución y guarda la evidencia.

    uvicorn api.main:app                     # en otra terminal
    python scripts/probar_api.py [URL_BASE]  # por defecto http://127.0.0.1:8000

Crea una publicación, la lee, la modifica, le agrega una reacción y un comentario,
suma un like, consulta KPIs y al final elimina todo lo creado. La base queda igual
que al empezar. El registro queda en docs/evidencias/prueba_api.txt.
"""
from __future__ import annotations

import json
import sys
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[1]
BASE = sys.argv[1].rstrip("/") if len(sys.argv) > 1 else "http://127.0.0.1:8000"
SALIDA = RAIZ / "docs" / "evidencias" / "prueba_api.txt"
lineas: list[str] = []


def llamar(metodo: str, ruta: str, cuerpo: dict | None = None, esperado: int = 200):
    datos = json.dumps(cuerpo).encode() if cuerpo is not None else None
    req = urllib.request.Request(BASE + urllib.parse.quote(ruta, safe="/?=&%"), data=datos, method=metodo,
                                 headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            codigo, texto = r.status, r.read().decode()
    except urllib.error.HTTPError as e:
        codigo, texto = e.code, e.read().decode()
    resp = json.loads(texto) if texto else None
    lineas.append(f"\n{metodo} {ruta}  ->  HTTP {codigo}")
    if cuerpo is not None:
        lineas.append("  cuerpo: " + json.dumps(cuerpo, ensure_ascii=False))
    if resp is not None:
        lineas.append("  respuesta: " + json.dumps(resp, ensure_ascii=False, indent=2).replace("\n", "\n  "))
    print(f"{metodo:6} {ruta:45} HTTP {codigo}")
    if codigo != esperado:
        raise SystemExit(f"Se esperaba HTTP {esperado} y llegó {codigo}: {texto}")
    return resp


def main() -> None:
    lineas.append(f"Prueba CRUD de la API ContentFlow — {datetime.now():%Y-%m-%d %H:%M:%S} — {BASE}")
    antes = llamar("GET", "/salud")["colecciones"]

    pub = llamar("POST", "/publicaciones", {
        "usuario_id": "user_12", "contenido": "Guía rápida: 5 herramientas de IA para estudiar",
        "categoria": "Tecnología", "tipo": "Texto", "hashtags": ["#ia", "#tecnologia"]}, 201)
    pid = pub["_id"]
    llamar("GET", "/publicaciones?categoria=Tecnología&hashtag=%23ia&limite=3")
    llamar("PATCH", f"/publicaciones/{pid}", {"tipo": "Video", "hashtags": ["#ia", "#tecnologia", "#tutorial"]})
    reac = llamar("POST", "/reacciones", {"usuario_id": "user_40", "publicacion_id": pid,
                                         "tipo_reaccion": "Me encanta"}, 201)
    com = llamar("POST", "/comentarios", {"usuario_id": "user_77", "publicacion_id": pid,
                                         "comentario": "¿Pueden subir la segunda parte?"}, 201)
    llamar("POST", f"/comentarios/{com['_id']}/like")
    llamar("PATCH", f"/comentarios/{com['_id']}", {"comentario": "¿Pueden subir la segunda parte? ¡Gracias!"})
    llamar("GET", f"/publicaciones/{pid}")
    llamar("GET", f"/publicaciones/{pid}/comentarios?orden=likes")
    llamar("GET", "/kpis/resumen")
    llamar("GET", "/kpis/categorias")
    llamar("GET", "/kpis/top-usuarios?limite=5")
    llamar("GET", "/kpis/campanas/camp_1")
    llamar("GET", "/usuarios?dispositivo=M%C3%B3vil&limite=3")
    llamar("GET", "/usuarios/user_12")
    llamar("GET", "/campanas?objetivo=Aumentar%20engagement&vigente_en=2025-06-01&limite=3")
    llamar("GET", "/campanas/camp_1")
    llamar("GET", "/usuarios/user_no_existe", esperado=404)
    llamar("PATCH", "/publicaciones/pub_no_existe", {"tipo": "Video"}, 404)
    llamar("POST", "/publicaciones", {"usuario_id": "user_12", "contenido": "x",
                                      "categoria": "Política", "tipo": "Texto"}, 422)

    llamar("DELETE", f"/reacciones/{reac['_id']}", esperado=204)
    llamar("DELETE", f"/comentarios/{com['_id']}", esperado=204)
    llamar("DELETE", f"/publicaciones/{pid}")
    llamar("GET", f"/publicaciones/{pid}", esperado=404)
    despues = llamar("GET", "/salud")["colecciones"]

    igual = antes == despues
    lineas.append(f"\nConteos antes:   {antes}\nConteos después: {despues}\n"
                  f"La base quedó igual que al inicio: {'sí' if igual else 'NO'}")
    SALIDA.parent.mkdir(parents=True, exist_ok=True)
    SALIDA.write_text("\n".join(lineas) + "\n", encoding="utf-8")
    print(f"\nBase intacta: {igual}. Evidencia: {SALIDA}")
    if not igual:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
