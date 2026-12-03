# Sanidad por comunidades

Web pública estática para comparar el gasto sanitario público, las listas de espera y la opinión sobre la
sanidad (Barómetro Sanitario) y los profesionales de atención primaria de las 17 comunidades autónomas, con mapa, ranking, evolución, tabla descargable y una ficha por comunidad.

> **Estado:** todos los datos son **oficiales**: Estadística de Gasto Sanitario Público 2002-2024 y
> SISLE-SNS y SIAP (Ministerio de Sanidad), Barómetro Sanitario (Ministerio de Sanidad y CIS), esperanza de vida, mortalidad infantil e IPC (INE) y límites
> territoriales (IGN). Las cifras de gasto de
> 2023 y 2024 son provisionales.

## Tecnología

- Next.js (exportación estática, sin backend) y TypeScript
- Gráficos y mapa en SVG propio, sin librerías de gráficos en el navegador
- CSS propio, con modo oscuro
- Datos separados en `src/data`

## Secciones

- **Datos:** mapa (valor del año o crecimiento desde 2002), titulares automáticos, ranking, evolución
  (descontando o no la inflación), tabla con descarga en CSV, listas de espera por especialidad y proceso,
  gráfico «¿Gastar más reduce la espera?» y «Lo que opina la gente» (Barómetro Sanitario: satisfacción,
  valoración del médico de familia y acceso, con margen de error frente a la media de España). La dirección guarda la vista para compartirla.
- **Tu comunidad:** ficha con la posición en cada indicador frente a las otras 16, comparación con otra
  comunidad y notas del Ministerio sobre saltos en sus series.
- **Cómo leer los datos:** qué mide cada dato, fuentes, inflación, cómo comparar y límites.

Mapas y gráficos se pueden descargar en PNG; las tablas, en CSV.

## Instalación local

```bash
npm install
npm run dev
```

Abre http://localhost:3000

## Tests

```bash
npm test
```

## Estructura de datos

| Archivo | Contenido |
|---|---|
| `src/data/ccaa.json` | Las 17 comunidades (id + nombre) |
| `src/data/indicadores.json` | Qué se mide, unidad, fuente, URL y estado (`ejemplo` / `oficial`) |
| `src/data/valores.json` | Formato largo: una fila por `indicador` + `ccaa` + `anio` + `valor` |
| `src/data/perimetro-egsp.json` | Entidades que la EGSP empieza o deja de contar en cada comunidad, con importe y peso (generado) |
| `src/data/poblacion-equivalente.json` | Población protegida equivalente oficial por comunidad (certificados de Sanidad en las liquidaciones de Hacienda), para el gasto ajustado por edad (generado) |
| `src/data/listas-espera.json` | Listas de espera del SISLE-SNS por corte, lista, especialidad y territorio |
| `src/data/barometro.json` | Barómetro Sanitario por comunidad: valor, margen de error al 95 %, serie anterior a 2022 y fuentes con enlace (generado) |
| `src/data/recursos.json` | Personas asignadas por médico de familia, pediatra y enfermería (SIAP, 2004-2025) camas de hospital por 1.000 habitantes, ocupación, estancia media, cirugía mayor ambulatoria, ingresos, hospital de día, TAC, resonancia y mamógrafos (SIAE, 2010-2023); médicos y enfermería de los hospitales públicos (SIAE, 2016-2023); quirófanos (SIAE, 2010-2023, sin 2022); consultas al día por profesional (SIAP, 2009-2025) (generado) |
| `src/data/resultados.json` | Esperanza de vida al nacer y a los 65 años (1975-2025) y mortalidad infantil, media de tres años (1977-2025), por comunidad (INE) (generado) |
| `src/data/ipc.json` | Media anual del IPC general nacional (INE), para descontar la inflación |
| `src/data/mapa-ccaa.json` | Trazados SVG del mapa ya proyectados (IGN vía es-atlas) |
| `datos-originales/` | Ficheros descargados tal cual de la fuente, para trazabilidad (solo en local) |

Para añadir un indicador nuevo: añádelo a `indicadores.json` y sus filas a `valores.json`.
La web lo muestra automáticamente.

## Actualizar los datos oficiales

Los ficheros de `datos-originales/` **no se suben a GitHub** (están en `.gitignore`); se guardan solo en local.

1. Descarga el Excel de la Estadística de Gasto Sanitario Público ("Gasto real") desde
   https://www.sanidad.gob.es/estadEstudios/estadisticas/sisInfSanSNS/finGastoSanit.htm
2. Guárdalo como `datos-originales/egsp-gasto-real-2002-2024.xls` (o pasa la ruta al script).
3. Ejecuta:

