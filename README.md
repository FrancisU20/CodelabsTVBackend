# CodelabsTVBackend

El validador de Codelabs TV mide las señales en español de IPTV-org y publica una lista para Android. La aplicación vive en CodelabsTVFrontend. Este repositorio incluye el ejecutable local y un manejador compatible con Lambda. En producción, EventBridge Scheduler inicia el proceso diario en Fargate a las 20:00 de Ecuador continental. El [ADR 006](docs/adr/006-catalog-production.md) describe el despliegue y la distribución privada.

## Pruebas locales

Desde la raíz, con Python 3.13 o 3.14, ejecuta las pruebas sin consultar las señales ni el televisor.

```sh
python3 -m venv .venv
.venv/bin/python -m pip install -r tools/catalog-audit/cloud-requirements.txt
.venv/bin/python -m unittest discover -s tools/catalog-audit
```

Con Node.js 22, ejecuta `npm ci --ignore-scripts` y `npm test` desde `infrastructure/` para sintetizar y comprobar las plantillas.

## Operación local

Ejecuta desde un directorio privado y persistente fuera de Git. El directorio de trabajo es la raíz de estado del ejecutable local. Las mediciones reales necesitan acceso a Internet y `/usr/bin/curl`. El [ADR 004](docs/adr/004-verified-catalog.md) recoge la política de validación y el [ADR 005](docs/adr/005-daily-publication.md) describe la recuperación, la entrega y los requisitos del almacenamiento.

- `periodic.validate()` inicia o reanuda manualmente la validación del día.
- `python /ruta/al/repositorio/tools/catalog-audit/periodic.py` comprueba el horario diario desde las 20:00 en `America/Guayaquil`. Con los argumentos adicionales `adb serial` también comprueba la entrega al paquete `com.codelabs.tv`.
- `handler.lambda_handler(event, context)` procesa la misma operación con tiempo acotado. Usa un directorio persistente en `/mnt/catalog`. Para pruebas locales acepta como tercer argumento `Storage(directorio_privado, directorio_publico)`. Devuelve `pending` si debe reanudarse y `complete` cuando concluye la invocación.

Solo se puede exponer el contenido de `public/`. El informe `liquid-verified.txt` identifica la lista inmutable `liquid-<segundos>.m3u`. Se necesita un servidor HTTPS autorizado para distribuir esos archivos por Internet. La ejecución local no inicia ese servicio.

## Herramientas históricas

`probe.py` mide señales aprobadas para la precarga histórica con criterios propios de calidad. Comparte la transferencia con `media_request.py`. `selection.generate()` exporta `CatalogSeed.kt` y `selection.txt` a `tools/catalog-audit/generated/` o al directorio indicado sin requerir un checkout del frontend.
