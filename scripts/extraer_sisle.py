"""Extrae las listas de espera por CCAA del informe SISLE-SNS en PDF.

Uso:
    python scripts/extraer_sisle.py [ruta_pdf ...]

Por defecto lee todos los datos-originales/Datos_ccaa_*.pdf y escribe
src/data/listas-espera.json. Requiere `pip install pdfplumber`.

Cada informe ("Datos por comunidad autónoma", situación a 30 de junio o 31 de
diciembre) trae 12 tablas:
  pág. 3-4  Lista de espera quirúrgica por especialidad
  pág. 5-6  Lista de espera quirúrgica de procesos seleccionados
  pág. 7-8  Lista de espera de consultas externas por especialidad
y, en cada bloque, 4 medidas: pacientes, tasa por 1.000 hab., tiempo medio (días)
y % de pacientes que superan 6 meses (quirúrgica) o 60 días (consultas).

Comprobaciones:
  - cada tabla tiene las 19 filas (17 CCAA + Ceuta + Melilla) en el orden esperado;
  - en las tablas de pacientes, la suma de especialidades = columna TOTAL;
  - la población implícita (pacientes / tasa) es coherente entre bloques;
  - el total quirúrgico = el del informe nacional del corte (LISTAS_PUBLICACION_*.pdf, se busca solo).

Erratas: si en una tabla los rótulos de unas filas son los de la fila anterior (junio de 2026, pág. 8),
las filas se asignan por posición SOLO si la tabla resumen por comunidad del informe nacional lo confirma;
si no, el script se detiene. Cada corrección queda en "avisos" (notas de la web, no del Ministerio), igual
que las diferencias entre el cambio de pacientes que publica el informe nacional y el que dan los datos
vigentes (p. ej., si el Ministerio compara con una cifra que después rectificó).
"""

from __future__ import annotations

import json
import re
import sys
import unicodedata
from pathlib import Path

import pdfplumber

RAIZ = Path(__file__).resolve().parent.parent
SALIDA = RAIZ / "src" / "data" / "listas-espera.json"

FILAS = [
    ("ANDALUCIA", "AN"), ("ARAGON", "AR"), ("PDO DE ASTURIAS", "AS"), ("BALEARES", "IB"),
    ("CANARIAS", "CN"), ("CANTABRIA", "CB"), ("CASTILLA Y LEON", "CL"), ("CASTILLA-LA MANCHA", "CM"),
    ("CATALUNA", "CT"), ("COMUNIDAD VALENCIANA", "VC"), ("EXTREMADURA", "EX"), ("GALICIA", "GA"),
    ("MADRID", "MD"), ("MURCIA", "MC"), ("C. FORAL DE NAVARRA", "NC"), ("PAIS VASCO", "PV"),
    ("RIOJA", "RI"), ("CEUTA", "CE"), ("MELILLA", "ML"),
]

QUIRURGICA = [
    ("cirugia_general", "Cirugía general y de digestivo"), ("ginecologia", "Ginecología"),
    ("oftalmologia", "Oftalmología"), ("orl", "Otorrinolaringología"), ("traumatologia", "Traumatología"),
    ("urologia", "Urología"), ("cirugia_cardiaca", "Cirugía cardiaca"),
    ("angiologia", "Angiología / cirugía vascular"), ("maxilofacial", "Cirugía maxilofacial"),
    ("cirugia_pediatrica", "Cirugía pediátrica"), ("cirugia_plastica", "Cirugía plástica"),
    ("cirugia_toracica", "Cirugía torácica"), ("neurocirugia", "Neurocirugía"),
    ("dermatologia", "Dermatología"),
]
PROCESOS = [
    ("catarata", "Cataratas"), ("hernia", "Hernia inguinal / crural"), ("protesis_cadera", "Prótesis de cadera"),
    ("artroscopia", "Artroscopia"), ("varices", "Varices en miembros inferiores"),
    ("colecistectomia", "Colecistectomía (vesícula)"), ("hallux_valgus", "Hallux valgus (juanete)"),
    ("adenoamigdalectomia", "Adenoamigdalectomía (vegetaciones y amígdalas)"),
    ("prostata", "Hipertrofia benigna de próstata"), ("quiste_pilonidal", "Quiste pilonidal"),
    ("tunel_carpiano", "Túnel carpiano"), ("total", "Total procesos seleccionados (RD 605/2003)"),
    ("protesis_rodilla", "Prótesis de rodilla"), ("cardiaca_valvular", "Cirugía cardiaca valvular"),
    ("bypass_coronario", "By-pass coronario"), ("histerectomia", "Histerectomía"),
]
CONSULTAS = [
    ("ginecologia", "Ginecología"), ("oftalmologia", "Oftalmología"), ("traumatologia", "Traumatología"),
    ("dermatologia", "Dermatología"), ("orl", "Otorrinolaringología"), ("neurologia", "Neurología"),
    ("cirugia_general", "Cirugía general y de digestivo"), ("urologia", "Urología"),
    ("digestivo", "Aparato digestivo"), ("cardiologia", "Cardiología"),
]

