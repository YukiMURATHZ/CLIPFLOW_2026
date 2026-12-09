# ClipFlow

Recortador local estilo Opus Clip: pega un link o sube un video, y obtén clips verticales 9:16 con subtítulos en español y título arriba. Todo se procesa en tu PC: sin cuentas, sin tokens, sin subir nada a la nube.

## Iniciar

Doble clic en **`start.bat`** o en el acceso directo **ClipFlow** del escritorio. Se abre automáticamente `http://127.0.0.1:8770`.

## Novedades Fase 1 (selección inteligente)

- **Pre-transcripción ligera**: antes de elegir momentos, ClipFlow puede transcribir el audio completo con Whisper `tiny` (configurable) para entender de qué se habla.
- **Puntuación semántica local**: con Ollama evalúa bloques con solapamiento y propone candidatos con `inicio`, `fin`, `puntuacion` y `motivo` (`gancho`, `remate`, `historia completa`, `opinion fuerte`, `momento gracioso`). Valida el JSON y reintenta si viene mal.
- **Combinación de señales**: mezcla puntuación semántica + volumen/heurística + actividad visual con pesos configurables.
- **Corte por frases/pausas**: ajusta inicio/fin a pausas naturales (>0.3 s) o fin de oración usando tiempos por palabra, respetando mínimo 60 s.
- **Configurable y seguro**: todo se activa/desactiva desde **Ajustes**. Si falta Whisper/Ollama o hay error, ClipFlow avisa y sigue con el método actual.

## Novedades Fase 3 (editor de clips)

- **Timeline en Mis clips**: al abrir un clip puedes mover inicio y fin con handles/rangos, ver waveform de audio y marcas de palabras clave de subtítulos. Límite de ampliación: **±30 s** sobre el fragmento original.
- **Atajos**: Espacio (play/pausa), flechas (±0.1 s), `[` fija inicio, `]` fija fin.
- **Ventana fuente guardada al crear clip**: al generar un clip (video o En vivo) se guarda una copia local del tramo ampliado ±30 s. En En vivo es obligatorio porque el buffer se borra. La ventana expira por defecto a los 7 días; al expirar, el editor muestra la fecha y limita la edición al rango del clip.
- **Editor de subtítulos**: lista editable por frases con tiempos. Al editar texto se conservan tiempos por palabra repartiendo proporcionalmente la duración de la frase. Permite dividir/unir frases y corregir nombres. Guardar regenera el `.srt`.
- **Vista previa rápida**: 540x960, sin portada, preset `veryfast`, CRF alto, antes del render final. Respetan la plantilla de subtítulos y el resto de ajustes Fase 4 (sin música/denoise/intro/outro).
- **Coordenadas de subtítulos**: los tiempos del editor y de la timeline están en segundos de la fuente; al regenerar el SRT/VIDEO se convierten a tiempo relativo del clip (la portada de 2 s se aplica al escribir). Si la ventana fuente caduca o no existe, el editor limita inicio/fin al rango actual del clip.
- **Re-render no destructivo**: genera MP4 con nuevos tiempos/subtítulos/título/gancho manteniendo reencuadre Fase 2. Progreso visible y cancelable. Renderiza a temporal y reemplaza con `os.replace`; en Windows reintenta si el archivo está en uso y avisa sin perder la versión buena. Conserva versión anterior y permite restaurar; guarda solo **2 versiones** (actual + anterior).
- **Re-transcripción inteligente**: si se amplía el rango, re-transcribe solo el tramo nuevo con ~1 s de solape, conserva palabras existentes y descarta duplicados en el empalme.
- **Portada 2 s**: timeline, SRT, subtítulos y re-transcripción respetan el desfase de la portada de 2 s.
- **Diagnóstico Fase 2**: `python -m clipflow.reframe_check ruta\video.mp4` imprime detector, caras por muestra, % con cara y fallback/razón. Si no detecta caras, muestra `fallback: true` con motivo `sin_caras_detectadas`; si faltan dependencias, degrada a centrado sin fallar.

