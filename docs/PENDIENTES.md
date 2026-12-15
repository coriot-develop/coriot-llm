# Pendientes
- Interfaz de escucha de los motores (opción A: IP del puente Docker; decidir en secciones 2-3)
- Quién accede a la API (solo esta máquina o LAN) y destino de las copias de seguridad
- Confirmar que Ollama usa GPU y no CPU (sección 2)
- Verificar requisitos de LM Studio como servicio (sección 2)
- Fuente externa concreta (sección 7)
- Revisar 11 paquetes sin actualizar y grub-pc-bin (autoremove) antes del cierre
- VRAM ocupada por el escritorio (~0,5 GB): decidir si importa
- Acceso por VPN (a futuro): requiere HTTPS en el proxy, regla de firewall para el rango de la VPN y confirmar que la VPN alcanza la workstation

## 2026-10-27 - Configuración de red (aplazada)
- La workstation se moverá de lugar; no se fija IP ni subred todavía.
- Pruebas: la API se abre solo a la IP del equipo de prueba (regla ufw), con la API escuchando en 0.0.0.0.
- Pendiente cuando la ubicación sea definitiva: consultar al administrador de red (subredes, otra zona, aislamiento Wi-Fi), reserva de IP fija y nombre DNS, regla de ufw para la subred correcta, quitar la regla del equipo de prueba, HTTPS (obligatorio con VPN o acceso externo).

## 2026-10-27 - Pendientes de modelos y motores
- Adaptador de LM Studio en la API con reasoning_effort none; listar modelos de ambos motores y elegir motor por el campo model.
- LM Studio mantiene su modelo cargado sin límite (ocupa ~7 GiB): decidir TTL (lms load --ttl) o descargar al terminar, para que Gemma quepa en Ollama.
- Probar imágenes (la API no las admite todavía).
- Evaluar con documentos reales del laboratorio cuando exista el RAG.

## 2026-11-03 - Pendientes de la semana (demo)
- Dejar gemma4:12b siempre cargada antes del ensayo: hoy Ollama la descarga tras ~5 min y la primera consulta tarda de 3 a 9 s.
- Instalar Open WebUI: revisar licencia, desactivar su RAG y búsqueda web, verificar el reenvío del usuario a la API, regla ufw y anotar el puerto en PUERTOS.md.
- Piloto de RAG: elegir 10–20 documentos no confidenciales; PostgreSQL + pgvector; modelo de embeddings (bge-m3 o qwen3-embedding, por probar).
- Ensayo de la demo con 5 preguntas: saludo, consulta documental, técnica, código y una sin respuesta en los documentos.

## 2026-11-03 - Otros pendientes técnicos
- Probar el streaming con LM Studio real y comprobar si informa los tokens usados.
- Medir CPU durante la inferencia.
- Probar un modelo pequeño (1–4B) para el perfil rapido que quepa junto a gemma.
- Resto de la sección 3: health checks periódicos y round-robin dentro de un perfil (el paso a otro modelo si uno falta ya lo hace el enrutador).

## 2026-11-03 - Pendientes de listas anteriores ya resueltos
- Adaptador de LM Studio con reasoning_effort none y elección de motor por el campo model: hecho en la v0.2.x.
- Modelo de LM Studio cargado sin límite: resuelto con el vigilante que lo descarga tras 300 s sin uso (v0.2.1).

## 2026-11-03 - Actualización
- RESUELTO: "Dejar gemma4:12b siempre cargada antes del ensayo". Se decidió cargarla bajo demanda (ver DECISIONES). Opcional para la demo: hacer una consulta de calentamiento un minuto antes de empezar.
- Nuevo: medir la primera respuesta tras reiniciar el equipo (criterio: menos de 15 s), dentro de la prueba de reinicio de la sección 9.