# (página 1-based, tipo, medidas de las dos tablas de la página, columnas, ¿columna TOTAL aparte?)
PAGINAS = [
    (3, "quirurgica", ["pacientes", "tasa"], QUIRURGICA, True),
    (4, "quirurgica", ["dias", "pct_largo"], QUIRURGICA, True),
    (5, "procesos", ["pacientes", "tasa"], PROCESOS, False),
    (6, "procesos", ["dias", "pct_largo"], PROCESOS, False),
    (7, "consultas", ["pacientes", "tasa"], CONSULTAS, True),
    (8, "consultas", ["dias", "pct_largo"], CONSULTAS, True),
]

TIPOS = [
    {"id": "quirurgica", "nombre": "Lista de espera quirúrgica por especialidad",
     "campos": [{"id": "total", "nombre": "Total"}] + [{"id": i, "nombre": n} for i, n in QUIRURGICA],
     "largo": "más de 6 meses"},
    {"id": "procesos", "nombre": "Lista de espera quirúrgica: procesos seleccionados",
     "campos": [{"id": i, "nombre": n} for i, n in PROCESOS], "largo": "más de 6 meses"},
    {"id": "consultas", "nombre": "Consultas externas con el especialista",
     "campos": [{"id": "total", "nombre": "Total"}] + [{"id": i, "nombre": n} for i, n in CONSULTAS],
     "largo": "más de 60 días"},
]

MEDIDAS = [
    {"id": "pacientes", "nombre": "Pacientes en espera", "unidad": "num"},
    {"id": "tasa", "nombre": "Pacientes por 1.000 habitantes", "unidad": "por_mil"},
    {"id": "dias", "nombre": "Tiempo medio de espera", "unidad": "dias"},
    {"id": "pct_largo", "nombre": "% de pacientes con espera larga", "unidad": "pct"},
]

MESES = {"junio": "06", "diciembre": "12"}


def norm(t: str) -> str:
    return unicodedata.normalize("NFKD", t).encode("ascii", "ignore").decode().upper().strip()


def valor(t: str) -> float | None:
    t = t.strip()
    if t in ("-", ""):
        return None  # en el informe "-" = sin dato
    return float(t.replace(".", "").replace(",", "."))


SALTO = "\n"  # pdfplumber separa con saltos de línea los valores de una columna

# Nombres con los que algunos informes rotulan una fila (junio de 2026, consultas: «LA RIOJA»).
OTROS_NOMBRES = {"LA RIOJA": "RIOJA"}


def filas_desplazadas(nombres: list[str]) -> list[int]:
    """Posiciones de las filas cuyo rótulo es el de la fila anterior (errata del PDF: los valores
    siguen en el orden habitual y solo se desplazan los nombres). Vacío si los rótulos no
    responden a ese patrón."""
    esperado = [n for n, _ in FILAS]
    malas = [k for k, (n, e) in enumerate(zip(nombres, esperado)) if n != e]
    if not malas or len(nombres) != len(esperado):
        return []
    if malas != list(range(malas[0], malas[-1] + 1)) or any(nombres[k] != esperado[k - 1] for k in malas):
        return []
    return malas


