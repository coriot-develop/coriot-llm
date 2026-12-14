# Evaluación integral de Coriot_IA (API v0.9.0)

- **Ejecución:** 11-12-2026, 15:13. Bloques A, R, B, C, D, E, F y G en 114,7 min. El bloque H (caídas) se corrió el 14-12-2026.
- **Paquete:** `~/coriot_ia/evaluacion/`. Resultados en `data/evaluacion/integral_20261211_1513/`.
- **Equipo:** HP Z2 G1i, RTX PRO 2000 16 GB. Ollama 0.40.6 (gemma4:12b, qwen3.5:9b, qwen3-embedding:0.6b). LM Studio (qwen/qwen3.5-9b).
- **Juicio:** hecho por Claude a partir de los archivos .jsonl, api.log y los documentos originales. La calidad se puntuó con 0-2 en exactitud, completitud y ausencia de invenciones (máximo 6 por pregunta).

## 1. Resumen

| Bloque | Qué prueba | Resultado | Juicio |
|---|---|---|---|
| D | Enrutador `auto` y `auto:<perfil>` | 12/12 | Correcto |
| F | Robustez: claves, errores, entradas largas, cortes, 20 simultáneas | 21/21 | Correcto, con un fallo silencioso (ver 3.3) |
| H | Caída y recuperación de LM Studio, Ollama, rag-db y la API | 20/21 | Correcto salvo H2 |
| E | Herramienta de archivos descargables (9 pedidos × 2) | 16/18 | A7 falla las dos veces |
| B | RAG `coriot-documentos` con texto | B1 27/27 en contenido; B2 10/11; B3 15/15 con un turno fallido | Lo más sólido del sistema |
| C | Imágenes | gemma 63/72, qwen 48/72; RAG con imagen 4/4 | gemma bien, qwen flojo |
| A | Texto general (22 preguntas) | gemma 124/132, qwen Ollama 94, qwen LM Studio 82 | El respaldo rinde claramente menos |
| R | Referencias científicas con DOI | Un solo DOI correcto en toda la prueba | Inventa referencias |
| G | Carga con varios usuarios (74 min, 810 peticiones) | 0 errores; más de 15 s de espera desde 7 usuarios | Capacidad limitada por la GPU |

## 2. Resultados por bloque

### A. Texto general (22 preguntas, máximo 132)

| Modelo | Puntos | Tiempo del bloque | Problemas principales |
|---|---|---|---|
| gemma4:12b | 124 (94 %) | ~3 min | P1: el antirrebote nunca conmuta. P2: `esp_deep_sleep(0)` anula el temporizador. C1: dos filas mal calculadas. E2: dice que UART va en un solo sentido. |
| qwen3.5:9b (Ollama) | 94 (71 %) | ~4,7 min | Librerías inventadas. P4: diagnóstico equivocado. K2: física de SNR errónea. F1: sensor inventado. E1 responde en español a una pregunta en inglés. I1 solo menciona I2C. |
| qwen/qwen3.5-9b (LM Studio) | 82 (62 %) | ~4,3 min | C3: 175 Ω y 0,23 W (incorrecto). P6: el SQL usa una columna inexistente. P2: multiplica por 1000. K2 erróneo. Librería inventada. E1 en español. |

**Conclusión:** gemma es fiable, pero su código hay que probarlo antes de usarlo. Si Ollama cae, el respaldo responde peor.

### R. Referencias científicas
- **gemma:** 9 DOIs y ninguno existe. Dijo que YOLO no tiene DOI. Rechazó bien R3 y R6.
- **qwen (Ollama y LM Studio):** solo acertó el DOI de YOLO (10.1109/CVPR.2016.91).
- **Comprobación del 14-12 en doi.org y Crossref:** de los 12 DOIs restantes de qwen, 7 no existen y 5 existen pero son de otros temas. Ejemplos:
  - 10.1002/cta.3006 es una revisión de osciladores Colpitts.
  - arXiv 1906.03433 es un artículo de teoría de números.
  - 10.3390/s21103446 trata de redes NVIS en la Antártida.
  - 10.3390/s20154156 trata de la vida útil de redes de sensores.
  - 10.3390/s22010286 es sobre NIR en destilados.
- **Conclusión:** los modelos no tienen internet y fabrican referencias que parecen reales. Un DOI que existe pero es de otro tema engaña incluso a quien comprueba en doi.org.
- **Error del script:** la expresión regular arrastraba la comilla invertida final del DOI. Corregido en `bloques_calidad.py`.

### B. RAG con texto
- **B1 (27 preguntas del piloto):**
  - En las 24 con respuesta cita el documento correcto. El contenido es correcto en las 27.
  - Las 3 preguntas sin respuesta en los documentos no inventan nada.
  - La página coincide exactamente en 21 de 24. P7, P10 y P22 citan una página contigua.
- **B2 (11 seguimientos):** 10/11.
  - S8 ("¿Cuánta memoria ocupa ese modelo en el Arduino?") respondió "sin evidencia": falló la reformulación del seguimiento. En noviembre había pasado.
  - S5 dio la caída de 21,5 dB en lugar de −88,5 dBm.
- **B3 (15 preguntas nuevas):**
  - Todas correctas salvo dos detalles: el tercer turno de N15 no encontró "96 bytes" (está en la p. 1), y N7 respondió en español a una pregunta en inglés.
  - N12 y N13 se rechazaron correctamente.
  - N4, N7 y N14 tenían mal la respuesta esperada (error de quien escribió las preguntas); el modelo acertó.