### Ajustes Fase 3

- `enabled` (default `true`): activa/desactiva editor.
- `source_window_days` (default `7`): días para conservar ventana fuente ±30 s.
- `preview_enabled` (default `true`): habilita preview rápido.
- `auto_retranscribe_new_segments` (default `true`): re-transcribe solo tramos nuevos al ampliar.

## Novedades Fase 2 (reencuadre inteligente)

- **Detección de caras en CPU**: muestrea a ~5 fps (no todos los frames). Orden de detector: **MediaPipe → YuNet (cv2.FaceDetectorYN) → Haar → centrado**.
- **YuNet**: si falta el modelo ONNX, ClipFlow intenta descargarlo **una sola vez** a `data/models/` con mensaje claro. Si no puede, cae a Haar/centrado sin fallar.
- **Seguimiento suavizado**: media móvil por defecto, opción Kalman/EMA, con **zona muerta** para evitar temblor. En cambio de escena, el suavizado se reinicia para salto limpio.
- **Quién habla**: heurística primero (cara más grande/centrada + actividad de voz por ventanas). Movimiento de boca solo si hay landmarks (MediaPipe/YuNet); si no, se omite sin avisos molestos.
- **Crop dinámico eficiente**: un punto clave cada ~0.5 s con interpolación lineal en la expresión de FFmpeg; se reduce la cantidad de puntos si la expresión se hace muy larga.
- **Modo Streamer**: detecta/usa facecam guardada por canal, o permite dibujar el rectángulo una vez en Ajustes. Genera split vertical: facecam arriba, juego abajo.
- **Selector de encuadre**: Automático / Seguir cara / Streamer / Centrado.
- **Metadatos**: cada clip guarda `reframe_mode`, `detector_used`, `reframe_fallback` y `reframe_reason`.

### Ajustes de Fase 2

En **Ajustes** puedes configurar:

- Activar/desactivar Fase 2.
- Modo por defecto: Automático, Seguir cara, Streamer, Centrado.
- Detector preferido: Auto, MediaPipe, YuNet, Haar.
- FPS de muestreo, suavizado, zona muerta, prioridad de quien habla.
- Facecam por canal: cargar frame, dibujar rectángulo y guardar preset (reutilizable en En vivo/recortes).

Defaults sensatos: Fase 2 activa, modo `auto`, 5 fps, suavizado `moving_average`, ventana 9, zona muerta 8%, prioridad de habla activa.

### Dependencias opcionales Fase 2

Fase 2 funciona sin dependencias nuevas (cae a centrado con aviso). Para reencuadre inteligente se recomienda:

```bat
.venv\Scripts\python -m pip install opencv-python-headless
.venv\Scripts\python -m pip install mediapipe
```

- `opencv-python-headless`: recomendado; habilita YuNet/Haar y procesamiento de frames.
- `mediapipe`: opcional; mejora detección/landmarks cuando está disponible.

Si no están instaladas, ClipFlow no falla: muestra aviso y usa encuadre centrado.

### Ajustes de Fase 1

En la vista **Ajustes** puedes configurar:

- Activar/desactivar Fase 1 completa.
- Pre-transcripción ligera y modelo (`tiny` por defecto).
- Puntuación semántica con Ollama.
- Pesos de señales: semántica, volumen, visual (se normalizan automáticamente).
- Ajuste de corte por frases/pausas.

Los ajustes se guardan en `data/config.json`. Prioridad: **variables de entorno > config.json > valores por defecto**.

Variables de entorno opcionales:

```bat
set CLIPFLOW_PHASE1_ENABLED=true
set CLIPFLOW_PRETRANSCRIBE_ENABLED=true
set CLIPFLOW_PRETRANSCRIBE_MODEL=tiny
set CLIPFLOW_SEMANTIC_ENABLED=true
set CLIPFLOW_PHRASE_SNAP_ENABLED=true
set CLIPFLOW_WEIGHT_SEMANTIC=0.45
set CLIPFLOW_WEIGHT_VOLUME=0.30
set CLIPFLOW_WEIGHT_VISUAL=0.25
```