# Erratas de rótulos corregidas por posición: (corte, tipo, medida, ccaa). Se comprueban con el informe nacional.
ERRATAS: list[dict] = []


def tablas_pagina(pagina, corte: str = "", tipo: str = "", medidas: list[str] | None = None) -> list[list[list[str]]]:
    """Devuelve, por cada tabla de la página, sus columnas de valores (19 filas cada una) en orden."""
    out = []
    for n_tabla, t in enumerate(pagina.extract_tables()):
        i = next(k for k, r in enumerate(t) if r[0] and r[0].count(SALTO) == len(FILAS) - 1)
        fila = t[i]
        nombres = [OTROS_NOMBRES.get(norm(n), norm(n)) for n in fila[0].split(SALTO)]
        if nombres != [n for n, _ in FILAS]:
            malas = filas_desplazadas(nombres)
            if not malas or not medidas:
                raise SystemExit(f"Filas inesperadas en pág. {pagina.page_number}: {nombres}")
            ERRATAS.append({"corte": corte, "tipo": tipo, "medida": medidas[n_tabla], "pagina": pagina.page_number,
                            "ccaa": [FILAS[k][1] for k in malas]})
        cols = []
        for j, celda in enumerate(fila[1:], start=1):
            if not celda:
                continue
            if SALTO in celda:
                col = celda.split(SALTO)
            else:
                # Columna "partida" (los totales): primer valor aquí, el resto en las filas siguientes.
                col = [celda] + [r[j] for r in t[i + 1:] if r[j]]
            if len(col) != len(FILAS):
                raise SystemExit(f"Pág. {pagina.page_number}, columna {j}: {len(col)} valores")
            cols.append(col)
        out.append(cols)
    return out


def corte_de(pdf) -> str:
    texto = pdf.pages[0].extract_text() + "\n" + pdf.pages[2].extract_text()
    m = re.search(r"(\d{1,2}) (?:de )?(junio|diciembre) (?:de )?(\d{4})", texto, re.I)
    if not m:
        raise SystemExit("No se encuentra la fecha de corte")
    return f"{m.group(3)}-{MESES[m.group(2).lower()]}"


def tablas_historicas(pagina, ids: list[str]) -> list[list[list[str]]]:
    """Mantiene las celdas vacías en su fila usando las coordenadas de la cuadrícula."""
    bordes = next(
        [c[0] for c in fila.cells] + [fila.cells[-1][2]]
        for tabla in pagina.find_tables()
        for fila in tabla.rows
        if all(fila.cells) and len(fila.cells) == len(ids) + 1
        and norm(pagina.crop(fila.cells[0]).extract_text()).startswith("ANDALUCIA")
    )
    nombres = {n.replace(" ", ""): n for n, _ in FILAS}
    filas = []
    for linea in pagina.extract_text_lines():
        chars = linea["chars"]
        nombre = norm("".join(c["text"] for c in chars if c["x0"] < bordes[1])).replace(" ", "")
        if nombre not in nombres:
            continue
        columnas = ["".join(c["text"] for c in chars if izq <= (c["x0"] + c["x1"]) / 2 < der)
                    for izq, der in zip(bordes[1:], bordes[2:])]
        filas.append((nombres[nombre], columnas))
    if [n for n, _ in filas] != [n for n, _ in FILAS] * 2:
        raise SystemExit(f"Filas históricas inesperadas en pág. {pagina.page_number}")
    return [list(zip(*(c for _, c in filas[i:i + len(FILAS)]))) for i in (0, len(FILAS))]


RESUMENES = {
    "2021-12": "dic21", "2022-06": "jun2022", "2022-12": "dic_2022",
    "2023-06": "jun2023", "2023-12": "dic2023", "2024-06": "jun2024", "2024-12": "dic2024",
}

def fecha_pdf(pdf) -> str:
    fecha = (pdf.metadata or {}).get("ModDate") or (pdf.metadata or {}).get("CreationDate") or ""
    m = re.match(r"D:(\d{4})(\d{2})(\d{2})", fecha)
    return f"{m.group(1)}-{m.group(2)}-{m.group(3)}" if m else ""


