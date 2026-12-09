# Guía de Instalación

## 📥 Opciones de instalación

### Opción A: Instalador Windows (Recomendado)
1. Descarga `ClipFlow_Setup_v2.1.0_x64.exe` desde [Releases](https://github.com/YukiMURATHZ/CLIPFLOW_2026/releases/latest)
2. Ejecuta el instalador
3. La página de **verificación de dependencias** te guiará

### Opción B: Portable (sin instalador)
1. Descarga `ClipFlow.exe` (carpeta `windows/`) desde Releases
2. Coloca en carpeta deseada
3. Ejecuta directamente

### Opción C: Desde código (Desarrollo)
```bash
git clone https://github.com/YukiMURATHZ/CLIPFLOW_2026.git
cd CLIPFLOW_2026/clipFLOW-main
python -m pip install -e ".[dev,reframe]"
python -m clipflow.app
```

---

## ✅ Requisitos previos (Obligatorios)

| Herramienta | Versión | Instalación | Verificación |
|-------------|---------|-------------|--------------|
| **FFmpeg** | 6.0+ | [ffmpeg.org/download.html](https://ffmpeg.org/download.html) → Agregar a PATH | `ffmpeg -version` |
| **Ollama** | 0.1+ | [ollama.com/download](https://ollama.com/download) | `ollama list` |
| **Modelo llama3.2:3b** | - | `ollama pull llama3.2:3b` | Aparece en `ollama list` |

---

## 🔧 Dependencias opcionales (Mejoran calidad)

```bash
# Reencuadre inteligente (caras)
pip install opencv-python-headless mediapipe

# YouTube mejor soporte
# Node.js desde nodejs.org
```

---

## 🚀 Primer uso

1. **Ejecutar ClipFlow** (acceso directo o `python -m clipflow.app`)
2. Se abre **http://127.0.0.1:8770** en tu navegador
3. La página de **verificación de dependencias** muestra estado:
   - ✅ FFmpeg encontrado
   - ✅ Ollama encontrado  
   - ✅ Modelo llama3.2:3b descargado
4. Si falta algo → instalar → botón **"Re-verificar"**
5. **Pegar URL** (YouTube/Twitch/Kick) o **subir MP4**
5. **Hacer clips** → esperar → ver en "Mis clips"

---

## 📁 Estructura de datos

```
%LOCALAPPDATA%\ClipFlow\data\
├── clips\           # MP4 generados
├── config.json      # Configuración
├── jobs.sqlite3     # Cola de trabajos
├── library.json     # Biblioteca de clips
├── logs\            # Logs rotativos
├── models\          # Modelos Whisper (auto)
└── templates.json   # Plantillas subtítulos
```

---

## 🐛 Solución de problemas

| Problema | Solución |
|----------|----------|
| "FFmpeg no encontrado" | Instalar FFmpeg y agregar a PATH del sistema |
| "Ollama no detectado" | Instalar Ollama y reiniciar ClipFlow |
| YouTube pide verificación | `set CLIPFLOW_COOKIES_BROWSER=chrome` y reiniciar |
| Puerto 8770 ocupado | Cambiar en `config.json` o cerrar otra instancia |
| Modelo Whisper no descarga | Verificar conexión, carpeta `data/models/` permisos |

---

## 🔄 Actualización

### Desde instalador
1. Descargar nuevo `ClipFlow_Setup_vX.Y.Z_x64.exe`
2. Ejecutar → actualiza en sitio (conserva `data/`)

### Desde portable
1. Descargar nuevo `ClipFlow.exe`
2. Reemplazar archivo anterior

### Desde código
```bash
git pull
python -m pip install -e ".[dev,reframe]" --upgrade
```

---

## 🗑 Desinstalación

1. **Panel de control** → "Agregar o quitar programas" → ClipFlow
2. Opción: **Eliminar datos** (borra clips, config, logs) o **Conservar**
3. Opcional: Borrar `%LOCALAPPDATA%\ClipFlow` manualmente