## Uso

### Clip video
1. Pega un link de YouTube, Twitch o Kick, o sube un MP4 local.
2. Ajusta duración (mínimo 60 s, por defecto 60-120 s), cantidad y encuadre (Automático/Seguir cara/Streamer/Centrado).
3. Pulsa **Hacer clips**. Verás el progreso y cada clip apareciendo en la vista, en "Últimos clips" y en "Mis clips" apenas termina.

### Modo Streamer
1. En Ajustes > Fase 2, indica la fuente/canal y pulsa **Cargar frame**.
2. Dibuja el rectángulo de la facecam y pulsa **Guardar facecam**.
3. El preset se guarda por canal/fuente y se reutiliza al usar modo Streamer o cuando En vivo genera clips para ese canal.

### En vivo
1. Pega la URL de un directo de Twitch, YouTube Live o Kick.
2. Pulsa **Iniciar**. El rectángulo muestra el stream en vivo.
3. El *hype meter* sube con el volumen y el chat (Twitch). Con **Recorte automático** activo se corta solo en los picos.
4. O usa **Clip ahora** (60/90/120 s) para guardar exactamente lo que acabas de ver. Puedes escribir un **título opcional** antes de cortar; si lo dejas vacío, ClipFlow lo genera automáticamente. Los recortes automáticos también duran más de 60 s más la portada.

### Mis clips
Vista previa 9:16 en un reproductor grande, búsqueda por título, filtros (video/en vivo), título, puntuación, descarga del MP4 y del `.srt`. Desde el reproductor grande puedes **editar el título y el gancho** y guardar los cambios. El botón **Eliminar** borra el clip de la biblioteca y del disco; pulsarlo dos veces confirma.

Para **enviar** un clip: pulsa **YouTube** o **TikTok**. ClipFlow copia el título con hashtags, abre la carpeta con el MP4 seleccionado y abre el estudio correspondiente; solo arrastras el video y pegas el texto. No hay subida automática ni tokens.

## Cómo funciona

- **yt-dlp** descarga solo el audio de baja calidad para medir los picos, y después baja únicamente los fragmentos elegidos.
- **Detección**: picos de volumen, movimiento/cambio de escena y separación entre momentos; el pico queda hacia el final del clip.
- **Fase 1 (opcional)**: pre-transcripción ligera con Whisper, puntuación semántica con Ollama, combinación de señales y ajuste de cortes a frases/pausas.
- **Whisper (faster-whisper)** transcribe los fragmentos elegidos, en español y en tu equipo, con tiempos por palabra.
- **Ollama** (modelo local) escribe títulos, hooks y puntuación.
- **FFmpeg** crea 2 s de portada, deja el título fijo arriba y quema subtítulos karaoke palabra por palabra en 1080x1920.
- **Streamlink** graba el directo en un buffer rodante de ~4 minutos para el modo en vivo.

## Requisitos

- Python 3.10+ con el venv en `.venv` (ya creado).
- FFmpeg en `PATH`.
- Node.js (recomendado): YouTube lo usa para resolver el reproductor.
- Ollama con `llama3.2:3b` para mejores títulos y puntuación semántica (`ollama pull llama3.2:3b`). Si no está activo, ClipFlow sigue funcionando con el método heurístico.
- Opcional Fase 2: `opencv-python-headless` y/o `mediapipe` para reencuadre inteligente. Si faltan, ClipFlow usa encuadre centrado.

## Notas

