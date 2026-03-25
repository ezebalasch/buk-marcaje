# Buk Marcaje — Automatización desde iPhone

Script intermediario que automatiza el marcaje de entrada/salida en Buk,
pensado para ser invocado desde un Atajo de iPhone.

---

## Deploy en Render (gratis)

1. Subí este proyecto a un repo privado en GitHub
2. En [render.com](https://render.com) → New → Web Service → conectá el repo
3. Render detecta el `render.yaml` automáticamente
4. Configurá las variables de entorno en el dashboard:

| Variable | Valor |
|----------|-------|
| `BUK_EMAIL` | tu email de Buk |
| `BUK_PASSWORD` | tu contraseña de Buk |
| `APP_SECRET` | una clave secreta que vos elijas (ej: `mi-clave-secreta-123`) |
| `JOB_ID` | `354` (ya está por defecto) |

5. Deploy → copiá la URL pública (ej: `https://buk-marcaje.onrender.com`)

---

## Deploy en Railway

1. Subí el proyecto a GitHub
2. En [railway.app](https://railway.app) → New Project → Deploy from GitHub
3. Configurá las mismas variables de entorno
4. Railway detecta el `Procfile` automáticamente

---

## Probar que funciona

```bash
# Entrada
curl "https://TU-URL.onrender.com/marcar?sentido=ENTRADA&secret=TU-SECRET"

# Salida
curl "https://TU-URL.onrender.com/marcar?sentido=SALIDA&secret=TU-SECRET"
```

Respuesta exitosa:
```json
{"ok": true, "sentido": "ENTRADA", "status": 200}
```

---

## Atajo de iPhone — Configuración

Creá **dos atajos** en la app Atajos:

### Atajo "Marcar Entrada"
1. Abrí Atajos → `+` → Agregar acción
2. Buscá **"Obtener contenido de URL"**
3. Configurá:
   - **URL**: `https://TU-URL.onrender.com/marcar?sentido=ENTRADA&secret=TU-SECRET`
   - **Método**: GET
4. Agregá acción **"Mostrar resultado"** (para ver la respuesta)
5. Nombrá el atajo "Marcar Entrada"

### Atajo "Marcar Salida"
Igual pero con `sentido=SALIDA`

### Agregar al widget de pantalla de inicio
- Mantené presionada la pantalla de inicio → `+` → Atajos
- Elegí el widget de 1 o 2 atajos
- Asigná "Marcar Entrada" y "Marcar Salida"

---

## Nota sobre Render Free Tier

El plan gratuito de Render "duerme" el servicio tras 15 min de inactividad.
La primera llamada puede tardar ~30 segundos en despertar.

**Solución**: Usá [UptimeRobot](https://uptimerobot.com) (gratis) para hacer
ping a `https://TU-URL.onrender.com/health` cada 10 minutos y mantenerlo activo.

---

## Seguridad

- Nunca compartas la URL con el secret
- El `APP_SECRET` actúa como contraseña del endpoint
- Usá siempre HTTPS (Render y Railway lo proveen automáticamente)
