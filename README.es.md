# Veracode PDF Report Fetcher

[English](README.md) | **Español**

> **Herramienta de la comunidad.** No es un producto oficial de Veracode y no está cubierta por el soporte técnico de Veracode. Úsala bajo tu propio criterio.

Descarga los informes Custom PDF de Veracode de uno o muchos perfiles de aplicación, desde menús interactivos o con un solo comando en CI. Cómo funciona: [docs/es/how-it-works.md](docs/es/how-it-works.md). Configuración en GitHub Actions: [docs/es/github-actions.md](docs/es/github-actions.md).

## Por qué usarla

- **Basada en la Custom PDF REST API de Veracode**: las mismas secciones que eliges en **Download > Customizable Report** en la página de resultados, con los hallazgos de SCA junto a los resultados estáticos, dinámicos y manuales.
- **Muchos informes en una ejecución**: elige aplicaciones por nombre, archivo de aplicaciones, colección, patrón de nombre, equipo, unidad de negocio o etiqueta. Hasta 10 informes se generan a la vez.
- **Presets en lugar de 14 interruptores de sección**: `full`, `executive`, `developer`, `mitigations`, `audit`, cada uno pensado para quien lee el informe, y después `--include` / `--exclude` para secciones sueltas. Todos los presets empiezan por si la aplicación cumple la política.
- **Los menús te muestran el comando**: el modo interactivo termina imprimiendo la misma ejecución como flags, lista para pegar en un script o pipeline.
- **Lista para CI**: sin preguntas cuando pasas flags, un `summary.csv` por ejecución, un resumen del job en GitHub Actions y códigos de salida que solo fallan el job cuando falta un informe que pediste.

## Instalación

```bash
pip install -r requirements.txt    # requests, veracode-api-signing. Python 3.9+
```

## Credenciales

```bash
export VERACODE_API_ID=<tu API ID>
export VERACODE_API_KEY=<tu API key>
```

O usa `~/.veracode/credentials` (perfil `[default]`; `VERACODE_API_PROFILE` elige otro). También se aceptan `VERACODE_API_KEY_ID` / `VERACODE_API_KEY_SECRET`.

| Cuenta | Necesita |
|---|---|
| Cuenta de servicio de API (recomendada para CI) | Rol **Results API** |
| Cuenta de usuario | Rol **Executive**, **Reviewer** o **Security Lead** |
| Ambas | Acceso de equipo a cada aplicación (los usuarios de API sin equipo ven todas las aplicaciones) y al menos un escaneo de política publicado |

La herramienta firma las peticiones con credenciales de API HMAC (no admite OAuth client credentials). La región (US o EU) se toma de tus credenciales de API. La Custom PDF API no está disponible en la región US Federal.

## Ejemplos

```bash
# Interactivo: elige aplicaciones, un preset y activa o desactiva secciones
python pdf_report.py

# Una aplicación, todas las secciones
python pdf_report.py --app "Payments API"

# Paquete para dirección de una colección, solo hallazgos high y very high
python pdf_report.py --collection "PCI Apps" --preset executive --severity high

# Todas las aplicaciones de un equipo escaneadas en los últimos 90 días, primero en vista previa
python pdf_report.py --team Payments --scanned-within 90d --dry-run
python pdf_report.py --team Payments --scanned-within 90d

# Aplicaciones de un archivo (un nombre por línea, # para comentarios) en una carpeta fija
python pdf_report.py --apps-file apps.txt --output reports

# Patrón de nombre más filtro de etiqueta: solo aplicaciones "payments-*" con la etiqueta pci
python pdf_report.py --match "payments-*" --tag pci

# Informe para desarrolladores con todos los hallazgos, no solo los que afectan a la política
python pdf_report.py --app "Payments API" --preset developer --all-findings

# Preset executive más las tablas de mitigaciones, sin la lista de hallazgos
python pdf_report.py --app "Payments API" --preset executive --include approved-mitigations,proposed-mitigations --exclude findings-summary

# Solo resultados estáticos y de SCA, fechas del informe en hora de Nueva York
python pdf_report.py --app "Payments API" --scan-types static,sca --timezone America/New_York

# Muestra todas las secciones y presets
python pdf_report.py --list-sections
```