- El primer arranque de Whisper descarga el modelo (solo una vez).
- Si YouTube pide verificación, cierra ClipFlow, inicia sesión en tu navegador y define `CLIPFLOW_COOKIES_BROWSER=chrome` (o `edge`/`firefox`) antes de abrirlo.
- Los clips, la biblioteca y la configuración local se guardan en `data/` (ignorada por git).
- Puedes cambiar modelos por variables de entorno: `CLIPFLOW_WHISPER_MODEL=small`, `CLIPFLOW_OLLAMA_MODEL=llama3.2:3b`.

## Fase 4 - Acabado visual y audio

Fase 4 agrega acabado opcional al render final, sin romper Clip video, En vivo, Mis clips, reencuadre ni editor.

### Que incluye
- **Plantillas de subtitulos**: 3 predefinidas no borrables (Minimal, Impacto, Karaoke) y plantillas propias guardadas en `data/templates.json`.
- **Personalizacion**: fuente, tamano, color, borde, sombra, posicion, animacion, mayusculas, keywords y emojis contextuales (reglas locales/fallback seguro).
- **Kit de marca**: logo PNG, posicion/tamano/opacidad, color de marca, intro/outro MP4 opcionales normalizados a 1080x1920/fps/audio.
- **Zoom dinamico leve**: 5-10% configurable, suave, maximo 0.25s y limitado por clip. Se aplica reduciendo la ventana de crop del reencuadre Fase 2 y escalando una sola vez a 1080x1920.
- **Audio**: orden exacto `denoise -> recorte de silencios -> mezcla musica (ducking) -> loudnorm`. El denoise se aplica en un input temporal ANTES de `silencedetect` (si falta modelo/filtro se omite con aviso); el recorte corta A/V con la misma tabla y remapea subtitulos/zoom/barra. La medicion de loudnorm (2 pasadas) se hace sobre el audio ya denoizado, recortado y mezclado.
- **Barra de progreso**: overlay opcional arriba/abajo, en 20 pasos compatibles con FFmpeg (sin expresiones `t` en la geometría).
- **Render check**: `python -m clipflow.render_check` genera un clip de prueba e imprime filtros FFmpeg, advertencias, duracion final y tabla de remapeo si hubo recorte.

### Defaults Fase 4
- Solo `audio_loudnorm_enabled=true` y plantilla por defecto activos.
- Zoom, brand, denoise, recorte de silencios, musica, keywords/emojis y barra de progreso desactivados.

### Ajustes y almacenamiento
- Config en `data/config.json` bajo `phase4`.
- Plantillas propias: `data/templates.json`.
- Brand assets: `data/brand/` (logo/intro/outro). Los uploads se validan por extension/tamano/nombre y se guardan solo en `data/`.
- Musica: `data/music/`.
- Fuentes: Windows y `data/fonts/`.

### API Fase 4
- `GET/POST/DELETE /api/phase4/templates`
- `GET /api/phase4/brand`, `POST /api/phase4/brand/logo`, `POST /api/phase4/brand/{intro|outro}`, `DELETE /api/phase4/brand/{logo|intro|outro}`
- `GET/POST /api/phase4/music`, `POST /api/phase4/music/upload`
- `POST /api/phase4/render-check`
- `GET/PUT /api/settings` incluye `phase4`, `phase4_templates`, `phase4_brand` y `ffmpeg_filters`.
- `POST /api/clips/{id}/preview|render` acepta `phase4` y `subtitle_template`.

### Notas
- Preview rapido usa el mismo pipeline de estilos, pero omite musica, denoise, intro/outro y recorte de silencios.
- Si falta un filtro FFmpeg, modelo, fuente, logo, intro/outro o pista, la mejora se omite con aviso claro y el render continua.
- Las rutas de `subtitles`/`fontsdir`/`arnndn` se escapan con una unica funcion centralizada (`audio_fx.ffmpeg_filter_escape`), compatible con unidades de Windows.

## Fase 5 - Rendimiento y robustez

Fase 5 agua mejoras opcionales de rendimiento y robustez sin cambiar el flujo de Clip video, En vivo, Mis clips ni el editor.

