# Selección diaria de señales de Codelabs TV

## Decisión

Francisco mantiene una única fuente activa, la lista en español de IPTV-org. El barrido se realiza fuera del televisor para evitar competir con la reproducción. El horario previsto es diario a las 20:00 en `America/Guayaquil`. IPTV-org regenera su lista de forma automática cerca de las 07:15 y las 19:20 de esa zona, por lo que validar a las 20:00 toma la versión de la noche. El punto de entrada periódico admite una ejecución desde esa hora hasta el cierre del día y comprueba la fecha del último ciclo completo. Un programador externo debe invocarlo a la hora prevista. El código no instala un agente ni crea recursos en la nube.

## Comprobación de una señal

La validación admite 15 canales simultáneos y conserva el límite de tres transferencias por dominio. La misma consulta del directo que permite extraer audio y video genera el marcador inicial a partir de la secuencia y la cantidad de segmentos. La verificación final exige que aumente el número del último segmento. Si falta la primera referencia, toma otra y vuelve a comprobar el avance antes de aceptar la señal. Se vuelven a comprobar las altas y se reintentan los errores transitorios por lotes con pausas de 5, 15 y 30 segundos. Cada ciclo consulta también los canales ocultos que siguen en la fuente.

Cuando más del 10 % de las huellas de la selección anterior sigue sin comprobarse tras los reintentos, se realiza una única pasada final con un máximo de cinco validaciones simultáneas. Solo se incluyen señales anteriores aún presentes en la fuente, sin comprobación válida y sin indicios de restricción de acceso durante el ciclo. Se requieren audio, video y un nuevo avance del directo. Esta pasada utiliza el historial de ese mismo entorno y precede al cálculo de bajas. Los intentos adicionales no suman días fallidos.

La disponibilidad se observa desde la red que ejecuta el validador. Un 403 o 451 puede deberse a una restricción de acceso. Se conserva una señal previamente seleccionada y se vuelve a comprobar en el siguiente barrido local. Una señal nueva requiere audio, video y avance antes de entrar en la selección. El validador mantiene las reglas de transporte y acceso a contenidos. Una entrada con bytes que no son UTF-8 o un error inesperado al medirla solo descarta esa señal.

## Continuidad de la selección

El historial privado `history.tsv` guarda fecha local, huella, racha de fallos y posibles bajas pendientes. La marca de acceso restringido interrumpe la racha. Una señal verificada vuelve a estar disponible y queda sin fallos pendientes. Una señal publicada con fallos se oculta al tercer día consecutivo, con un máximo de una falta por fecha. Las interrupciones de varios días rompen la racha. La ausencia en la fuente también cuenta como fallo. Si faltan huellas que deban conservarse, se recuperan sus entradas de la última lista publicada. Cuando la versión heredada carece de esas entradas, se mantiene el informe anterior.

Si el conjunto propuesto disminuye más de un 10 %, se mantiene el informe anterior y se registran las bajas pendientes. El siguiente día debe confirmar esas bajas. Se admiten a la vez bajas nuevas mientras no superen ese mismo 10 %, para que el recambio diario no congele la lista. Una selección vacía o una disminución superior al 50 % se rechazan incluso tras la confirmación. El [ADR 005](005-daily-publication.md) define la confirmación conjunta del historial, el informe y la lista, así como la reversión de una versión publicada.

## Contrato con el televisor

El archivo ASCII público conserva la cabecera LIQUIDTV1 con segundos Unix, cantidad y una línea por huella SHA-256 en base64url sin relleno. Cada huella se calcula sobre el identificador de guía, LF y la dirección íntegra de esa variante en UTF-8. La entrega local por ADB requiere un dispositivo autorizado y comprueba el contenido tras el renombrado. El historial queda fuera de esa entrega.

Codelabs TV solo acepta coincidencias de la lista original. Usa una selección empaquetada para el arranque y la primera transición desde el catálogo completo. Filtra antes de combinar variantes, mantiene la numeración y las claves de perfil y sustituye las estaciones en una transacción. Inicio, búsqueda, favoritos, categorías, control infantil y reproducción comparten esta selección. Android rechaza informes inválidos, anteriores o con caídas superiores al 50 %. La confianza en el remitente depende del acceso local y la autorización ADB o del origen HTTPS configurado en la aplicación.

## Límite entre repositorios

CodelabsTVBackend mantiene el validador, los informes y el historial. CodelabsTVFrontend consume el informe desde la aplicación `com.codelabs.tv`. El recibo local identifica el paquete y el dispositivo para evitar omitir una entrega por coincidencia de versión. El ADR 005 del frontend registra la decisión de separación y el cambio de identidad.
