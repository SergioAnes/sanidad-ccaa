"""Vigilante de fuentes: comprueba si las fuentes oficiales han publicado datos más recientes que los de la web.

Uso:
    python scripts/vigilar_fuentes.py               # informe en pantalla (no toca nada)
    python scripts/vigilar_fuentes.py --issues      # además abre un issue en GitHub por cada novedad
    python scripts/vigilar_fuentes.py --simular-desfase   # prueba: finge que la web va un periodo por detrás

Lo ejecuta cada semana GitHub Actions (.github/workflows/vigilante.yml) con --issues. No cambia datos ni
publica nada: solo avisa. Usa solo la biblioteca estándar de Python.

Cómo compara: lo que «ya tiene la web» se lee de src/data (último corte, último año…), así que no hay un
estado aparte que mantener. Excepción: el Excel de la EGSP tiene siempre el mismo nombre; se vigila su fecha
en el servidor frente a FECHA_EGSP (actualizarla al cargar una edición nueva).

Fuentes que no se pueden vigilar de forma automática (exportaciones manuales de aplicaciones, boletines de
cada comunidad) van como recordatorio en enero y julio.
"""
from __future__ import annotations

import argparse
import datetime as dt
import email.utils
import json
import os
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

RAIZ = Path(__file__).resolve().parent.parent
DATOS = RAIZ / "src" / "data"
UA = {"User-Agent": "Mozilla/5.0 (compatible; vigilante-fuentes)"}
ETIQUETA = "vigilante"

# Fecha (en el servidor del Ministerio) del Excel de la EGSP que usa la web: edición con datos de 2002-2024.
FECHA_EGSP = dt.date(2026, 5, 5)


# --- Lo que ya tiene la web ---------------------------------------------------------------------------------

def leer(nombre: str) -> dict:
    return json.loads((DATOS / nombre).read_text(encoding="utf-8"))


def ficheros_sisle() -> set[str]:
    versiones = leer("listas-espera.json")["versiones"].values()
    return {v["fichero"] for v in versiones} | {v["nacional"] for v in versiones if v.get("nacional")}


def ultimo_corte_sisle() -> str:
    return leer("listas-espera.json")["cortes"][-1]


def ultimo_anio_egsp() -> int:
    return max(v["anio"] for v in leer("valores.json"))


def ultimo_anio_ppe() -> int:
    return max(v["anio"] for v in leer("poblacion-equivalente.json")["valores"])


def ultimo_anio_recursos(prefijo: str) -> int:
    return max(i["anios"][-1] for i in leer("recursos.json")["indicadores"] if i["id"].startswith(prefijo))


def ultimo_anio_barometro() -> int:
    return max(i["anios"][-1] for i in leer("barometro.json")["indicadores"])


def ultimo_anio_resultados() -> int:
    return min(i["anios"][-1] for i in leer("resultados.json")["indicadores"])


# --- Lectura de las fuentes ------------------------------------------------------------------------------------

def abrir(url: str, metodo: str = "GET", timeout: int = 120, intentos: int = 3):
    """Abre una dirección con reintentos: un fallo pasajero (servidor lento, corte) no debe dar la fuente por caída.
    Un error HTTP (404, 500…) no se reintenta: es una respuesta del servidor."""
    for n in range(1, intentos + 1):
        try:
            return urllib.request.urlopen(urllib.request.Request(url, headers=UA, method=metodo), timeout=timeout)
        except urllib.error.HTTPError:
            raise
        except (urllib.error.URLError, TimeoutError, ConnectionError):
            if n == intentos:
                raise
            time.sleep(30 * n)


def descargar(url: str, timeout: int = 120) -> bytes:
    with abrir(url, timeout=timeout) as r:
        return r.read()


def existe(url: str) -> bool:
    """True si el servidor entrega un fichero (no una página de error) en esa dirección."""
    try:
        with abrir(url, "HEAD") as r:
            return r.status == 200 and "text/html" not in r.headers.get("Content-Type", "")
    except urllib.error.HTTPError as e:
        if e.code == 404:
            return False
        raise