## 2026-11-04 - Pendientes de Open WebUI
- Regla de ufw para el puerto 3000 desde el portátil de pruebas y prueba desde allí.
- Ajustar CORS_ALLOW_ORIGIN (hoy '*') a la dirección de Open WebUI cuando la IP de la workstation sea definitiva.
- Comprobar en el panel de administración que las opciones quedaron aplicadas (Settings > Interface y Connections).
- Cuentas de los compañeros: crearlas desde el panel, dar visibilidad de los modelos a los usuarios y comprobar el reenvío del usuario a la API.
- El volumen compose_openwebui-data no es prioritario en las copias (el historial no se conserva), salvo las cuentas.
- Personalización ligera opcional (nombre, logo, favicon) permitida con 50 usuarios o menos; la identidad completa va en la web propia.

## 2026-11-04 - De la prueba general
- Decidir la espera máxima aceptable con el sistema ocupado (hoy, con 7 usuarios a la vez, ~33 s hasta el primer token sin RAG) y con eso el límite de la cola (sección 4).
- Probar OLLAMA_NUM_PARALLEL (cambio en el servicio de Ollama, medido y reversible) para ver si sube la velocidad total con varios usuarios y cuánta VRAM añade.
- Evaluar la calidad de ministral-3:8b junto a los demás con preguntas reales del laboratorio; decidir si se queda instalado.

## 2026-11-05 - Red definitiva
- IP fija para la workstation (hoy 192.168.88.248 por DHCP): la gestiona el administrador.
- Wifi del laboratorio sin VPN: comprobar la IP que recibe el portátil y añadir regla de ufw para 3000/8000 (hacerlo estando en el laboratorio).
- Más adelante: valorar limitar la regla de la VPN a los puertos 22, 3000 y 8000 (decisión del administrador).
- Ajustar CORS de Open WebUI cuando la IP sea fija.
- Si los compañeros usarán la VPN o la wifi del laboratorio: por confirmar.
- RESUELTO: acceso por VPN (antes "a futuro").

## RAG (al 2026-11-24)

El RAG funciona de punta a punta (al 24-nov): página de subida en /subir (API v0.6.0, con la mascota), propuesta de metadatos con gemma, cola de subidas, servicio de ingesta en Docker y chat coriot-documentos con citas. Falta, como obligatorio, la fase 9 (copias de seguridad automáticas de la base y de data/documentos, con una prueba de restauración) y la validación con un compañero, en espera de definir con el jefe las cuentas en Open WebUI y el acceso por VPN. Queda por decidir si los 9 documentos del piloto pasan de «kevin» al correo de Kevin. Al terminar, se actualizará el documento técnico general de Coriot_IA.

- Hecho (27-nov): búsqueda con contexto en las preguntas de seguimiento (API v0.7.0).
- Hecho (27-nov): título del documento en cada fragmento al calcular su vector.
- Opcional (RAG): filtro por documento o proyecto en la consulta.

## RAG (actualizado 27-nov-2026)
El RAG funciona de punta a punta (API v0.7.0). El 27-nov quedaron hechas la búsqueda con contexto, el título en los vectores y la limpieza de ingestas, que ahora también es automática a los 30 días. Siguen en pausa, a petición propia, los dos obligatorios: las copias de seguridad automáticas con prueba de restauración (fase 9) y la validación con un compañero (8.6, que espera las cuentas y el acceso por VPN). Falta además una decisión pequeña: pasar subido_por de los 9 documentos del piloto a mi correo.
- Opcional: filtro por documento o proyecto.
- Opcional: ampliar el conjunto de evaluación (~50 documentos, reevaluar bge-m3).
- Opcional: adaptar api/tools/probar_subida.py, que no es seguro con el servicio de ingesta en marcha.
- Opcional: OCR para documentos escaneados.
- Opcional: revisar las reglas de respuesta (casos 14, 20 y 23).
- Nota: corregir un título desde la página no recalcula sus vectores.


