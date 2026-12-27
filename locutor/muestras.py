"""Descarga la voz (solo la primera vez) y genera frases de muestra."""
import os
import time
from pathlib import Path

os.environ["HF_HUB_DISABLE_TELEMETRY"] = "1"

from huggingface_hub import snapshot_download

AQUI = Path(__file__).parent
MODELO = AQUI / "modelo"
SALIDA = AQUI / "muestras"

FRASES = {
    "8_canalla_sarcastico": ("M3", "Acabas de escuchar una canción estupenda. De nada. <laugh> No, en serio, qué gusto el mío. Lo tuyo ya es otra historia."),
    "9_canalla_sarcastico": ("M3", "¿Otra noche sin plan? Tranquilo, aquí no juzgamos a nadie. Bueno, un poco sí. <laugh> Sube el volumen y disimula."),
}

if not (MODELO / "onnx" / "vocoder.onnx").exists():
    print("Descargando el modelo...")
    snapshot_download("Supertone/supertonic-3", local_dir=MODELO,
                      allow_patterns=["onnx/*", "voice_styles/*", "config.json", "LICENSE", "README.md"])

from supertonic import TTS  # después de descargar: necesita Visual C++ instalado

t = time.time()
tts = TTS(model="supertonic-3", model_dir=MODELO, auto_download=False)
print(f"Cargar el modelo: {time.time() - t:.1f} s")

SALIDA.mkdir(exist_ok=True)
for nombre, (voz, texto) in FRASES.items():
    t = time.time()
    onda, duracion = tts.synthesize(texto, voice_style=tts.get_voice_style(voz), lang="es")
    tardado = time.time() - t
    tts.save_audio(onda, str(SALIDA / f"{nombre}.wav"))
    print(f"{nombre}: {float(duracion[0]):.1f} s de audio en {tardado:.1f} s")