def informes_nacionales(carpeta: Path) -> dict[str, Path]:
    """Informe resumen del SNS (LISTAS_PUBLICACION_*.pdf) de cada corte. Si hay varias versiones
    del mismo corte, la rectificada y, entre iguales, la de fecha más reciente."""
    elegidos: dict[str, tuple[tuple[bool, str], Path]] = {}
    for ruta in sorted(carpeta.glob("LISTAS_PUBLICACION_*.pdf")):
        with pdfplumber.open(ruta) as pdf:
            corte, prioridad = corte_de(pdf), ("rectific" in ruta.name.lower(), fecha_pdf(pdf))
        anterior = elegidos.get(corte)
        if anterior and anterior[0] == prioridad:
            raise SystemExit(f"No se puede determinar qué informe nacional de {corte} es el más reciente")
        if anterior is None or prioridad > anterior[0]:
            elegidos[corte] = (prioridad, ruta)
    return {corte: ruta for corte, (_, ruta) in elegidos.items()}


NOMBRES_NACIONAL = {
    "ANDALUCIA": "AN", "ARAGON": "AR", "PDO DE ASTURIAS": "AS", "ILLES BALEARES": "IB", "BALEARES": "IB",
    "CANARIAS": "CN", "CANTABRIA": "CB", "CASTILLA Y LEON": "CL", "CASTILLA-LA MANCHA": "CM", "CATALUNA": "CT",
    "COMUNITAT VALENCIANA": "VC", "COMUNIDAD VALENCIANA": "VC", "EXTREMADURA": "EX", "GALICIA": "GA",
    "COMUNIDAD DE MADRID": "MD", "MADRID": "MD", "REGION DE MURCIA": "MC", "MURCIA": "MC",
    "C. FORAL DE NAVARRA": "NC", "PAIS VASCO": "PV", "LA RIOJA": "RI", "RIOJA": "RI", "CEUTA": "CE", "MELILLA": "ML",
}


def filas_consultas_nacional(pdf) -> dict[str, tuple[float, float, float]]:
    """Tabla «Indicadores globales por comunidad autónoma» de consultas: tasa, días y % de más de 60 días.
    Las filas se reconocen por el nombre; si un nombre sale dos veces (errata), no se usa."""
    filas: dict[str, list[tuple[float, float, float]]] = {}
    for pagina in pdf.pages[13:16]:
        texto = norm(pagina.extract_text() or "")
        if "60" not in texto or "CONSULTAS" not in texto:
            continue
        for m in re.finditer(r"^([A-Z][A-Z .\-]+?) (\d+,\d+) (\d+) (\d+,\d+)\b", texto, re.M):
            ccaa = NOMBRES_NACIONAL.get(m.group(1).strip())
            if ccaa:
                filas.setdefault(ccaa, []).append(tuple(valor(g) for g in m.groups()[1:]))
        if len(filas) == len(FILAS):
            break
    return {ccaa: v[0] for ccaa, v in filas.items() if len(v) == 1}


def comprobar_erratas(corte: str, ruta: Path | None, filas: list[dict]) -> list[dict]:
    """Confirma con el informe nacional las filas asignadas por posición. Si no se puede, se detiene."""
    erratas = [e for e in ERRATAS if e["corte"] == corte]
    if not erratas:
        return []
    if ruta is None:
        raise SystemExit(f"{corte}: hay filas con el rótulo desplazado y falta el informe nacional para comprobarlas")
    idx = {(f["tipo"], f["campo"], f["medida"], f["ccaa"]): f["valor"] for f in filas}
    with pdfplumber.open(ruta) as pdf:
        nacional = filas_consultas_nacional(pdf)
    for e in erratas:
        if e["tipo"] != "consultas" or e["medida"] not in ("tasa", "dias", "pct_largo"):
            raise SystemExit(f"{corte}: errata de rótulos en pág. {e['pagina']} sin tabla nacional con la que comprobarla")
        pos = ("tasa", "dias", "pct_largo").index(e["medida"])
        for ccaa in e["ccaa"]:
            if ccaa not in nacional or nacional[ccaa][pos] != idx.get(("consultas", "total", e["medida"], ccaa)):
                raise SystemExit(f"{corte}: el informe nacional no confirma la fila de {ccaa} (pág. {e['pagina']})")
        print(f"  {corte}: rótulos desplazados en pág. {e['pagina']} ({', '.join(e['ccaa'])}), confirmados con {ruta.name}")
    return erratas