El final de una sesión interactiva:

```text
── Step 4 of 4: Review and generate ─────────────────────────────
  Apps        2 reports to generate
              + payments-api
              + payments-web
  Content     Developer preset, 6 sections
  Severity    high and above
  Findings    only findings that affect policy (Veracode default)
  Scan types  auto, from each app's published scans

Save reports to [pdf_reports/2026-12-16_234713]: reports

Same run without menus, for scripts and CI:
  python pdf_report.py --app payments-api --app payments-web --preset developer --severity high --output reports

Generate 2 reports now? (Y/n):
```

## Elegir aplicaciones

| Tipo | Flags | Regla |
|---|---|---|
| Fuentes | `--app`, `--apps-file`, `--collection`, `--match` | Cada una añade aplicaciones. Combínalas libremente. |
| Filtros | `--team`, `--business-unit`, `--tag` | Acotan las fuentes. Un filtro coincide con cualquiera de sus valores. Filtros distintos deben coincidir todos. Solos, eligen entre todas las aplicaciones que ves. |
| Antigüedad | `--scanned-within` | Omite las aplicaciones cuyo último escaneo de política publicado es más antiguo que la ventana. |

Los nombres no distinguen mayúsculas. `--match` admite los comodines `*` y `?`. Las aplicaciones sin escaneo de política publicado se omiten (salvo con `--sca-only`). En los menús interactivos cada elección añade aplicaciones: elegir dos aplicaciones y después un equipo da esas dos aplicaciones más las del equipo.

## Contenido del informe

| Preset | Para | Qué responde |
|---|---|---|
| `full` (por defecto) | Cualquiera | Todo (las 14 secciones) |
| `executive` | Dirección | Si la aplicación cumple la política y qué queda abierto |
| `developer` | Desarrolladores | Si cumple la política, y después cada hallazgo en detalle con las descripciones de categorías de fallos y el detalle de SCA |
| `mitigations` | Revisores de seguridad | Resultado de la política y todas las mitigaciones propuestas, aprobadas y rechazadas |
| `audit` | Auditoría, cumplimiento | Resultado de la política, lista de hallazgos, mitigaciones aprobadas, cómo se hizo cada escaneo, metodología de Veracode |

| Sección | En el PDF | full | executive | developer | mitigations | audit |
|---|---|:-:|:-:|:-:|:-:|:-:|
| `summary` | Resumen ejecutivo | ✓ | ✓ | ✓ | ✓ | ✓ |
| `policy` | Evaluación de la política (cumple o no) | ✓ | ✓ | ✓ | ✓ | ✓ |
| `findings-summary` | Lista de hallazgos | ✓ | ✓ | ✓ | | ✓ |
| `findings-details` | Detalle de cada hallazgo | ✓ | | ✓ | | |
| `flaw-categories` | Descripción de las categorías de fallos | ✓ | | ✓ | | |
| `sca-details` | Detalle de las vulnerabilidades de código abierto (SCA) (solo con resultados de SCA) | ✓ | | ✓ | | |
| `changes` | Cambios desde el último escaneo | ✓ | | | | ✓ |
| `static-details` | Detalle del escaneo estático (solo con resultados estáticos) | ✓ | | | | ✓ |
| `dynamic-details` | Detalle del escaneo dinámico (solo con resultados dinámicos) | ✓ | | | | ✓ |
| `pentest` | Resumen de la prueba de penetración manual (solo con resultados manuales) | ✓ | | | | ✓ |
| `proposed-mitigations` | Hallazgos con mitigaciones propuestas | ✓ | | | ✓ | |
| `approved-mitigations` | Hallazgos con mitigaciones aprobadas | ✓ | | | ✓ | ✓ |
| `rejected-mitigations` | Hallazgos con mitigaciones rechazadas | ✓ | | | ✓ | |
| `methodology` | Metodología de Veracode | ✓ | | | | ✓ |

