# Confirmación y entrega del catálogo diario

## Decisión

Francisco mantiene una sola validación diaria por raíz privada. El ejecutable local y el manejador de eventos comparten las reglas del [ADR 004](004-verified-catalog.md). La unidad que se confirma incluye el historial, la selección y la lista exacta que puede aplicar CodelabsTVFrontend. El televisor permanece fuera del proceso de medición.

## Ejecución y reanudación

El planificador externo debe invocar al manejador desde las 19:00 de Guayaquil. El campo opcional `time` indica la fecha y hora del evento en ISO 8601 con zona. Si se omite, se usa la hora de la invocación. Ante `pending`, el planificador debe volver a enviar el mismo evento. El ejecutable señala el trabajo pendiente mediante `EX_TEMPFAIL`. Un evento anterior a la hora de inicio o de una fecha ya cerrada puede completar una entrega pendiente sin volver a medir.

Cada ejecución adquiere un bloqueo exclusivo sobre `maintenance.lock` antes de leer la base. Se necesita un sistema de archivos POSIX persistente que comparta ese bloqueo y admita renombrados atómicos dentro de cada directorio. El manejador espera ese almacenamiento en `/mnt/catalog` y separa `private/` de `public/`. Una carpeta temporal por invocación perdería tanto el bloqueo común como la continuidad del historial. Las pruebas simulan el montaje con directorios locales. Siguen pendientes el suministro del montaje, las dependencias nativas de PyAV y curl, la programación y el servicio HTTPS.

En `cycles/<fecha>` se fijan los bytes originales de la fuente, la identidad del historial y la selección de partida, la versión propuesta y el orden aleatorio de las huellas. Un cambio de base impide reinterpretar mediciones ya guardadas. Cada lote de hasta 15 señales deja un registro por etapa, intento e índice. Los registros completos permiten reconstruir marcadores y restricciones sin repetir solicitudes. Los plazos de las pausas persisten entre invocaciones. Un lote interrumpido se vuelve a medir. La recuperación y las bajas se calculan para el catálogo entero.

Un único escritor ejecuta los lotes en serie. Cada proceso comparte los límites de 15 mediciones y tres transferencias por host, incluidas las redirecciones. La recuperación emplea hasta cinco trabajadores. El presupuesto usa un reloj monotónico y reserva cinco segundos para salir. Acota esperas de red, resolución DNS, adquisición de cupos y pausas. La decodificación nativa o una demora del sistema de archivos pueden superar ese margen. El último lote confirmado se conserva incluso si el proceso se interrumpe.

## Confirmación y continuidad

La primera ejecución admite `history.tsv` y `verified.txt` en la raíz. Después, `current` identifica un directorio privado en `versions/`. Un único reemplazo de esa referencia confirma todos los archivos, incluso si se retiene el informe anterior y solo avanza el historial. Las versiones incompletas quedan fuera de la referencia. Si aún no existe una selección aceptable, se guarda únicamente el historial. La conservación de versiones y diarios requiere capacidad de almacenamiento y una política operativa de retención.

Para cada alta se conserva la dirección íntegra y la línea de metadatos. Una huella retenida que ya no aparece en la fuente se recupera de la instantánea anterior. Si un informe heredado impide reconstruir la selección completa, se conserva ese informe hasta poder generar el par completo. Mientras se retiene el informe, cada versión privada guarda en `legacy.m3u` únicamente entradas observadas cuyas huellas figuran en la base heredada. Una ausencia distinta al día siguiente puede cubrirse con esas entradas sin congelar las altas. El histórico y las mediciones quedan privados.

## Contrato de distribución

Primero se escribe `liquid-<segundos>.m3u`, UTF-8 de hasta 16 MiB. Después se sustituye `liquid-verified.txt`, ASCII de hasta 2.000.000 bytes. La cabecera `LIQUIDTV1 <segundos> <cantidad>` exige enteros decimales positivos sin signo ni ceros iniciales. El tiempo cabe en un entero con signo de 64 bits y la cantidad está entre 1 y 40.000. Cada línea siguiente contiene una huella distinta de 43 caracteres base64url sin relleno, con dos bits finales de relleno en cero. Solo se admiten `AEIMQUYcgkosw048` en la última posición. El cálculo usa SHA-256 del identificador de guía, LF y la URL íntegra en UTF-8. Todas las huellas deben coincidir antes de agrupar alternativas por estación. Los casos compartidos están en `tools/catalog-audit/fixtures/contract/`.

La distribución se puede repetir tras un fallo sin volver a confirmar la fecha. El servicio HTTPS solo debe exponer los dos tipos de archivo finales del área pública y mantener disponibles las listas antiguas mientras un cliente pueda tener su informe. ADB comprueba los dos archivos aun con recibo vigente, repone los ausentes o distintos y entrega el informe al final. Los informes heredados sin lista asociada siguen disponibles para la entrega local.

Para revertir una publicación que Android ya aplicó, hay que publicar la selección anterior y su lista bajo una fecha superior. Reducir la fecha del informe dejaría a los clientes en la versión más reciente que ya habían aceptado.