def fecha_servidor(url: str) -> dt.date:
    with abrir(url, "HEAD") as r:
        fecha = r.headers.get("Last-Modified")
    if not fecha:
        raise RuntimeError("el servidor no da la fecha del fichero")
    return email.utils.parsedate_to_datetime(fecha).date()


def enlaces(url: str) -> list[str]:
    """Nombres de fichero enlazados en una página (sin la ruta)."""
    html = descargar(url).decode("utf-8", "ignore")
    return [urllib.parse.unquote(h.split("/")[-1]) for h in re.findall(r'href="([^"#?]+)"', html, re.I)]


def ultimo_anio_ine(tabla: str) -> int:
    datos = json.loads(descargar(f"https://servicios.ine.es/wstempus/js/ES/DATOS_TABLA/{tabla}?nult=1", 300))
    anios = [d["Anyo"] for serie in datos for d in serie.get("Data", [])]
    if not anios:
        raise RuntimeError(f"la tabla {tabla} del INE no devuelve datos")
    return max(anios)


def ultimo_anio_ipc_completo() -> int:
    datos = json.loads(descargar("https://servicios.ine.es/wstempus/js/ES/DATOS_SERIE/IPC290751?nult=24"))
    por_anio: dict[int, int] = {}
    for d in datos["Data"]:
        por_anio[d["Anyo"]] = por_anio.get(d["Anyo"], 0) + 1
    return max(a for a, n in por_anio.items() if n == 12)


def ultimo_anio_inclasns(indicador: int) -> int:
    # Sin filtro de año, la exportación devuelve la serie completa del territorio (aquí, Andalucía).
    url = (f"https://inclasns.sanidad.gob.es/export/data?indicators={indicador}&sex=51&nse=71&nsc=79&nsi=84"
           f"&areaCode=30")
    [informe] = json.loads(descargar(url).decode("utf-8-sig"))
    if informe["indicator"]["id"] != indicador:
        raise RuntimeError(f"INCLASNS devuelve otro indicador ({informe['indicator']['id']})")
    return max(int(f["year"]["name"].removeprefix("year")) for f in informe["data"])


def anios_en_enlaces(url: str, patron: str) -> list[int]:
    return sorted({int(m.group(1)) for n in enlaces(url) if (m := re.fullmatch(patron, n, re.I))})


# --- Las fuentes -----------------------------------------------------------------------------------------------

@dataclass
class Fuente:
    nombre: str
    dato: str  # qué dato de la web depende de ella
    comprobar: Callable[[int], tuple[str, str] | None]
    """Recibe el desfase de simulación (0 normalmente) y devuelve (título corto, detalle) si hay novedad."""


SANIDAD = "https://www.sanidad.gob.es"


def nuevo_por_anio(fuente: str, publicado: int, web: int, donde: str, que_hacer: str) -> tuple[str, str] | None:
    if publicado <= web:
        return None
    return (f"{fuente}: datos de {publicado}",
            f"La fuente publica datos de **{publicado}**; la web llega a **{web}**.\n\nDónde: {donde}\n\n{que_hacer}")


def sisle(desfase: int) -> tuple[str, str] | None:
    pagina = f"{SANIDAD}/estadEstudios/estadisticas/inforRecopilaciones/listaEspera.htm"
    conocidos = ficheros_sisle()
    if desfase:
        conocidos -= {f for f in conocidos if ultimo_corte_sisle()[:4] in f}
    nuevos = sorted({n for n in enlaces(pagina) if re.fullmatch(r"(Datos_ccaa|LISTAS_PUBLICACION)_.+\.pdf", n, re.I)} - conocidos)
    if not nuevos:
        return None
    return ("Listas de espera (SISLE): informe nuevo o rectificado",
            f"En la página del SISLE hay ficheros que la web no usa: {', '.join(f'`{n}`' for n in nuevos)}.\n\n"
            f"Último corte de la web: **{ultimo_corte_sisle()}**. Puede ser un corte nuevo o una versión rectificada.\n\n"
            f"Dónde: {pagina}\n\nQué hacer: descargar los PDF a `datos-originales/` y ejecutar `python scripts/extraer_sisle.py`; "
            "revisar el PDF (formato, erratas, notas) antes de publicar.")