2026-11-30 — Para cerrar el soporte de imágenes faltan las pruebas con pytest específicas (contenido como lista de partes, rechazo de URL que no sean data:image, imágenes en el formato de Ollama y de LM Studio, auto elige vision y 400 en coriot-documentos), poner el número de versión 0.7.1 en el código, actualizar README y openapi.json, hacer el commit y borrar las copias .bak cuando todo esté guardado; también actualizar el comentario "visión sin probar" de config/modelos.yaml y, en el documento técnico, solo lo que cambió. El micrófono de Open WebUI quedará resuelto al poner HTTPS (con un certificado en que confíen los navegadores de cada equipo), y después habrá que revisar la conversión de voz a texto en modo offline. Conviene comprobar si Open WebUI borra los archivos adjuntos al borrar un chat. Opción a futuro aprobada por el usuario: permitir preguntar a coriot-documentos con una imagen en dos pasos, primero gemma describe la imagen y luego esa descripción se usa como pregunta para buscar en los documentos del laboratorio.

2026-12-01 — Quedó cerrado el soporte de imágenes (pruebas, versión 0.7.2, README, openapi.json y commit 872dab4), junto con el mensaje de sistema, las fuentes sin duplicar del RAG y los títulos automáticos de Open WebUI. Siguen pendientes: HTTPS (que además permitirá usar el micrófono de Open WebUI, y después revisar la voz a texto sin internet), la IP fija de la workstation (a cargo del administrador, preferiblemente con reserva DHCP de 192.168.88.248), comprobar si Open WebUI borra los adjuntos al borrar un chat, documentar la v0.7.0 en el documento técnico y, como opciones a futuro, preguntar a coriot-documentos con una imagen (gemma la describe y esa descripción se usa como búsqueda) y la generación de imágenes si alguna vez se necesita.

## Imágenes (2026-12-09)
La evaluación con imágenes está hecha (gemma4:12b es el modelo para imágenes) y coriot-documentos admite imágenes desde la v0.8.0 (v0.8.2 desplegada). Queda pendiente avisar a los compañeros de dos cosas: para preguntas sobre código, pegar el texto en lugar de una captura, y para preguntar a coriot-documentos con una foto sin texto, dar una pista en la pregunta. Como mejoras opcionales: ajustar el mensaje de sistema para que, ante fotos, diga lo que no puede identificar en lugar de adivinar (y repetir la evaluación con tools/evaluar_imagenes.py), y bajar la temperatura de las respuestas de coriot-documentos para que sean más estables, repitiendo antes la evaluación de las 27 preguntas.

## Archivos descargables (2026-12-10)
La herramienta de archivos de texto (API v0.9.0) está activa con gemma4:12b. Queda pendiente avisar a los compañeros de que pueden pedir archivos de texto para descargar, de que los enlaces caducan a las 48 horas y de que el navegador pedirá confirmar la descarga mientras no haya HTTPS, que suma así un motivo más a los que ya tenía (micrófono de Open WebUI). Cuando el administrador ponga la IP fija hay que actualizar ARCHIVOS_URL_BASE en compose/.env y reiniciar la API. Como mejoras opcionales, solo si los usuarios lo piden: devolver los archivos en un campo aparte para que la interfaz propia muestre una tarjeta con botón, y la opción intermedia para Word y Excel (gemma entrega el contenido estructurado y código fijo de la API arma el archivo).

## Archivos sueltos en la workstation (2026-12-10)
En /home/coriot-ia quedaron restos de la implementación de la API v0.9.0 que ya no hacen falta y se pueden borrar cuando se quiera: las carpetas v090_base, v090_entrega, v090_docs y v090_docs_nuevos, y los paquetes v090_entrega.tar.gz y v090_docs_nuevos.tar.gz. No se borra todavía el punto de restauración anterior al cambio (la etiqueta git v0.8.2 y la imagen Docker compose-api:v0.8.2): se conserva hasta comprobar que la herramienta de archivos funciona bien con los compañeros, y después se puede quitar la imagen con sudo docker image rm compose-api:v0.8.2 (la etiqueta de git puede quedarse).