`--list-sections` imprime la misma tabla.

**Tipos de escaneo:** por defecto cada informe cubre todos los tipos de escaneo publicados de la aplicación (static, dynamic, manual) más SCA cuando el perfil tiene resultados de SCA. Las secciones de un tipo de escaneo que el informe no cubre se desactivan para esa aplicación.

## Flags

| Flag | Efecto |
|---|---|
| `--app`, `-a NAME` | Nombre del perfil de aplicación. Repetible. |
| `--apps-file FILE` | Un nombre de aplicación por línea. Se ignoran las líneas vacías y las que empiezan por `#`. UTF-8, UTF-16 o Windows-1252. |
| `--collection`, `-c NAME` | Todas las aplicaciones de la colección. Repetible. |
| `--match`, `-m PATTERN` | Aplicaciones cuyo nombre coincide con el patrón. Repetible. |
| `--team NAME` | Solo aplicaciones asignadas al equipo. Repetible o separado por comas. |
| `--business-unit NAME` | Solo aplicaciones de la unidad de negocio. Repetible. |
| `--tag TAG` | Solo aplicaciones con la etiqueta. Repetible o separado por comas. |
| `--scanned-within AGE` | Solo aplicaciones cuyo último escaneo publicado es más reciente que `AGE`: `30m`, `12h`, `90d`. |
| `--preset`, `-p NAME` | Conjunto inicial de secciones. Por defecto `full`. |
| `--include SECTIONS` | Añade secciones al preset. Separadas por comas. |
| `--exclude SECTIONS` | Quita secciones del preset. Separadas por comas. |
| `--severity`, `-s LEVEL` | Severidad mínima a incluir: `all` (por defecto), `very-high`, `high`, `medium`, `low`, `very-low`. |
| `--scan-types TYPES` | `auto` (por defecto) o una lista de `static`, `dynamic`, `manual`, `sca`. |
| `--all-findings` | Lista todos los hallazgos en lugar de solo los que afectan a la política. |
| `--sca-only` | Informe solo de SCA (modo SCA independiente de Veracode). |
| `--timezone ZONE` | Zona horaria de las fechas del informe, p. ej. `Europe/Madrid`. Por defecto: la variable de entorno `TZ`, si no UTC. |
| `--list-sections` | Imprime los presets y qué secciones incluye cada uno, y termina. |
| `--output`, `-o DIR` | Carpeta para los PDF y `summary.csv`. Por defecto `pdf_reports/<fecha_hora>/`. |
| `--region`, `-r` | `auto` (por defecto, según las credenciales), `us` o `eu`. |
| `--parallel N` | Informes que se generan a la vez, de 1 a 10. Por defecto 4. |
| `--timeout MIN` | Minutos de espera por informe, de 1 a 240. Por defecto 30. |
| `--dry-run` | Resuelve las aplicaciones e imprime los tipos de escaneo y las secciones de cada una. No genera ni escribe nada. |
| `--interactive`, `-i` | Abre los menús aunque pases flags. Los menús sustituyen a los flags de selección y contenido; `--output`, `--timezone`, `--parallel` y `--timeout` siguen aplicando. |
| `--quiet`, `-q` | Imprime solo los archivos guardados, los fallos y el resumen. |
| `--version` | Imprime la versión. |

Sin flags de selección, la herramienta abre los menús cuando se ejecuta en una terminal y termina con código 2 en otro caso, así que un pipeline nunca se queda esperando una respuesta.

## Salida

```text
reports/
├── payments-api.pdf
├── payments-web.pdf
└── summary.csv
```