def egsp(desfase: int) -> tuple[str, str] | None:
    url = f"{SANIDAD}/estadEstudios/estadisticas/inforRecopilaciones/gastoSanitario2005/tablasEstEGSP/egspGastoReal..xls"
    fecha = fecha_servidor(url)
    conocida = FECHA_EGSP - dt.timedelta(days=1) if desfase else FECHA_EGSP
    if fecha <= conocida:
        return None
    return ("Gasto (EGSP): el Excel ha cambiado",
            f"El Excel de la EGSP tiene fecha **{fecha:%d/%m/%Y}** en el servidor; la web usa el de **{FECHA_EGSP:%d/%m/%Y}** "
            f"(datos hasta {ultimo_anio_egsp()}). Puede ser una edición nueva o una corrección: hay que comparar el contenido.\n\n"
            f"Dónde: {url}\n\nQué hacer: descargarlo a `datos-originales/`, comprobar si cambia algo y, si hay edición nueva, "
            "actualizar a la vez la población protegida (`extraer_ppe.py`), el bloque «Contexto» de la ficha (población del INE "
            "del mismo año) y `FECHA_EGSP` en `scripts/vigilar_fuentes.py`.")


def liquidaciones(desfase: int) -> tuple[str, str] | None:
    pagina = ("https://www.hacienda.gob.es/es-ES/CDI/Paginas/SistemasFinanciacionDeuda/InformacionCCAAs/"
              "Informes%20financiacion%20comunidades%20autonomas2.aspx")
    anios = anios_en_enlaces(pagina, r"anexos[-_]liquidaci(?:o|ó)n[-_](\d{4})\.pdf")
    if not anios:
        raise RuntimeError("no se encuentran los anexos de la liquidación en la página de Hacienda")
    return nuevo_por_anio("Población protegida (liquidación de Hacienda)", anios[-1], ultimo_anio_ppe() - desfase, pagina,
                          "Qué hacer: descargar el PDF de anexos a `datos-originales/liquidacion-sfa-anexos-AAAA.pdf` y "
                          "ejecutar `python scripts/extraer_ppe.py` antes que `extraer_egsp.py`.")


def siae(desfase: int) -> tuple[str, str] | None:
    pagina = f"{SANIDAD}/estadEstudios/estadisticas/estHospiInternado/inforAnual/homeESCRI.htm"
    anios = anios_en_enlaces(pagina, r"Tablas_CCAA_(\d{4})\.xlsx?")
    if not anios:
        raise RuntimeError("no se encuentran las tablas por comunidad en la página del SIAE")
    return nuevo_por_anio("Hospitales (SIAE)", anios[-1], ultimo_anio_recursos("hosp_") - desfase, pagina,
                          "Qué hacer: descargar las tablas a `datos-originales/siae/` y ejecutar "
                          "`python scripts/extraer_recursos.py`; revisar el formato (cambia a menudo entre años).")


def siap(desfase: int) -> tuple[str, str] | None:
    web = ultimo_anio_recursos("ap_") - desfase
    url = f"{SANIDAD}/estadEstudios/estadisticas/docs/siap/RGraficoSIAP_SNS_{web + 1}.pdf"
    if not existe(url):
        return None
    return nuevo_por_anio("Atención primaria (SIAP)", web + 1, web, url,
                          "Qué hacer: exportar de nuevo los cubos del Portal Estadístico a `datos-originales/siap/` "
                          "(ver CLAUDE.md) y ejecutar `python scripts/extraer_recursos.py`.")


