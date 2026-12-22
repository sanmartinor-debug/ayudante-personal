# Ayudante personal

Aplicación web en español con cuentas individuales, historial de chats privado por cuenta, búsquedas web, operaciones y ecuaciones básicas, lectura de texto en PDF y recuperación de contraseña por correo.

La respuesta web es un único fragmento breve elegido de los resultados más relevantes. **No usa IA generativa**, por lo que no combina varias fuentes ni redacta una síntesis nueva. Los PDF se procesan en memoria, no se guardan; los PDF escaneados requieren OCR y no se pueden leer todavía. Los mensajes y chats sí se guardan para cada cuenta.

## Ejecutar localmente en Windows

Requiere Python 3.10 o posterior y conexión a Internet.

```powershell
py -m venv .venv
Copy-Item .env.example .env
.\.venv\Scripts\python.exe -c "import secrets; print(secrets.token_hex(32))"
```

Copia el valor generado y reemplaza `SECRET_KEY` en `.env`. Luego:

```powershell
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m flask --app app db upgrade
.\.venv\Scripts\python.exe app.py
```

Abre http://127.0.0.1:5000. Para detener el servidor, presiona `Ctrl+C`.

`127.0.0.1` solo es accesible desde esta computadora. En local, las cuentas se activan automáticamente, así puedes empezar sin configurar correo. Para recuperar una contraseña en local necesitas configurar SMTP con STARTTLS (normalmente puerto `587`) y `MAIL_FROM`. En producción, SMTP sí es obligatorio para verificar correos y recuperar contraseñas. Mantén `.env` fuera del control de versiones; nunca publiques sus claves.

## Administrar cuentas

1. Crea tu propia cuenta con tu correo y una contraseña larga (mínimo 12 caracteres). No uses `ADMIN` como contraseña.
2. Desde PowerShell, habilita el rol de administrador con tu propio correo:

   ```powershell
   .\.venv\Scripts\python.exe -m flask --app app promote-admin tu-correo@gmail.com
   ```

3. Inicia sesión normalmente. Verás el enlace **Administración**, que muestra correos, estado, fecha de alta y cantidad de chats. No muestra contraseñas ni el contenido de los chats.

Para hacerlo en Render, primero crea la cuenta y confirma el correo; luego ejecuta `flask --app app promote-admin tu-correo@gmail.com` desde la consola privada del servicio. No hay una contraseña administradora predeterminada. El rol se concede solo con ese comando local o de servidor.

En local, si aparece un error de formulario, sigue la indicación debajo del campo: el correo debe tener formato válido, la contraseña debe tener entre 12 y 128 caracteres y ambas contraseñas deben coincidir. Si `python` no se reconoce, usa los comandos con `.\.venv\Scripts\python.exe` que aparecen arriba.

## Hacerla pública desde cualquier dispositivo

El registro está abierto: cualquier persona que visite la URL podrá crear una cuenta con un correo confirmado. No hace falta una lista de invitaciones.

1. Sube este proyecto a un repositorio tuyo en GitHub. Puede ser privado; Render necesitará permiso para leerlo.
2. En Render, crea un **Blueprint** y conecta ese repositorio. Render leerá el archivo `render.yaml`, que configura un servicio web público, PostgreSQL privado, migraciones y HTTPS.
3. Antes de confirmar la creación, revisa los planes y costos que muestra Render para el servicio y la base de datos; pueden tener costo.
4. Cuando Render lo solicite, configura `SMTP_HOST`, `SMTP_USERNAME`, `SMTP_PASSWORD` y `MAIL_FROM` con un proveedor de correo que admita STARTTLS. No pongas esas claves en el código ni en GitHub.
5. Espera el despliegue. Render asignará una dirección HTTPS pública `*.onrender.com`; cualquiera podrá abrirla desde otro dispositivo y crear su propia cuenta. Prueba que `/healthz` responda `{"status":"ok"}` y luego registra una cuenta.

Para cambios futuros, Render redeployará los commits del repositorio. La app fuerza cookies seguras y HTTPS en producción. No uses el servidor integrado `python app.py` para publicar. La limitación de intentos está en memoria para una instancia; antes de escalar a varias instancias configura un almacén compartido (`RATELIMIT_STORAGE_URI`, por ejemplo Redis).

La aplicación todavía no está desplegada: hace falta conectar el repositorio y configurar el correo desde tu cuenta de Render. No compartas aquí contraseñas ni claves SMTP.

## Privacidad y límites

- Las contraseñas se guardan con hash; nunca se almacenan en texto legible.
- Cada operación de chat filtra por la cuenta autenticada y cada formulario protege contra CSRF.
- El correo se confirma mediante un enlace de un solo uso válido durante 24 horas. Las solicitudes de recuperación usan otro enlace de un solo uso, válido durante 30 minutos.
- Sin SMTP configurado no se enviarán enlaces para activar cuentas ni cambiar contraseñas.
- El contenido extraído de un PDF no se conserva; solo se guarda la pregunta y la respuesta en el historial de ese usuario.
- Para cuentas en Internet, configura HTTPS, una clave secreta fuerte, PostgreSQL, correo saliente y copias de seguridad privadas. No prometas privacidad absoluta: protege también las credenciales de alojamiento y base de datos.
- El historial vive en la base de datos de la app. Cada usuario puede eliminar sus chats desde la interfaz.