def diferencias_nacionales(corte: str, ruta: Path) -> dict[str, float]:
    """Cambio de pacientes quirúrgicos que publica el informe nacional (pág. 3) frente a otros cortes."""
    with pdfplumber.open(ruta) as pdf:
        texto = norm(pdf.pages[2].extract_text() or "")
    cab = next((l for l in texto.splitlines() if "ESTRUCTURAL" in l), "")
    # La cabecera trae las fechas de pacientes y, después, las de días: las dos primeras son las de pacientes.
    fechas = [f"{a}-{MESES[m.lower()]}" for m, a in re.findall(r"(JUNIO|DICIEMBRE) (\d{4})", cab)][:2]
    t = re.search(r"^TOTAL ([\d.]+) (-?[\d.]+) (-?[\d.]+) ", texto, re.M)
    if len(fechas) != 2 or not t:
        return {}
    return dict(zip(fechas, (valor(t.group(2)), valor(t.group(3)))))


def miles(n: float) -> str:
    return f"{int(n):,}".replace(",", ".")


def nombre_corte(corte: str) -> str:
    anio, mes = corte.split("-")
    return f"{'30 de junio' if mes == '06' else '31 de diciembre'} de {anio}"


def totales_sns(corte: str, ruta: Path | None, filas: list[dict]) -> dict | None:
    if ruta is None:
        return None
    with pdfplumber.open(ruta) as pdf:
        # Pacientes, tasa, [nº con más de 6 meses: solo algunos informes], % más de 6 meses, días.
        q = re.search(r"^TOTAL +([\d.]+) +([\d,]+) +(?:[\d.]+ +)?[\d,]+ +(\d+)$", norm(pdf.pages[7].extract_text()), re.M)
        c = re.search(r"^TOTAL +(\d+,\d+) +(\d+) +\d+,\d+(?:\*| +\*)? *$",
                      "\n".join(norm(p.extract_text()) for p in pdf.pages[13:16]), re.M)
    if not q or not c:
        raise SystemExit(f"Faltan los totales nacionales en {ruta.name}")
    pacientes, tasa_q, dias_q = map(valor, q.groups())
    tasa_c, dias_c = map(valor, c.groups())

    suma_q = sum(f["valor"] for f in filas if (f["tipo"], f["campo"], f["medida"]) == ("quirurgica", "total", "pacientes"))
    if suma_q != pacientes:
        raise SystemExit(f"El total nacional de pacientes quirúrgicos de {corte} ({pacientes}) no coincide con la suma ({suma_q})")
    # El detalle autonómico de consultas de junio de 2023 repite cifras de diciembre de 2022.
    return {"quirurgica": {"dias": int(dias_q), "tasa": tasa_q},
            "consultas": None if corte == "2023-06" else {"dias": int(dias_c), "tasa": tasa_c}}


def totales_quirurgicos(corte: str, carpeta: Path) -> list[dict]:
    nombre = f"LISTAS_PUBLICACION_{RESUMENES[corte]}.pdf"
    ruta = carpeta / nombre
    if not ruta.is_file():
        raise SystemExit(f"Falta {nombre} con los totales quirúrgicos de {corte}")
    with pdfplumber.open(ruta) as pdf:
        if corte_de(pdf) != corte:
            raise SystemExit(f"Corte incorrecto en el informe complementario {nombre}")
        texto = norm(pdf.pages[7].extract_text())
    filas = []
    for nombre_ccaa, ccaa in FILAS:
        m = re.search(rf"^{re.escape(nombre_ccaa)} +([\d.]+) +([\d,]+) +([\d,]+) +(\d+)(?: +SNS:.*)?$", texto, re.M)
        if not m:
            raise SystemExit(f"Falta el total quirúrgico de {ccaa} en {nombre}")
        for medida, dato in zip(("pacientes", "tasa", "pct_largo", "dias"), m.groups()):
            filas.append({"corte": corte, "tipo": "quirurgica", "campo": "total",
                          "medida": medida, "ccaa": ccaa, "valor": valor(dato)})
    return filas


