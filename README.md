# CodelabsTVBackend

Motor de validación de señales de Codelabs TV. El código Python está en `tools/catalog-audit/`. La aplicación se desarrolla por separado en CodelabsTVFrontend. Este repositorio contiene el validador local que se usará en la futura migración a Lambda. No hay recursos de AWS ni programación activa.

## Pruebas locales

Desde la raíz, con Python 3.13 o 3.14, ejecuta las pruebas sin conectarte a las señales ni al televisor.

```sh
python3 -m venv .venv
.venv/bin/python -m pip install -r tools/catalog-audit/requirements.txt
.venv/bin/python -m unittest discover -s tools/catalog-audit
```

## Operación

El [ADR 004](docs/adr/004-verified-catalog.md) describe la validación diaria a las 19:00 de Ecuador continental. La función `periodic.validate()` ejecuta una comprobación manual con acceso a Internet. El horario automático se comprueba en `periodic.update()` al recibir una invocación externa. La validación de medios necesita `/usr/bin/curl`, el directorio de trabajo privado con permisos de escritura y el historial del ciclo anterior.

La entrega opcional por ADB utiliza `com.codelabs.tv` y el contrato `LIQUIDTV1`. El recibo se vincula al paquete, al dispositivo y a la versión de la selección. Los archivos de estado y las mediciones permanecen fuera de Git.

La exportación histórica `selection.generate()` guarda `CatalogSeed.kt` y `selection.txt` en `tools/catalog-audit/generated/` o en el directorio indicado explícitamente. No requiere un checkout del frontend.