def barometro(desfase: int) -> tuple[str, str] | None:
    pagina = f"{SANIDAD}/estadEstudios/estadisticas/inforRecopilaciones/barometro/home.htm"
    html = descargar(pagina).decode("utf-8", "ignore")
    anios = sorted({int(a) for a in re.findall(r"Barom_Sanit_(\d{4})/", html)})
    if not anios:
        raise RuntimeError("no se encuentran las carpetas anuales en la página del Barómetro")
    return nuevo_por_anio("Barómetro Sanitario", anios[-1], ultimo_anio_barometro() - desfase, pagina,
                          "Qué hacer: descargar el Excel de la serie y el informe, y los microdatos del CIS, y ejecutar "
                          "`python scripts/extraer_barometro.py`.")


def vida_saludable(desfase: int) -> tuple[str, str] | None:
    web = leer("vida-saludable.json")["anios"][-1] - desfase
    url = f"{SANIDAD}/estadEstudios/sistInfSanit/estSalud/Mortalidad_EdV/Esperanzas_vida/docs/Esperanza_vida_{web + 1}.pdf"
    if not existe(url):
        return None
    return nuevo_por_anio("Años de vida saludable", web + 1, web, url,
                          "Qué hacer: revisar el informe y ejecutar `python scripts/extraer_vida_saludable.py`.")


def ine_resultados(desfase: int) -> tuple[str, str] | None:
    publicado = min(ultimo_anio_ine(t) for t in ("1448", "1414", "1449", "1415", "1447"))
    return nuevo_por_anio("Resultados en salud (INE)", publicado, ultimo_anio_resultados() - desfase,
                          "https://www.ine.es/jaxiT3/Tabla.htm?t=1448",
                          "Qué hacer: ejecutar `python scripts/extraer_resultados.py` (descarga del INE); comprobar con "
                          "la nota de prensa del INE.")


def ine_acceso(desfase: int) -> tuple[str, str] | None:
    return nuevo_por_anio("Acceso a la atención (INE, Encuesta de Condiciones de Vida)", ultimo_anio_ine("79194"),
                          leer("acceso-reingresos.json")["acceso"]["anios"][-1] - desfase,
                          "https://www.ine.es/jaxiT3/Tabla.htm?t=79194",
                          "Qué hacer: ejecutar `python scripts/extraer_acceso_reingresos.py`.")


def ipc(desfase: int) -> tuple[str, str] | None:
    web = max(int(a) for a in leer("ipc.json")["medias"]) - desfase
    return nuevo_por_anio("IPC (INE): año completo nuevo", ultimo_anio_ipc_completo(), web,
                          "https://www.ine.es/jaxiT3/Tabla.htm?t=24077",
                          "Qué hacer: ejecutar `python scripts/extraer_ipc.py`. Solo cambia la web cuando haya gasto de "
                          "ese año, pero conviene tenerlo.")


def inclasns_vacunacion(desfase: int) -> tuple[str, str] | None:
    return nuevo_por_anio("Vacunación (INCLASNS)", ultimo_anio_inclasns(60),
                          leer("prevencion.json")["vacunacion"]["anios"][-1] - desfase,
                          "https://inclasns.sanidad.gob.es/report/indicator/?indicators=60",
                          "Qué hacer: añadir el código del año a `ANIOS_INCLASNS` en `scripts/extraer_prevencion.py`, "
                          "borrar `datos-originales/sanidad/inclasns-datos-60.json` y ejecutar el script.")


def inclasns_reingresos(desfase: int) -> tuple[str, str] | None:
    return nuevo_por_anio("Reingresos (INCLASNS)", ultimo_anio_inclasns(225),
                          leer("acceso-reingresos.json")["reingresos"]["anios"][-1] - desfase,
                          "https://inclasns.sanidad.gob.es/report/indicator/?indicators=225",
                          "Qué hacer: actualizar la exportación de INCLASNS y ejecutar `python scripts/extraer_acceso_reingresos.py`.")