- **Los PDF** llevan el nombre de la aplicación (los caracteres que no son letras, dígitos, `.`, `_` o `-` pasan a `_`; los nombres de dispositivo de Windows como `CON` llevan un `_` delante). Dos aplicaciones que quedan con el mismo nombre reciben `_<app id>` al final. Los archivos existentes con el mismo nombre se reemplazan.
- **`summary.csv`**: `app, status, file, scan_types, request_id, seconds, detail`, con los fallos primero. El estado es `GENERATED`, `SKIPPED` o `FAILED`. Los valores que empiezan por `=`, `+`, `-` o `@` llevan un `'` delante para que las hojas de cálculo no los ejecuten como fórmulas.
- **GitHub Actions**: la misma tabla va al resumen del job.
- Un informe solo se escribe cuando se ha descargado entero y empieza por `%PDF-`. Las descargas parciales se borran.
- **Progreso**: una línea por informe al empezar y al guardarse. En una terminal, una línea de estado muestra el tiempo transcurrido y cuántos informes están guardados, en preparación o en cola; en los logs de CI ese estado se imprime una vez por minuto. Los colores se desactivan cuando la salida se redirige a un archivo; define `NO_COLOR=1` para desactivarlos siempre.

## Códigos de salida

| Código | Significado |
|---|---|
| `0` | Se generaron todos los informes. Las aplicaciones omitidas de una colección, un patrón o un filtro no cuentan. |
| `1` | Falló al menos un informe, o una aplicación nombrada con `--app` / `--apps-file` no obtuvo informe (no encontrada, sin escaneo publicado, fuera de `--scanned-within`). |
| `2` | No se pudo ejecutar nada: credenciales ausentes o rechazadas (HTTP 401), región Federal, flags incorrectos, colección no encontrada, ninguna aplicación coincide. |
| `130` | Interrumpido. `summary.csv` se escribe igualmente. |

## CI

[`.github/workflows/pdf-reports.yml`](.github/workflows/pdf-reports.yml) se ejecuta en tu copia de este repositorio: un paquete mensual de informes programado y un formulario **Run workflow** para ejecuciones puntuales. Los PDF se suben como artifact de la ejecución y aparecen en el resumen del job. Configuración: [docs/es/github-actions.md](docs/es/github-actions.md).

Cualquier otro pipeline ejecuta el mismo comando; los códigos de salida de arriba deciden si el job falla.

## Limitaciones

- **Solo escaneos de política.** La Custom PDF API informa sobre el último escaneo de política publicado de la aplicación. No se pueden elegir escaneos de sandbox ni builds anteriores.
- **Un PDF por aplicación.** Una colección produce un archivo por aplicación, no un documento combinado.
- **Solo regiones US y EU.**
- **Veracode genera cada informe de forma asíncrona.** La espera depende de la aplicación; sube `--timeout` si los informes agotan el tiempo.
- **El enlace de descarga caduca**, así que cada informe se descarga en cuanto está listo. Una descarga fallida tiene un reintento con un enlace nuevo.

## Solución de problemas

| Mensaje | Solución |
|---|---|
| `Veracode API credentials are missing or malformed` | Define `VERACODE_API_ID` y `VERACODE_API_KEY`, o revisa `~/.veracode/credentials`. |
| `Authentication failed (HTTP 401)` | ID o clave incorrectos o caducados, OAuth client credentials en lugar de HMAC, o `--region` apuntando a la otra región. Usa credenciales de API HMAC y deja `--region` en `auto`. |
| `HTTP 403 ... needs the Results API role` | Añade el rol indicado en [Credenciales](#credenciales) y acceso de equipo a la aplicación. |
| `application not found or no access` | Revisa el nombre, o da a la cuenta acceso de equipo a la aplicación. |
| `no published policy scan` | Ejecuta y publica un escaneo de política de la aplicación. |
| `latest scan ... is older than the --scanned-within window` | La aplicación no se escaneó lo bastante recientemente. Amplía la ventana o vuelve a escanear. |
| `report not ready after 30 min` | Sube `--timeout`. El ID de la petición está en `summary.csv`. |
| `Veracode reported report status ERROR` | Reintenta más tarde. Si se repite, envía el ID de la petición de `summary.csv` al soporte de Veracode. |
| `No applications selected` (en CI) | Añade `--app`, `--collection`, `--match`, `--team`, `--business-unit` o `--tag`. |
| `Collection not found or not visible to this account` | Revisa el nombre de la colección y que la cuenta pueda verla. |
