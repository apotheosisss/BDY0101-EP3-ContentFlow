"""Construye el informe técnico final (EFT) en tamaño carta, con índice paginado.

    python scripts/construir_informe_final.py

Toma la plantilla docs/informe_final/plantilla_eft.html, inserta la bitácora del
ETL, las tablas, las medidas DAX y las evidencias (Azure CLI y prueba de la API),
y la imprime a PDF con Microsoft Edge. Se imprime dos veces: la primera para
saber en qué página cae cada sección y la segunda con esos números en el índice.
"""
from __future__ import annotations

import html
import re
import urllib.parse
import subprocess
import sys
import tempfile
import time
from datetime import date, datetime
from pathlib import Path

import pymupdf

RAIZ = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(RAIZ / "scripts"))
import construir_informe as base  # noqa: E402  (bitácora, tablas y medidas)

DIR = RAIZ / "docs" / "informe_final"
EVID = RAIZ / "docs" / "evidencias"
MESES = ["enero", "febrero", "marzo", "abril", "mayo", "junio", "julio", "agosto",
         "septiembre", "octubre", "noviembre", "diciembre"]


def fecha_larga(d: date) -> str:
    return f"{d.day} de {MESES[d.month - 1]} de {d.year}"


def prueba_api() -> tuple[str, str]:
    """Tabla con cada llamada de la prueba CRUD y su código HTTP."""
    texto = (EVID / "prueba_api.txt").read_text(encoding="utf-8")
    m = re.search(r"(\d{4}-\d{2}-\d{2}) (\d{2}:\d{2})", texto)
    cuando = fecha_larga(datetime.strptime(m.group(1), "%Y-%m-%d")) + f", {m.group(2)} h" if m else ""
    filas = []
    for i, (metodo, ruta, codigo) in enumerate(re.findall(r"^(GET|POST|PATCH|DELETE) (\S+)\s+->\s+HTTP (\d+)", texto, re.M), 1):
        esperado = ("error esperado: no existe" if "no_existe" in ruta else
                    "error esperado: categoría inválida" if codigo == "422" else
                    "confirma la eliminación" if codigo == "404" else "")
        filas.append(f"<tr><td>{i}</td><td><span class='verbo {metodo}'>{metodo}</span></td>"
                     f"<td><code>{html.escape(urllib.parse.unquote(ruta))}</code></td><td><span class='ok'>{codigo}</span>"
                     f"{' · ' + esperado if esperado else ''}</td></tr>")
    tabla = ("<table><tr><th style='width:5%'>#</th><th style='width:12%'>Método</th><th>Ruta</th>"
             "<th style='width:22%'>HTTP</th></tr>" + "".join(filas) + "</table>")
    return tabla, cuando


def indice(paginas: dict[str, int], plantilla: str) -> str:
    filas = []
    for nivel, ident, titulo in re.findall(r'<h([23]) id="([^"]+)"[^>]*>([^<]+)</h\1>', plantilla):
        n = paginas.get(ident, "")
        filas.append(f"<tr class='h{nivel}'><td>{html.escape(titulo)}</td><td class='n'>{n}</td></tr>")
    return "<table>" + "".join(filas) + "</table>"


def imprimir(html_path: Path, pdf: Path) -> None:
    edge = next((p for p in [r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
                             r"C:\Program Files\Microsoft\Edge\Application\msedge.exe"] if Path(p).exists()), None)
    if not edge:
        raise SystemExit("No se encontró Microsoft Edge")
    if pdf.exists():
        pdf.unlink()
    perfil = Path(tempfile.gettempdir()) / "contentflow_edge_pdf"
    perfil.mkdir(exist_ok=True)
    subprocess.run([edge, "--headless", "--disable-gpu", "--no-pdf-header-footer",
                    f"--user-data-dir={perfil}", f"--print-to-pdf={pdf}", html_path.as_uri()],
                   check=True, timeout=180, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    for _ in range(240):
        if pdf.exists() and pdf.stat().st_size > 0:
            time.sleep(1.5)
            return
        time.sleep(0.5)
    raise SystemExit("Edge no generó el PDF")


def paginas_de_secciones(pdf: Path, plantilla: str) -> dict[str, int]:
    """Busca el título de cada sección en el PDF (después del índice)."""
    doc = pymupdf.open(pdf)
    textos = [re.sub(r"\s+", " ", p.get_text()) for p in doc]
    res, desde = {}, 2  # páginas 1 y 2: portada e índice
    for _nivel, ident, titulo in re.findall(r'<h([23]) id="([^"]+)"[^>]*>([^<]+)</h\1>', plantilla):
        t = re.sub(r"\s+", " ", html.unescape(titulo)).strip()
        for k in range(desde, len(textos)):
            if t in textos[k]:
                res[ident] = k + 1
                desde = k
                break
    return res


def main() -> None:
    plantilla = (DIR / "plantilla_eft.html").read_text(encoding="utf-8")
    tabla_api, cuando = prueba_api()
    azure = (EVID / "azure_configuracion.txt").read_text(encoding="utf-8").strip()
    cuerpo = (
        plantilla.replace("{{BITACORA}}", base.tabla_bitacora())
        .replace("{{TABLAS}}", base.filas_tablas())
        .replace("{{MEDIDAS}}", base.medidas())
        .replace("{{FECHA}}", fecha_larga(date.today()))
        .replace("{{EVIDENCIA_AZURE}}", html.escape(azure))
        .replace("{{PRUEBA_API}}", tabla_api)
        .replace("{{FECHA_PRUEBA}}", cuando)
    )
    html_out = DIR / "Informe_Final_ContentFlow.html"
    pdf = DIR / "Informe_Final_ContentFlow.pdf"

    html_out.write_text(cuerpo.replace("{{INDICE}}", indice({}, plantilla)), encoding="utf-8")
    imprimir(html_out, pdf)
    paginas = paginas_de_secciones(pdf, plantilla)
    html_out.write_text(cuerpo.replace("{{INDICE}}", indice(paginas, plantilla)), encoding="utf-8")
    imprimir(html_out, pdf)

    n = len(pymupdf.open(pdf))
    faltan = [i for i in re.findall(r'<h[23] id="([^"]+)"', plantilla) if i not in paginas]
    print(f"PDF: {pdf} ({pdf.stat().st_size // 1024} KB, {n} páginas)")
    if faltan:
        print("Secciones sin página encontrada:", ", ".join(faltan))


if __name__ == "__main__":
    main()