**Actualización 2026-12-14 (tras la evaluación integral):** falta revisar el driver de NVIDIA (desajuste entre driver y librería; reiniciar de forma controlada y fijar la versión) y decidir las mejoras que salieron de la evaluación: avisar o rechazar las entradas que superan el contexto, reintentar la carga en LM Studio justo después de un reinicio, evitar que LM Studio y Ollama compitan por la VRAM, avisar de que los modelos no dan referencias verificables, reforzar el idioma de respuesta y los seguimientos del RAG, y revisar el caso A7 de archivos. Con el hardware actual el sistema atiende bien a 3-4 usuarios activos a la vez. Siguen pendientes: borrar las carpetas y tarballs `v090_*` sueltos en el home, actualizar Coriot_IA_v4.docx con la v0.9.0 y la evaluación, HTTPS, cuentas para compañeros, copias de seguridad (fase 9) e IP fija.

**Actualización 2026-12-14 (driver):** reinicio controlado con acceso físico, para arrancar con el kernel 7.0.0-44-generic y comprobar GPU, nvidia-smi, Ollama, LM Studio, contenedores y VPN (el 6.17 oem queda en "Advanced options" como respaldo, sin GPU). Después, sacar el kernel y NVIDIA de unattended-upgrades (lista negra) y actualizarlos solo a mano.

**Actualización 2026-12-14 (v0.9.1 desplegada):** de las mejoras de la evaluación faltan usar gemma también en LM Studio como respaldo (para no bajar al 62 % de calidad si cae Ollama) y probar si 3 peticiones a la vez rinden más que 2. Opcionales: ocultar los modelos de embeddings (qwen3-embedding, bge-m3) de la lista de Open WebUI, revisar los seguimientos del RAG (S8, N15) y el caso A7 de archivos. Sigue pendiente el reinicio controlado por el driver de NVIDIA.

**Actualización 2026-12-14 (respaldo con gemma hecho):** de las mejoras de la evaluación solo falta probar si 3 peticiones a la vez rinden más que 2. Opcionales: ocultar los modelos de embeddings de la lista de Open WebUI, revisar los seguimientos del RAG (S8, N15), el caso A7 de archivos y la visión de gemma en LM Studio. Sigue pendiente el reinicio controlado por el driver de NVIDIA.

**Actualización 2026-12-14 (mejoras de la evaluación terminadas):** quedan solo opcionales: ocultar los modelos de embeddings de la lista de Open WebUI, revisar los seguimientos del RAG (S8, N15), el caso A7 de archivos y la visión de gemma en LM Studio; medir la VRAM con 3 en paralelo cuando nvidia-smi vuelva a funcionar. Sigue pendiente el reinicio controlado por el driver de NVIDIA (tras reiniciar, comprobar también que Ollama arranca con OLLAMA_NUM_PARALLEL=3). Después: actualizar Coriot_IA_v4.docx con la v0.9.0, la v0.9.1 y la evaluación; HTTPS, cuentas para compañeros, copias de seguridad (fase 9) e IP fija.

**Actualización 2026-12-15 (opcionales de la evaluación cerrados, API v0.9.3):** seguimientos del RAG revisados (se queda K=10, límite conocido), archivos múltiples resueltos (v0.9.2), visión en LM Studio descartada con avisos claros (v0.9.3). Queda pendiente el reinicio controlado por el driver de NVIDIA (comprobar después nvidia-smi, la GPU de Ollama con OLLAMA_NUM_PARALLEL=3, LM Studio, contenedores y VPN, y medir la VRAM con 3 en paralelo). Después: actualizar Coriot_IA_v4.docx con la v0.9.0 a v0.9.3 y la evaluación; HTTPS, cuentas para compañeros, copias de seguridad (fase 9) e IP fija.
