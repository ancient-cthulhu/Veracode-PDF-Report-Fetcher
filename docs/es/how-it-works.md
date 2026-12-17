# Cómo funciona

[English](../how-it-works.md) | **Español**

## Flujo

| Paso | Llamada a la API | Qué pasa |
|---|---|---|
| 1. Resolver aplicaciones | `GET /appsec/v1/applications` (y `/appsec/v1/collections`, `.../assets` con `--collection`) | Los nombres pasan a IDs numéricos de aplicación. Los filtros, la antigüedad y las reglas de omisión se aplican sobre los datos del perfil. |
| 2. Enviar | `POST /report/pdf` | Una petición por aplicación con `app_id`, tipos de escaneo, severidad y los interruptores de sección. Veracode devuelve un `request_id`. |
| 3. Consultar | `GET /report/pdf/{request_id}` | Cada 5 s, espaciando hasta cada 30 s, hasta `COMPLETE`, `ERROR`, `CANCELLED` o `--timeout`. |
| 4. Descargar | `downloadUrl` de la consulta | Se descarga en el momento (el enlace caduca), se comprueba que empieza por `%PDF-` y se mueve a su sitio. |
| 5. Resumir | ninguna | `summary.csv`, resumen en consola y resumen del job de GitHub cuando `GITHUB_STEP_SUMMARY` está definida. |

Los pasos 2-4 se ejecutan para hasta `--parallel` aplicaciones a la vez (4 por defecto).

## Reglas de omisión

Una aplicación se omite, con el motivo en `summary.csv`, cuando:

| Motivo | Causa |
|---|---|
| `application not found or no access` | La cuenta no ve ningún perfil con ese nombre exacto (sin distinguir mayúsculas). |
| `no published policy scan` | El perfil lista escaneos, pero ninguno publicado (no se comprueba con `--sca-only`). |
| `not in team ...` / `not in business unit ...` / `no tag ...` | Fuera de los filtros. |
| `latest scan ... is older than the --scanned-within window` | La fecha del último escaneo publicado del perfil queda fuera de la ventana. |
| `no scan date on the app profile` | Se usa `--scanned-within` y el perfil no tiene fecha de escaneo. |
| `none of the chosen sections apply to this app's scan types` | Todas las secciones elegidas dependen de un tipo de escaneo que el informe no cubre, p. ej. solo `pentest` para una aplicación sin resultados manuales. |
| `application has no numeric id in the API response` | La Applications API devolvió el perfil sin el `id` numérico que necesita la Custom PDF API. |

Una aplicación omitida solo hace fallar la ejecución (salida 1) si la nombraste con `--app` o `--apps-file`.

## Tipos de escaneo

`--scan-types auto` (por defecto) lee la lista `scans` del perfil:

| El perfil muestra | El informe recibe |
|---|---|
| Escaneo estático publicado | `Static` |
| Escaneo dinámico publicado | `Dynamic` |
| Escaneo manual publicado | `Manual` |
| Escaneo de SCA publicado, o un escaneo estático publicado con SCA activado en el perfil | `SCA` |

Sin una lista explícita, la propia API usa solo `Static`, así que los resultados de SCA quedarían fuera. `--dry-run` muestra los tipos de escaneo elegidos para cada aplicación y por qué.

Las secciones ligadas a un tipo de escaneo (`static-details`, `dynamic-details`, `pentest`, `sca-details`) se desactivan cuando el informe no cubre ese tipo.

## Cuerpo de la petición

`python pdf_report.py --app payments-web --preset executive --include changes` envía:

```json
{
  "app_id": 102,
  "scan_types": ["Static", "Dynamic", "SCA"],
  "findings_severity_level": "all",
  "findings_impacting_policy": true,
  "executive_summary": true,
  "policy_evaluation": true,
  "findings_summary": true,
  "findings_details": false,
  "flaw_category_details": false,
  "sca_vulnerability_details": false,
  "changes_from_last_scan": true,
  "static_scan_details": false,
  "dynamic_scan_details": false,
  "penetration_test_summary": false,
  "proposed_mitigated_findings": false,
  "approved_mitigated_findings": false,
  "rejected_mitigated_findings": false,
  "veracode_methodology": false,
  "sca_standalone": false
}
```

Todos los interruptores se envían de forma explícita, así que el informe nunca depende de los valores por defecto de la API. `--all-findings` pone `findings_impacting_policy` a `false`. `--timezone` añade la cabecera `X-Timezone-Zoneid`.

## Fiabilidad

- **Límite de peticiones:** 400 por minuto compartidas por todos los workers, por debajo de las 500 por minuto de Veracode.
- **Reintentos:** HTTP 429 (respetando `Retry-After`), 500, 502, 503, 504 y errores de red, hasta 5 veces con espera creciente. Cada reintento se vuelve a firmar, porque una cabecera HMAC repetida se rechaza.
- **HTTP 401** detiene la ejecución (salida 2): cualquier otra petición fallaría igual.
- **Ctrl+C** deja de consultar, marca las aplicaciones sin terminar como `interrupted` y escribe `summary.csv` igualmente.
- **Las credenciales** nunca se imprimen. Los errores por claves mal formadas usan un mensaje fijo.

## Región

`--region auto` lee el prefijo del API ID: sin prefijo o con prefijo global es US (`api.veracode.com`), con prefijo EU es EU (`api.veracode.eu`), y con prefijo Federal termina con salida 2, porque la Custom PDF API no está disponible allí. `VERACODE_API_BASE_URL` sustituye el host, por ejemplo para pasar por un proxy.

## Elegir flags

| Objetivo | Flags |
|---|---|
| Paquete mensual para dirección | `--collection "<nombre>" --preset executive --severity high` |
| Dar a los desarrolladores su backlog | `--team <equipo> --preset developer --all-findings` |
| Revisar las decisiones de mitigación | `--match "*" --preset mitigations --scanned-within 365d` |
| Evidencias para una auditoría | `--collection "<nombre>" --preset audit` |
| Informe solo si el escaneo de política acaba de terminar (en un pipeline, después del paso de escaneo) | `--app "<nombre>" --scanned-within 3h` |
| Revisar una selección antes de una ejecución grande | añade `--dry-run` |