```bash
pip install xlrd
python scripts/extraer_egsp.py [ruta_al_excel]
npm test
```

Antes, `python scripts/extraer_ppe.py` (población protegida equivalente; necesita los anexos de las liquidaciones del sistema de financiación en `datos-originales/`). El script regenera `src/data/valores.json`, las notas metodológicas (`src/data/notas-egsp.json`) y los cambios en la lista de entidades de cada comunidad (`src/data/perimetro-egsp.json`). Comprueba que los porcentajes cuadran con los importes y que la suma de las entidades da el total de cada comunidad.

## Actualizar las listas de espera (SISLE-SNS)

1. Descarga el PDF "Datos por comunidad autónoma" de cada corte (30 de junio / 31 de diciembre) desde
   https://www.sanidad.gob.es/estadEstudios/estadisticas/inforRecopilaciones/listaEspera.htm
2. Guárdalo en `datos-originales/` con un nombre que empiece por `Datos_ccaa_` (no se sube a GitHub).
3. Ejecuta:

```bash
pip install pdfplumber
python scripts/extraer_sisle.py
npm test
```

Para los cortes de diciembre de 2021 a diciembre de 2024, guarda también los siete
[PDF de indicadores resumen](https://www.sanidad.gob.es/estadEstudios/estadisticas/inforRecopilaciones/listaEsperaInfAnt.htm)
con su nombre original `LISTAS_PUBLICACION_*.pdf` en la misma carpeta. De ellos salen los totales quirúrgicos y las referencias nacionales de espera. Las referencias de 2025 están transcritas en el script desde las tablas territoriales de los dos informes, incluida la versión rectificada de diciembre.

El script regenera `src/data/listas-espera.json` por corte, lista, especialidad, medida y territorio.
Comprueba los recuentos frente a las tasas y contrasta los totales con sus desgloses. La web abre el
corte más reciente y permite explorar toda la serie semestral.

## Actualizar el Barómetro Sanitario

1. Descarga la serie por comunidad (`BS_1998-2025_Principales_variables_CCAA.xlsx`) desde
   https://www.sanidad.gob.es/estadEstudios/estadisticas/inforRecopilaciones/barometro/home.htm y el informe anual
   (`barometro-informe-2025.pdf`); guárdalos en `datos-originales/`.
2. Descarga los microdatos del CIS de cada año (enlaces en `scripts/extraer_barometro.py`) y descomprímelos en
   `datos-originales/cis-barometro/<estudio>/`.
3. Ejecuta `python scripts/extraer_barometro.py` y `npm test`.

El script comprueba que los microdatos de 2025 reproducen la serie oficial y las cifras del informe. 2022-2024 se
toman de la serie del Ministerio (recalculada; los microdatos no la reproducen exactamente), con márgenes de los
microdatos. Antes de 2022 la encuesta era en persona: esa serie se muestra aparte, sin compararla.

## Actualizar los recursos (SIAP)

En el [Portal Estadístico](https://pestadistico.inteligenciadegestion.sanidad.gob.es/publicoSNS/S/sistema-de-informacion-de-atencion-primaria-siap)
> Profesionales, exporta a CSV dos cubos y guárdalos en `datos-originales/siap/`:

1. «Equipos de Atención primaria (EAP)»: filas Año y Comunidad Autónoma, columnas Tipo de profesional, medidas
   Nº de profesionales y Población asignada → `siap-profesionales-eap-2004-2025.csv`.
2. «Modalidades asistenciales»: filas Año y Comunidad Autónoma, columnas Tipo de profesional (nivel detallado)
   → `siap-profesionales-modalidades-2004-2025.csv` (solo para comprobar).

Para las camas de hospital, guarda en `datos-originales/siae/` las «Tablas por Comunidades Autónomas» de cada año
(2010-2023) de la [Estadística de Centros Sanitarios de Atención Especializada](https://www.sanidad.gob.es/estadEstudios/estadisticas/estHospiInternado/inforAnual/homeESCRI.htm)
y sus «Años anteriores», con el nombre `Tablas_CCAA_AAAA.xls` o `.xlsx`, y las tablas nacionales de evolución de la
dotación (`Dotacion_evol_2010_19.xlsx` y `Dotacion_Evolucion_2014-2023.xlsx`) y del personal
(`Personal_Evolucion_2014-2023.xlsx`), que sirven para comprobar, y el informe anual de 2023 en PDF
(`2023_INFORME_ANUAL_SIAE.pdf`: de él sale el % de la red pública del personal de 2023).

Después, `python scripts/extraer_recursos.py` y `npm test`.

## Actualizar los resultados en salud (INE)

```bash
python scripts/extraer_resultados.py
```

Descarga de la API del INE las tablas 1448, 1449, 1414, 1415 (esperanza de vida), 1447 (tasa de mortalidad infantil),
6552 (defunciones de menores de un año) y 6525 (nacimientos, mensual) a `datos-originales/ine/` (borra un fichero para
volver a descargarlo). Comprueba que la tasa del INE es defunciones ÷ nacimientos en cada comunidad y año, y que España
coincide con la nota de prensa del año (actualiza `NOTA_2025` y la fecha `publicado` cuando salga un año nuevo).

## Actualizar las necesidades de atención médica no cubiertas y los reingresos

`python scripts/extraer_acceso_reingresos.py` genera `src/data/acceso-reingresos.json`. Lee la tabla 79194 del INE desde 2015
y el indicador 225 de INCLASNS para 2024. Las cifras de reingresos de 2021–2023 proceden de los gráficos de los informes
anuales del SNS, transcritos con su referencia en el script. Los archivos descargados se guardan en `datos-originales/ine/`
y `datos-originales/rae-cmbd/`. El script comprueba que las 17 series están completas y que el total SNS de cada informe coincide con INCLASNS.

## Actualizar las fichas de Ceuta y Melilla y los años de vida saludable

- `python scripts/extraer_ingesa.py` lee las ratios, las consultas y el inventario hospitalario de la Memoria INGESA 2025. Guarda el PDF en `datos-originales/memoria-ingesa-2025.pdf` y comprueba los totales publicados de consultas y recursos.
- `python scripts/extraer_resultados.py` y `python scripts/extraer_acceso_reingresos.py` incluyen las cifras oficiales de las dos ciudades. La mortalidad infantil trienal omite las ventanas con 2006, cuando la tasa anual y los recuentos del INE discrepan en ambas ciudades.
- `python scripts/extraer_vida_saludable.py` lee la transcripción de la tabla 7 de Sanidad (2006–2024) y comprueba el último año contra el cuadro oficial de bienestar. La fila de Ceuta y Melilla es conjunta.

## Actualizar las hospitalizaciones potencialmente evitables

En [iCMBD](https://icmbd.sanidad.gob.es/), elige «Hospitalizaciones potencialmente evitables», «PQI 92» y «Descriptivo básico», sin filtros y agrupando por comunidad del hospital. Exporta el CSV de cada año de 2017 a 2023 como `datos-originales/rae-cmbd/icmbd-pqi/pqi92-AAAA.csv`. Ejecuta `python scripts/extraer_hospitalizaciones_evitables.py`. Lee la tasa ajustada tal como la publica Sanidad, comprueba la tasa bruta contra los recuentos y verifica que las altas y la población cuadran con el total nacional.

## Actualizar los indicadores de prevención

`python scripts/extraer_prevencion.py` regenera `src/data/prevencion.json` con la cobertura de dos dosis de triple vírica
(INCLASNS, indicador 60) y la prueba de sangre oculta en heces en personas de 50 a 69 años (tablas 71927 y 81219 del INE).
El script descarga los originales que falten a `datos-originales/`. Conserva los huecos de vacunación y verifica las cifras
nacionales de referencia y la coherencia de las categorías de respuesta de la encuesta.

## Saber cuándo hay datos nuevos

Cada lunes, GitHub Actions ejecuta `python scripts/vigilar_fuentes.py --issues` (`.github/workflows/vigilante.yml`):
comprueba las páginas y API oficiales y abre un issue con la etiqueta `vigilante` si alguna fuente publica datos más
recientes que los de la web, si no se pudo leer o, en enero y julio, para recordar las fuentes de revisión manual.
No cambia la web. En local, `python scripts/vigilar_fuentes.py` muestra el informe en pantalla.

## Actualizar el IPC (inflación)

```bash
python scripts/extraer_ipc.py
```

Descarga la serie IPC290751 del INE (índice general nacional enlazado desde 1961, base 2025; tabla 24077), guarda la respuesta en
`datos-originales/` y escribe la media de cada año completo en `src/data/ipc.json`.

## Regenerar el mapa

Solo hace falta si cambian los límites. Descarga
https://cdn.jsdelivr.net/npm/es-atlas@0.6.0/es/autonomous_regions.json a
`datos-originales/es-atlas-0.6.0-autonomous_regions.json` y ejecuta:

```bash
node scripts/proyectar_mapa.mjs
```

## Despliegue

Igual que cualquier proyecto Next.js en Vercel: conecta el repositorio de GitHub y despliega.