FUENTES = [
    Fuente("Listas de espera (SISLE)", "listas-espera.json", sisle),
    Fuente("Gasto (EGSP)", "valores.json", egsp),
    Fuente("Hospitales (SIAE)", "recursos.json", siae),
    Fuente("Atención primaria (SIAP)", "recursos.json", siap),
    Fuente("Barómetro Sanitario", "barometro.json", barometro),
    Fuente("Años de vida saludable", "vida-saludable.json", vida_saludable),
    Fuente("Resultados en salud (INE)", "resultados.json", ine_resultados),
    Fuente("Acceso a la atención (INE)", "acceso-reingresos.json", ine_acceso),
    Fuente("IPC (INE)", "ipc.json", ipc),
    Fuente("Vacunación (INCLASNS)", "prevencion.json", inclasns_vacunacion),
    Fuente("Reingresos (INCLASNS)", "acceso-reingresos.json", inclasns_reingresos),
]

# Fuentes sin forma fiable de detectar novedades: se recuerdan en enero y julio.
RECORDATORIOS = [
    # La web de Hacienda no responde desde los servidores de GitHub (tiempo agotado en dos ejecuciones, con 3 intentos);
    # en local sí. La función liquidaciones() se conserva para comprobarlo a mano: python scripts/vigilar_fuentes.py --hacienda
    ("Población protegida (liquidaciones de Hacienda)", "anexos de la liquidación del sistema de financiación "
     "(`anexos-liquidacion-AAAA.pdf`); la web llega a {ppe}. En local: `python scripts/vigilar_fuentes.py --hacienda`."),
    ("Hospitalizaciones evitables (ICMBD)", "exportación manual desde https://icmbd.sanidad.gob.es (PQI 92 por comunidad); "
     "la web llega a {pqi}."),
    ("Atención primaria (SIAP)", "los cubos del Portal Estadístico pueden traer un año nuevo antes que el resumen en PDF; "
     "la web llega a {siap}."),
    ("Sueldos y guardias", "tablas retributivas de cada comunidad (boletines oficiales, acuerdos); datos de la web a {retrib}."),
    ("INGESA (Ceuta y Melilla)", "memoria anual del INGESA; la web usa la de {ingesa}."),
    ("Cribado (INE, Encuesta Europea de Salud / ESdE)", "encuesta cada pocos años; la web llega a {cribado}."),
]


def texto_recordatorio() -> str:
    valores = {
        "pqi": leer("hospitalizaciones-evitables.json")["anios"][-1],
        "ppe": ultimo_anio_ppe(),
        "siap": ultimo_anio_recursos("ap_"),
        "retrib": leer("retribuciones.json")["fecha"],
        "ingesa": leer("ingesa.json")["anio"],
        "cribado": leer("prevencion.json")["cribado"]["anios"][-1],
    }
    return "Fuentes que el vigilante no puede comprobar solo. Revisar si hay datos nuevos:\n\n" + "\n".join(
        f"- **{n}**: {t.format(**valores)}" for n, t in RECORDATORIOS)


# --- GitHub ------------------------------------------------------------------------------------------------------

def github(metodo: str, ruta: str, cuerpo: dict | None = None) -> object:
    repo, token = os.environ["GITHUB_REPOSITORY"], os.environ["GITHUB_TOKEN"]
    api = os.environ.get("GITHUB_API_URL", "https://api.github.com")  # GitHub Actions la define; en pruebas, un servidor local
    req = urllib.request.Request(f"{api}/repos/{repo}{ruta}", method=metodo,
                                 data=json.dumps(cuerpo).encode() if cuerpo else None,
                                 headers={"Authorization": f"Bearer {token}", "Accept": "application/vnd.github+json",
                                          "User-Agent": "vigilante-fuentes"})
    with urllib.request.urlopen(req, timeout=60) as r:
        return json.loads(r.read() or b"null")


