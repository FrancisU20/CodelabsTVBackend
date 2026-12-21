# 007. Renovación del acceso familiar

## Decisión

El flujo existente arranca un proceso breve de firma antes de validar el catálogo diario. Reutiliza el clúster, la imagen por digest, la red, el registro de eventos y el horario. Otra definición de tarea separa el rol de firma del validador y evita montar EFS. Cambiar solo el rol de la tarea de validación exigiría al firmante permiso para montar el historial. El coste variable incluye el arranque de la tarea breve y las operaciones de almacenamiento.

El modo `verify` conserva el muestreo aislado. El modo `renew` emite únicamente autorizaciones. Si falla la renovación diaria se reintenta una vez, se procesa igualmente la lista y el flujo termina en error para que el fallo sea visible.

## Alta y renovación

El operador confirma la identidad de la TV por ADB, recoge `device.der` de la carpeta externa de com.codelabs.tv y comprueba que es una clave pública RSA de 2048 bits en SPKI. El administrador registra el DER en Base64 dentro del arreglo JSON privado `private/devices.json` del bucket existente mediante escritura condicional. La aplicación mantiene la clave privada en Android Keystore. El identificador es el resumen SHA-256 hexadecimal del DER.

El firmante obtiene la clave de CloudFront desde Parameter Store y restringe la política a HTTPS y a `/catalog/daily/*` durante 365 días. Usa RSA con SHA-256. Cada sobre contiene una clave AES de 256 bits protegida con RSA OAEP SHA-256 y MGF1 SHA-1 para Android Keystore, un nonce de 12 bytes y el JSON de autorización cifrado con AES-GCM y etiqueta de 16 bytes. El identificador ASCII del televisor se autentica como dato adicional. Los archivos se publican en `catalog/daily/renewals/<identificador>.bin`. Las escrituras condicionales impiden retroceder de fecha y evitan versiones repetidas en un día UTC.

En la primera activación ejecutar `renew`, recuperar el sobre correspondiente por el canal administrativo y entregarlo como `activation.bin` junto a `device.der`. La aplicación verifica la firma antes de aceptar el acceso y lo renueva automáticamente durante los últimos 30 días mediante la autorización vigente. Nunca se distribuyen la clave de firma ni credenciales de AWS. Los permisos temporales son transferibles si se extraen en claro de un dispositivo comprometido.

## Operación

Para retirar un dispositivo, excluir su clave del registro, esperar a que termine cualquier renovación en curso y retirar su sobre. El permiso ya emitido caduca al vencimiento. Una rotación del firmante afecta a todos los clientes y requiere distribuir la nueva clave pública de confianza. Si se borra la aplicación, cambia la clave o vence el último permiso sin conectividad, repetir el alta. Para revertir, restaurar el flujo anterior antes de retirar permisos. Los archivos del catálogo conservan su formato.
