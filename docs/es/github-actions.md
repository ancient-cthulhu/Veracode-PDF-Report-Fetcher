# Configuración en GitHub Actions

[English](../github-actions.md) | **Español**

[`.github/workflows/pdf-reports.yml`](../../.github/workflows/pdf-reports.yml) se ejecuta en tu copia de este repositorio:

| Disparador | Informa sobre | Resultado |
|---|---|---|
| Día 1 de cada mes, 06:00 UTC | Las variables del repositorio y `apps.txt` | PDF como artifact de la ejecución, tabla en el resumen del job |
| **Run workflow** | Los campos del formulario | Igual |

Necesita una cuenta de servicio de API con el rol **Results API** y acceso de equipo a las aplicaciones.

## 1. Copia el repositorio

Importa o haz fork de este repositorio en tu organización (**Use this template**, o `git clone` y push a un repositorio nuevo). Puede ser privado.

## 2. Añade los secrets

**Settings > Secrets and variables > Actions > Secrets > New repository secret**

| Secret | Valor |
|---|---|
| `VERACODE_API_ID` | API ID de la cuenta de servicio |
| `VERACODE_API_KEY` | API key de la cuenta de servicio |

## 3. Elige sobre qué informa la ejecución programada

**Settings > Secrets and variables > Actions > Variables > New repository variable.** Define al menos una variable de selección, o haz commit de un `apps.txt` (un nombre de aplicación por línea) en la raíz del repositorio.

| Variable | Ejemplo | Flag |
|---|---|---|
| `PDF_REPORT_COLLECTION` | `PCI Apps` | `--collection` |
| `PDF_REPORT_TEAM` | `Payments` | `--team` |
| `PDF_REPORT_TAG` | `pci` | `--tag` |
| `PDF_REPORT_MATCH` | `payments-*` | `--match` |
| `PDF_REPORT_PRESET` | `executive` | `--preset` |
| `PDF_REPORT_SEVERITY` | `high` | `--severity` |
| `PDF_REPORT_SCANNED_WITHIN` | `45d` | `--scanned-within` |

Ejemplo: `PDF_REPORT_COLLECTION=PCI Apps` y `PDF_REPORT_PRESET=executive` ejecutan
`python pdf_report.py --output reports --collection "PCI Apps" --preset executive` cada mes.

Para cambiar el día o la hora, edita la línea `cron` de `.github/workflows/pdf-reports.yml`.

## 4. Ejecútalo una vez

**Actions > Veracode PDF reports > Run workflow.** Escribe un nombre de aplicación, marca **Only show what would be generated** para una primera comprobación y después vuelve a ejecutarlo sin marcarla.

Las ejecuciones manuales usan solo los campos del formulario; las programadas usan solo las variables y `apps.txt`.

## 5. Recoge los PDF

Abre la ejecución. El resumen del job lista cada aplicación con su estado; los PDF y `summary.csv` están en **Artifacts** (`veracode-pdf-reports-<número de ejecución>`) durante 30 días.

## Solución de problemas

| Qué ves | Por qué | Solución |
|---|---|---|
| La ejecución programada falla con `No applications selected` | No hay variable de selección ni `apps.txt` | Define una variable del [paso 3](#3-elige-sobre-qué-informa-la-ejecución-programada) |
| Las ejecuciones programadas nunca arrancan en la copia | Las programaciones están desactivadas en los forks hasta que las activas, y GitHub las pausa en repositorios públicos tras 60 días sin actividad | Pestaña **Actions**: activa el workflow |
| `Authentication failed (HTTP 401)` | Falta un secret o es incorrecto | Vuelve a introducir los dos secrets |
| No hay artifact en un dry run | Un dry run no genera nada | Vuelve a ejecutarlo sin marcar la casilla de dry run |