### Que incluye
- **GPU con fallback**: detecta NVENC/QSV/AMF en FFmpeg y CUDA en PyTorch. Si no hay GPU o falla, usa `libx264` y Whisper en CPU con aviso claro.
- **Cola persistente SQLite**: `data/jobs.sqlite3` guarda estado, progreso, intentos y errores. Permite listar, cancelar, reintentar y reanudar trabajos interrumpidos al reiniciar ClipFlow.
- **Procesamiento por lotes**: varias URLs/rutas en una sola acci?n; `batch_concurrency` configurado en Ajustes (1-4).
- **Chequeo de dependencias**: al arrancar (o pulsando "Comprobar ahora") revisa FFmpeg, ffprobe, yt-dlp, Node, faster-whisper, Ollama/modelo y GPU, con pasos concretos en espa?ol. Bot?n **Actualizar yt-dlp** usando el venv local.
- **Registro a archivo**: `data/logs/clipflow.log`, rotaci?n a 2 MB con 5 copias; los errores de la API se muestran en espa?ol y se escriben al log.

### Defaults Fase 5
- Fase 5, GPU autom?tica, Whisper CUDA preferido, persistencia SQLite, reanudaci?n, chequeo al arrancar y logging activos.
- Encoder `auto`, concurrencia de lote `2`, nivel de log `info`.

### Ajustes y API
- Config en `data/config.json` bajo `phase5`; variables de entorno `CLIPFLOW_PHASE5_*` tienen prioridad.
- `GET /api/phase5/status`, `GET /api/phase5/deps`, `POST /api/phase5/ytdlp/update`
- `GET /api/phase5/jobs`, `POST /api/phase5/jobs/{id}/retry|cancel`, `POST /api/phase5/batch`
- `GET /api/phase5/log?lines=100`

### Notas
- La cola SQLite es un espejo de los trabajos: no cambia c?mo se ejecutan; si se desactiva, la app sigue funcionando con los JSON de siempre.
- Actualizar yt-dlp usa `pip` local; no hay cuentas, tokens ni subidas a la nube.
- Sin dependencias nuevas: `sqlite3` y `logging` son biblioteca est?ndar.

## Fase 6 - Proyectos, exportaci?n y traducci?n

Fase 6 a?ade experiencia de producto sin cambiar el flujo local ni las fases anteriores.

### Que incluye
- **Proyectos**: agrupa clips por video de origen (`source_url`/`source`/`job`). Muestra cu?ntos clips tiene cada proyecto y si se puede **reutilizar el an?lisis** (ventana fuente F3 guardada).
- **Exportaci?n m?ltiple**: el mismo clip se puede guardar en **9:16** (original), **1:1** (1080x1080) y **16:9** (1920x1080), con `scale+pad` para no recortar contenido. Salida en `data/clips/exports/`.
- **Subt?tulos traducidos**: genera `{clip}_{idioma}.srt` usando Ollama local; si no est? disponible, avisa y conserva el original. Permite elegir idioma origen/destino.

### Defaults Fase 6
- Proyectos activos (solo agrupan, no re-descargan ni cambian nada).
- Exportaci?n y traducci?n desactivadas hasta activarlas en Ajustes.
- Idiomas: origen `es`, destino `en`; 1:1 y 16:9 activos dentro de exportaci?n.

### API Fase 6
- `GET /api/phase6/projects`, `GET /api/phase6/projects/{id}`
- `POST /api/phase6/export/{clip_id}` con `{"aspect":"1:1"|"16:9"|"9:16"}`
- `GET /api/phase6/exports/{clip_id}`
- `POST /api/phase6/translate/{clip_id}` con `{"target_lang":"en"}`

### Notas
- La agrupaci?n y los metadatos (`exports`, `translations`) se guardan en `library.json`.
- Todo sigue siendo local: Ollama para traducir, FFmpeg para exportar. Sin cuentas ni nube.