def extraer(ruta: Path) -> tuple[str, list[dict]]:
    filas: list[dict] = []
    with pdfplumber.open(str(ruta)) as pdf:
        corte = corte_de(pdf)
        for num, tipo, medidas, campos, con_total in PAGINAS:
            ids = [c for c, _ in campos] + (["total"] if con_total else [])
            if corte in RESUMENES:
                if tipo == "quirurgica":
                    ids.remove("total")
                elif tipo == "consultas":
                    ids = ["total", *ids[:-1]]
                tablas = tablas_historicas(pdf.pages[num - 1], ids)
            else:
                tablas = tablas_pagina(pdf.pages[num - 1], corte, tipo, medidas)
            if len(tablas) != 2:
                raise SystemExit(f"Pág. {num}: se esperaban 2 tablas y hay {len(tablas)}")
            for medida, cols in zip(medidas, tablas):
                if len(cols) != len(ids):
                    raise SystemExit(f"Pág. {num} {medida}: {len(cols)} columnas, esperadas {len(ids)}")
                for campo, col in zip(ids, cols):
                    for (_, ccaa), txt in zip(FILAS, col):
                        v = valor(txt)
                        if v is not None:
                            filas.append({"corte": corte, "tipo": tipo, "campo": campo,
                                          "medida": medida, "ccaa": ccaa, "valor": v})
    if corte in RESUMENES:
        filas.extend(totales_quirurgicos(corte, ruta.parent))
    return corte, filas


def comprobar(filas: list[dict]) -> None:
    idx = {(f["corte"], f["tipo"], f["campo"], f["medida"], f["ccaa"]): f["valor"] for f in filas}
    if len(idx) != len(filas):
        raise SystemExit("Hay valores duplicados para el mismo corte, territorio y medida")
    for f in filas:
        v, medida = f["valor"], f["medida"]
        if v < 0 or (medida == "pct_largo" and v > 100) or (medida == "pacientes" and not v.is_integer()):
            raise SystemExit(f"Valor fuera del rango esperado: {f}")
    cortes = sorted({f["corte"] for f in filas})
    for corte in cortes:
        for tipo, campos in (("quirurgica", QUIRURGICA), ("consultas", CONSULTAS)):
            for _, ccaa in FILAS:
                suma = sum(idx.get((corte, tipo, c, "pacientes", ccaa), 0) for c, _ in campos)
                tot = idx[(corte, tipo, "total", "pacientes", ccaa)]
                # En quirúrgica el TOTAL es exactamente la suma de las 14 especialidades.
                # En consultas el TOTAL incluye especialidades que el informe no desglosa (suma < TOTAL).
                if (tipo == "quirurgica" and suma != tot) or suma > tot:
                    raise SystemExit(f"{corte} {tipo} {ccaa}: suma especialidades {suma} != TOTAL {tot}")
        for _, ccaa in FILAS:
            suma = sum(idx.get((corte, "procesos", c, "pacientes", ccaa), 0) for c, _ in PROCESOS[:11])
            tot = idx[(corte, "procesos", "total", "pacientes", ccaa)]
            if suma != tot:
                raise SystemExit(f"{corte} procesos {ccaa}: suma {suma} != total {tot}")
        # Población implícita = pacientes / tasa * 1000, tomada de la columna con más pacientes
        # (la más precisa) dentro de cada bloque. Los denominadores de bloques de
        # informes históricos pueden diferir. No se usan las tasas de las columnas de totales.
        for tipo in ("quirurgica", "procesos", "consultas"):
            for _, ccaa in FILAS:
                pares = [(pac, idx.get((corte, tipo, campo, "tasa", ccaa)), campo)
                         for (c2, t, campo, m, cc), pac in idx.items()
                         if (c2, t, m, cc) == (corte, tipo, "pacientes", ccaa) and campo != "total"]
                pac, tasa, _ = max((p, t, c) for p, t, c in pares if t)
                pob = pac / tasa * 1000
                for pac, tasa, campo in pares:
                    if tasa is not None and abs(pac / pob * 1000 - tasa) > 0.011:
                        raise SystemExit(f"{corte} {tipo}/{campo} {ccaa}: pacientes {pac} no cuadra con tasa {tasa}")


