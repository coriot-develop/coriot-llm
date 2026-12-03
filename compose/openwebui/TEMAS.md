# Temas visuales de Coriot IA (Open WebUI)

Cada carpeta dentro de `temas/` es un tema completo, con estos archivos y estos nombres exactos:

| Archivo | Dónde se ve |
|---|---|
| favicon.png | Barra lateral, avatar de los modelos, ícono general (512×512) |
| favicon.ico, favicon.svg, favicon-96x96.png | Pestaña del navegador |
| apple-touch-icon.png | Acceso directo en iPhone/iPad (180×180) |
| logo.png | Logo general (512×512) |
| splash.png, splash-dark.png | Pantalla de carga (tema claro y oscuro) |
| web-app-manifest-192x192.png, web-app-manifest-512x512.png, site.webmanifest | Instalar la página como aplicación |
| custom.css | Colores (solo hay que tocar el bloque PALETA) |

## Cambiar de tema (por ejemplo, para Navidad)

1. En `~/coriot_ia/compose/.env`, cambiar la línea `TEMA=estandar` por `TEMA=navidad`.
2. Reiniciar solo Open WebUI:

   ```bash
   cd ~/coriot_ia/compose && sudo docker compose up -d openwebui api
   ```

3. En el navegador, recargar con Ctrl+F5 (el navegador guarda los íconos en caché).

## Cambiar imágenes o colores dentro del mismo tema

Si se reemplaza un archivo de un tema que ya está en uso, el contenedor sigue viendo el archivo viejo hasta que se recrea:

```bash
cd ~/coriot_ia/compose && sudo docker compose up -d --force-recreate openwebui
```

Después, Ctrl+F5 en el navegador. El ícono de la pestaña es lo que más tarda en refrescarse: si no cambia, cerrar la pestaña y abrirla de nuevo.

## Temas disponibles

- `estandar`: la mascota de siempre.
- `navidad`: mascota con gorro y bufanda.
- `halloween`: mascota con sombrero de bruja y capa.

En `navidad` y `halloween` solo cambian los 7 archivos de la mascota (favicon.png, favicon.ico, favicon.svg, favicon-96x96.png, logo.png, splash.png, splash-dark.png). Los otros 5 (custom.css, site.webmanifest, apple-touch-icon.png y los dos web-app-manifest) son enlaces a los de `estandar`: un cambio de colores en `estandar/custom.css` lo toman todos los temas.

## Crear un tema nuevo

1. Copiar un tema de temporada conservando los enlaces: `cp -a temas/navidad temas/nuevo`
2. Reemplazar solo los 7 archivos de la mascota (mismo nombre y mismo tamaño).
3. Activarlo con `TEMA=nuevo` en `compose/.env`.

Si a un tema le falta un archivo, Docker no arranca Open WebUI: todos los temas deben tener los 12 archivos (reales o enlaces).

## Nombre y sufijo

El nombre "Coriot IA" se define con `WEBUI_NAME` en `secrets/openwebui.env`. El sufijo "(Open WebUI)" lo quita el `Dockerfile` de esta carpeta; eso no cambia con los temas. Al actualizar la versión de Open WebUI hay que revisar que el Dockerfile siga funcionando (falla a propósito si no encuentra la línea).

## Tipografías

Las fuentes oficiales (Inter, Museo Moderno y Space Mono, licencia OFL) están en `openwebui/fuentes/`, montada en `/static/fuentes/`. No cambian con los temas: todos los `custom.css` las usan con los nombres "Coriot Inter", "Coriot Museo" y "Coriot Mono".

## Mascota de la página de subida (/subir)

La API entrega la mascota del libro según la misma variable `TEMA` (el Compose se la pasa con `TEMA: ${TEMA:-estandar}`). Las imágenes están en `~/coriot_ia/api/app/mascotas/<tema>.png` (256×256, fondo transparente, sin sombra). Si un tema no tiene imagen, se usa `estandar.png`. Las mascotas van dentro de la imagen de Docker de la API: para añadir o reemplazar una hay que reconstruirla (`sudo docker compose up -d --build api`) y guardar el cambio en git. Para cambiar entre las que ya existen basta con el comando de cambio de tema.
