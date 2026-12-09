ClipFlow v2.1.0 - Estudio local de shorts
==========================================

¡Bienvenido a ClipFlow!

ClipFlow es un recortador local de videos y streams que genera clips verticales 9:16
con subtítulos en español, título arriba y portada. Todo se procesa en tu PC:
sin cuentas, sin tokens, sin subir nada a la nube.

REQUISITOS PREVIOS (obligatorios):
----------------------------------
1. FFmpeg en PATH
   - Descargar: https://ffmpeg.org/download.html
   - Verificar: ffmpeg -version

2. Ollama con modelo llama3.2:3b (para títulos IA y puntuación semántica)
   - Instalar: https://ollama.com/download
   - Descargar modelo: ollama pull llama3.2:3b
   - Verificar: ollama list

OPCIONALES (mejoran calidad):
-----------------------------
- Node.js (YouTube): https://nodejs.org/
- opencv-python-headless + mediapipe (reencuadre inteligente cara):
  pip install opencv-python-headless mediapipe

PRIMER USO:
-----------
1. Ejecuta ClipFlow desde el menú Inicio o escritorio
2. Se abre automáticamente http://127.0.0.1:8770 en tu navegador
3. Pega un link de YouTube/Twitch/Kick o sube un MP4
4. Pulsa "Hacer clips" y espera a que terminen

DATOS Y CONFIGURACIÓN:
----------------------
Todo se guarda en: %LOCALAPPDATA%\ClipFlow\data\
- clips/          : Videos generados
- config.json     : Ajustes
- jobs.sqlite3    : Cola de trabajos
- logs/           : Registros

DESINSTALACIÓN:
---------------
Usa "Agregar o quitar programas" de Windows o el desinstalador en el menú Inicio.
Opcionalmente elimina la carpeta de datos si no la necesitas.

SOPORTE:
--------
GitHub: https://github.com/tu-usuario/clipflow
Issues: https://github.com/tu-usuario/clipflow/issues

¡Disfruta creando clips! 🎬