def info_pdf(ruta: Path) -> tuple[dict, list[str]]:
    """Versión del PDF (nombre, si es rectificado, fecha de modificación) y sus notas al pie
    (líneas que empiezan por "(1)" o "*"), para avisar en la web de qué fichero salen los datos."""
    with pdfplumber.open(ruta) as pdf:
        fecha = (pdf.metadata or {}).get("ModDate") or (pdf.metadata or {}).get("CreationDate") or ""
        notas: list[list[str]] = []
        for pagina in pdf.pages:
            actual = None
            for linea in (pagina.extract_text() or "").split(SALTO):
                l = linea.strip()
                if re.match(r"^(\(\d\)|\*)\s*\S", l):
                    actual = [l]
                    notas.append(actual)
                elif actual is not None and l and not l.lower().startswith(("fuente", "secretar")):
                    actual.append(l)  # la nota sigue en la línea siguiente
                else:
                    actual = None
        textos = list(dict.fromkeys(" ".join(partes) for partes in notas))
    m = re.match(r"D:(\d{4})(\d{2})(\d{2})", fecha)
    version = {
        "fichero": ruta.name,
        "rectificado": "rectific" in ruta.name.lower(),
        "fecha_pdf": f"{m.group(1)}-{m.group(2)}-{m.group(3)}" if m else None,
    }
    return version, textos