def asegurar_etiqueta() -> None:
    try:
        github("POST", "/labels", {"name": ETIQUETA, "color": "1d76db", "description": "Avisos del vigilante de fuentes"})
    except urllib.error.HTTPError as e:
        if e.code != 422:  # 422 = ya existe
            raise


def titulos_abiertos() -> set[str]:
    """Títulos de todos los issues abiertos (con o sin etiqueta), para no repetir avisos."""
    titulos, pagina = set(), 1
    while True:
        lote = github("GET", f"/issues?state=open&per_page=100&page={pagina}")
        titulos |= {i["title"] for i in lote}
        if len(lote) < 100:
            return titulos
        pagina += 1


def abrir_issue(titulo: str, cuerpo: str, abiertos: set[str]) -> None:
    if titulo in abiertos:
        print(f"  (ya hay un issue abierto: «{titulo}»)")
        return
    pie = ("\n\n---\nAviso automático del vigilante de fuentes (`scripts/vigilar_fuentes.py`). No cambia la web: "
           "la actualización se hace en una rama y se publica solo tras revisarla. Ciérralo cuando esté resuelto.")
    github("POST", "/issues", {"title": titulo, "body": cuerpo + pie, "labels": [ETIQUETA]})
    abiertos.add(titulo)
    print(f"  issue abierto: «{titulo}»")


# --- Principal ---------------------------------------------------------------------------------------------------

def main() -> int:
    sys.stdout.reconfigure(encoding="utf-8")  # acentos bien en Windows y en GitHub
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("--issues", action="store_true", help="abrir issues en GitHub (necesita GITHUB_TOKEN y GITHUB_REPOSITORY)")
    p.add_argument("--simular-desfase", action="store_true", help="prueba: fingir que la web va un periodo por detrás")
    p.add_argument("--hoy", help="fecha AAAA-MM-DD (para probar los recordatorios)")
    p.add_argument("--hacienda", action="store_true", help="comprobar también Hacienda (no responde desde GitHub)")
    a = p.parse_args()
    desfase = 1 if a.simular_desfase else 0
    if a.issues and desfase:
        p.error("--simular-desfase es solo para probar en local: no se combina con --issues")
    hoy = dt.date.fromisoformat(a.hoy) if a.hoy else dt.date.today()

    novedades, fallos = [], []
    fuentes = FUENTES + ([Fuente("Liquidaciones de Hacienda", "poblacion-equivalente.json", liquidaciones)] if a.hacienda else [])
    for f in fuentes:
        try:
            r = f.comprobar(desfase)
        except Exception as e:  # una fuente caída no debe impedir comprobar las demás
            fallos.append((f.nombre, f"{type(e).__name__}: {e}"))
            print(f"[ERROR]    {f.nombre}: {e}")
            continue
        if r:
            novedades.append(r)
            print(f"[NOVEDAD]  {r[0]}")
        else:
            print(f"[al día]   {f.nombre}")

    recordatorio = None
    if hoy.month in (1, 7):
        mes = "enero" if hoy.month == 1 else "julio"
        recordatorio = (f"Recordatorio de {mes} de {hoy.year}: fuentes de revisión manual", texto_recordatorio())
        print(f"[RECORDAR] {recordatorio[0]}")

    if a.issues:
        asegurar_etiqueta()
        abiertos = titulos_abiertos()
        for titulo, cuerpo in novedades + ([recordatorio] if recordatorio else []):
            abrir_issue(titulo, cuerpo, abiertos)
        if fallos:
            abrir_issue("Vigilante: fuentes que no se pudieron comprobar",
                        "La última comprobación no pudo leer estas fuentes (puede ser un fallo pasajero de la web oficial o "
                        "un cambio de dirección o de formato):\n\n" + "\n".join(f"- **{n}**: {e}" for n, e in fallos), abiertos)

    print(f"\n{len(novedades)} novedades, {len(fallos)} fuentes sin comprobar, {len(fuentes) - len(novedades) - len(fallos)} al día.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
