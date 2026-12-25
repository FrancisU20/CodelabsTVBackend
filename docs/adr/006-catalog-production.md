# 006. Ejecución diaria y entrega privada

## Decisión

El proceso mantiene el contrato del ADR 005. La duración variable de la comprobación de señales y el uso de archivos persistentes motivan ejecutar el lote en una tarea ARM64 de Fargate con un punto de acceso EFS cifrado. La cuenta codelabs-tv-prod aloja el servicio en us-east-1. EventBridge Scheduler envía la hora prevista a Step Functions a las 20:00 de America/Guayaquil. La máquina espera la terminación de la tarea y admite un reintento. Los puntos de control permiten reanudar el día.

La tarea usa una IP pública temporal sin puertos de entrada. Depende de la subred configurada y su zona de disponibilidad. La medida de conectividad corresponde a esa región. Los registros operativos se conservan 14 días. El presupuesto mensual de USD 3 avisa cuando el coste real pasa del 80 % o la previsión supera el límite, y permite que el proceso continúe.

Tres alarmas vigilan el proceso: una avisa si una ejecución falla o agota su tiempo, otra si pasan 25 horas sin que el horario inicie ninguna y la tercera si la lista publicada tiene dos días o más. Esta última cubre la lista retenida por el ADR 004, que termina sin error. Se basa en la métrica `StaleCatalog` que el proceso escribe en su registro y se repite cada día mientras siga retenida. Las ejecuciones manuales no cuentan para la segunda. Las alarmas y el presupuesto llegan por correo con la plantilla de Codelabs desde `alerts@codelabsecuador.com`. Si SES no puede enviar, el aviso sale por un tema SNS con texto simple. CodelabsTvIdentity declara el dominio de envío y sus registros DKIM se publican en la zona DNS de la cuenta de la web.

## Publicación y acceso

S3 recibe primero la lista inmutable y luego el informe mediante escritura condicional. El lector obtiene `/catalog/daily/liquid-verified.txt` y la lista de la misma versión en ese prefijo. CloudFront exige HTTPS y firma válida, con acceso privado al origen. La distribución se identifica en las salidas de CodelabsTvCatalog. El emisor de enlaces temporales para Android queda separado. La clave privada permanece en Parameter Store como SecureString y nunca se incluye en la aplicación.

Para comprobar el servicio, iniciar la máquina DailyArn con el modo `verify` y el campo `time` en ISO 8601 UTC actual. Usa 30 señales y directorios independientes en EFS y S3 bajo `verify`. Comprobar en CloudWatch el evento `complete`, el rechazo de acceso anónimo y la coincidencia entre informe y lista mediante enlaces firmados. Repetir la entrada debe conservar la versión.

## Entrega y recuperación

Un administrador provisiona CodelabsTvIdentity por SSO con la plantilla identity.yaml. La confianza OIDC comprueba el sujeto con los identificadores inmutables de la cuenta de GitHub y del repositorio y la referencia master. Actions verifica la revisión vigente antes de obtener credenciales, sintetiza las pilas y publica una imagen inmutable en ECR. CodelabsTvCatalog recibe su digest. Las ramas de desarrollo y las solicitudes de integración solo ejecutan pruebas.

Para repetir un día a mano, iniciar en Step Functions la máquina `codelabs-tv-daily` con la hora prevista de ese día, no con la actual. Una hora anterior a las 20:00 de Ecuador termina en `invalid_schedule`. Si hubo una ejecución fallida, Nueva ejecución ya conserva esa entrada. Hacerlo antes de la siguiente ejecución diaria.

```json
{"mode": "daily", "time": "2026-12-25T20:00:00-05:00"}
```

Si se interrumpe la primera creación de claves, comprobar en Parameter Store si existe únicamente `/codelabs/tv/signing/private`. En ese caso, un administrador en la cuenta de producción recupera la pública sin sustituir la privada. Ejecutar en Bash sin trazas dentro de un proceso dedicado y reintentar el flujo de master.

```sh
set -euo pipefail
export AWS_PROFILE=codelabs-tv-prod AWS_REGION=us-east-1
test "$(aws sts get-caller-identity --query Account --output text)" = 042906007584
umask 077
scratch=$(mktemp -d)
trap 'rm -f "$scratch/public.pem" && rmdir "$scratch"' EXIT
aws ssm get-parameter --name /codelabs/tv/signing/private --with-decryption --query Parameter.Value --output text |
    openssl pkey -pubout > "$scratch/public.pem"
aws ssm put-parameter --name /codelabs/tv/signing/public --type String --no-overwrite --value "file://$scratch/public.pem"
```

Ante una actualización fallida, revisar los eventos de CloudFormation. Para volver a una revisión estable, integrar su reversión por el mismo flujo de ramas. Conservar EFS y S3. Si se necesita retirar una lista ya distribuida, publicar una versión posterior con el contenido correcto.