def main() -> None:
    rutas = [Path(p) for p in sys.argv[1:]] or sorted((RAIZ / "datos-originales").glob("Datos_ccaa_*.pdf"))
    if not rutas:
        raise SystemExit("No hay PDFs del SISLE en datos-originales/")
    filas: list[dict] = []
    informes = {}
    for r in rutas:
        with pdfplumber.open(r) as pdf:
            corte = corte_de(pdf)
        version, notas = info_pdf(r)
        prioridad = (version["rectificado"], version["fecha_pdf"] or "")
        anterior = informes.get(corte)
        if anterior and prioridad == anterior[0]:
            raise SystemExit(f"No se puede determinar qué versión del corte {corte} es la más reciente")
        if anterior is None or prioridad > anterior[0]:
            informes[corte] = (prioridad, r, version, notas)
    cortes = sorted(informes)
    carpetas = {informes[c][1].parent for c in cortes}
    pdf_nacional = {k: v for carpeta in carpetas for k, v in informes_nacionales(carpeta).items()}
    nombres = {c["id"]: c["nombre"] for c in json.loads((RAIZ / "src" / "data" / "ccaa.json").read_text(encoding="utf-8"))}
    versiones, notas_pdf, nacionales, avisos = {}, [], {}, []
    for corte in cortes:
        _, r, version, notas = informes[corte]
        corte, f = extraer(r)
        if corte in RESUMENES:
            version["resumen"] = f"LISTAS_PUBLICACION_{RESUMENES[corte]}.pdf"
        ruta_nac = pdf_nacional.get(corte)
        if ruta_nac is not None:
            version["nacional"] = ruta_nac.name
        versiones[corte] = version
        nacional = totales_sns(corte, ruta_nac, f)
        if nacional is not None:
            nacionales[corte] = nacional
        for e in comprobar_erratas(corte, ruta_nac, f):
            quien = " y ".join(nombres[c] for c in e["ccaa"])
            tabla = {"tasa": "pacientes por 1.000 habitantes", "dias": "tiempo medio de espera",
                     "pct_largo": "porcentaje de pacientes que esperan más de 60 días"}[e["medida"]]
            avisos.append({"corte": corte, "tipo": e["tipo"], "medida": e["medida"], "ccaa": e["ccaa"], "texto":
                f"En el informe por comunidades a {nombre_corte(corte)} (pág. {e['pagina']}, {tabla}), las filas de {quien} "
                f"aparecen con el nombre de la fila anterior. Se asignan según la tabla resumen por comunidad del informe "
                f"nacional del mismo corte ({ruta_nac.name})."})
        notas_pdf += [{"corte": corte, "texto": t} for t in notas]
        filas += f
        print(f"{r.name}: corte {corte}, {len(f)} valores")
    comprobar(filas)

    # Cambio de pacientes quirúrgicos que publica cada informe nacional frente a los cortes de referencia.
    total_q = {c: sum(f["valor"] for f in filas if f["corte"] == c and f["tipo"] == "quirurgica"
                      and f["campo"] == "total" and f["medida"] == "pacientes") for c in cortes}
    for corte in cortes:
        if corte not in pdf_nacional or corte in RESUMENES:
            continue
        for ref, dif in diferencias_nacionales(corte, pdf_nacional[corte]).items():
            if ref not in total_q:
                continue
            propio = total_q[corte] - total_q[ref]
            if propio == dif:
                continue
            v = versiones[ref]
            rect = (f", rectificada por el Ministerio ({v['fecha_pdf'].split('-')[2]}/{v['fecha_pdf'].split('-')[1]}/{v['fecha_pdf'].split('-')[0]}),"
                    if v["rectificado"] and v["fecha_pdf"] else "")
            signo = lambda n: ("+" if n > 0 else "−" if n < 0 else "") + miles(abs(n))
            avisos.append({"corte": corte, "tipo": "quirurgica", "campo": "total", "texto":
                f"El informe nacional a {nombre_corte(corte)} calcula el cambio de pacientes en lista de espera quirúrgica "
                f"respecto al {nombre_corte(ref)} ({signo(dif)}) sobre una cifra de {miles(total_q[corte] - dif)} pacientes en esa fecha. "
                f"La cifra vigente de ese corte{rect} es {miles(total_q[ref])}; con ella, el cambio en el conjunto del SNS (con Ceuta "
                f"y Melilla) es de {signo(propio)}. La web usa la cifra vigente."})
            print(f"  {corte}: el informe nacional da {dif:+.0f} frente a {ref}; con los datos vigentes, {propio:+.0f}")

    orden_t = {t["id"]: i for i, t in enumerate(TIPOS)}
    orden_m = {m["id"]: i for i, m in enumerate(MEDIDAS)}
    filas.sort(key=lambda f: (f["corte"], orden_t[f["tipo"]], f["campo"], orden_m[f["medida"]], f["ccaa"]))
    meta = {
        "fuente": "Ministerio de Sanidad — Sistema de Información sobre Listas de Espera en el SNS (SISLE-SNS), datos por comunidad autónoma",
        "url": "https://www.sanidad.gob.es/estadEstudios/estadisticas/inforRecopilaciones/listaEspera.htm",
        "cortes": cortes,
        "versiones": versiones,
        "totales_sns": nacionales,
        "notas_pdf": notas_pdf,
        # Notas de la web (no del Ministerio): erratas corregidas con el informe nacional y diferencias de cálculo.
        "avisos": avisos,
        "tipos": TIPOS,
        "medidas": MEDIDAS,
    }
    cuerpo = ",\n".join("    " + json.dumps(f, ensure_ascii=False) for f in filas)
    cab = json.dumps(meta, ensure_ascii=False, indent=2)[:-2]  # quita el "}" final
    SALIDA.write_text(cab + ',\n  "valores": [\n' + cuerpo + "\n  ]\n}\n", encoding="utf-8")
    json.loads(SALIDA.read_text(encoding="utf-8"))  # valida el JSON escrito
    print(f"Escrito {SALIDA.relative_to(RAIZ)}: {len(filas)} valores")


if __name__ == "__main__":
    main()