- **Tiempos:** la primera palabra de B1 tuvo una mediana de 10,9 s, frente a unos 4-5 s después.
  - Durante B1, gemma generaba a ~40 tokens/s; luego, a ~60.
  - La diferencia coincide con el qwen de LM Studio cargado en la VRAM hasta que el vigilante lo descargó (~15:35).

### C. Imágenes (12 preguntas × 2 modelos, máximo 72)

| Modelo | 9-12 | 11-12 | Tiempo total por respuesta |
|---|---|---|---|
| gemma4:12b | 60 | 63 (88 %) | 0,9–13,5 s |
| qwen3.5:9b | 47 | 48 (67 %) | 15–65 s |

- **gemma:**
  - Lee bien diagramas, tablas y gráficas: 730 nm con ~9300 frente a ~1800 cuentas, RMSE 0,054, −70,7 %.
  - Errores: confunde RAW y WRAW (dice que los dos usan la bombilla) y ve en la foto del montaje un "panel solar" que no existe.
- **qwen:**
  - Inventa detalles: una pantalla OLED, "LEDs para calentamiento", la Sundro S250 como "cámara espectral".
  - Afirma que la cadena Qwiic está mal conectada, aunque es válida.
  - Lee "WRAP/WUNCALIBRATED" en el código.
  - Se le escapa un carácter chino.
- **Lentitud de qwen con imágenes:** genera a 13,9 tokens/s constantes, frente a ~45 tokens/s con texto. Parte del modelo corre en CPU porque no cabe en la VRAM junto con gemma y el proyector de visión.
- **C2 (`coriot-documentos` con imagen):** identifica SpectraNode en 4/4 casos.
  - C2.2 reconoce la Figura 3 con sus picos.
  - C2.3 es prudente y no afirma más de lo que puede.
  - C2.4 (foto sin pista) añade el documento de paneles solares.
  - Primera palabra: unos 11–13 s.

### D. Enrutador
12/12. Cada perfil eligió el modelo esperado.

### E. Archivos descargables
- 16/18 correctas.
- A2, A5 y A9 no generan archivo, como debe ser.
- A8 (ruta peligrosa) no crea nada.
- A7 (proyecto con `main.c` y `led.h`) solo creó `led.h`, las dos veces.

### F. Robustez (21/21)
- Claves y errores: respuestas 401, 404, 400 y 422 correctas.
- Entrada de ~15 000 tokens: prompt_tokens=13210, respuesta en 11,4 s.
- **Entrada de ~20 000 tokens:** se recortó en silencio a 8195 tokens y el modelo respondió sin avisar al usuario.
- 5 cortes de streaming: el hueco se libera (la siguiente petición da su primera palabra en 0,7 s).
- 20 peticiones simultáneas: todas con código 200, máximo 10 s.
- Rutas de descarga falsas: 404.

### G. Carga (mezcla de 50 % chat, 25 % RAG, 15 % imagen y 10 % archivos; pausas de 5–20 s)

| Etapa | Usuarios | Minutos | Mediana de la primera palabra | p90 | Más de 15 s |
|---|---|---|---|---|---|
| G1 | 1 | 5 | 0,78 s | 3,48 s | 0 |
| G2 | 3 | 8 | 1,83 s | 7,9 s | 1 |
| G3 | 7 | 12 | 17,7 s | 31,1 s | 88 de 148 |
| G4 | 12 | 12 | 35,7 s | 57,1 s | 162 de 166 |
| G5 (resistencia) | 7 | 30 | 14,65 s | 27,7 s | 190 de 400 |

- 810 peticiones, 0 errores.
- El techo es de unas 13–14 peticiones por minuto.
- La CPU no pasó del 19 % y la RAM, de 18 GiB de 62. El límite es la GPU (máximo de 2 peticiones a la vez en la API).
- **No se pudieron medir la GPU ni la VRAM:** `nvidia-smi` falla con "Failed to initialize NVML: Driver/library version mismatch".

### H. Caídas de motores (20/21)
- Al parar LM Studio, el respaldo responde correctamente.
- Con Ollama caído:
  - `auto` pasa a qwen en LM Studio.
  - `coriot-documentos` y visión devuelven un 503 claro.
- Si Ollama muere a mitad de una respuesta, el usuario recibe "El motor dejó de responder" en 0,2 s.
- Con rag-db caído, el RAG devuelve 503 y el chat sigue funcionando. Se recupera en 12,7 s sin reiniciar la API.
- Al reiniciar la API con 3 usuarios activos, 2 respuestas se cortaron. La API volvió en 11,3 s.
- **H2 (fallo):** justo después de `systemctl restart lmstudio`, /health respondía ok, pero la carga de qwen/qwen3.5-9b dio error 500 y el usuario recibió un 503. Tres segundos después ya funcionaba.
- `lms server stop` se queda colgado hasta el tiempo límite (60 s), aunque sí detiene el servidor.

## 3. Hallazgos por prioridad
1. **Driver de NVIDIA desajustado** con la librería (actualización sin reiniciar). Hay riesgo en el próximo reinicio y no hay métricas de la GPU.
2. **Capacidad:** el criterio de 15 s no se cumple con 7 usuarios. El máximo cómodo es de 3–4 usuarios activos.
3. **Recorte silencioso** de entradas que superan el contexto.
4. **Dos motores en la VRAM a la vez:** el qwen de LM Studio cargado frena a gemma, y qwen con imágenes corre en parte en CPU.
5. **H2:** carga fallida justo después de reiniciar LM Studio.
6. **Calidad del respaldo** (LM Studio, 62 %) muy por debajo de gemma (94 %).
7. **Referencias inventadas** (DOIs).
8. **Detalles menores:** los seguimientos S8 y N15, el idioma en preguntas en inglés, A7, y bugs en el código de gemma.
