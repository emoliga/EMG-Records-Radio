"""Convierte en audio las frases nuevas o cambiadas de guiones.txt. No usa internet."""
import os
import sys
from pathlib import Path

os.environ["HF_HUB_OFFLINE"] = "1"

AQUI = Path(__file__).resolve().parent
sys.path.insert(0, str(AQUI.parent))
import guiones  # noqa: E402

CARPETA = Path(os.environ.get("RADIO_DATOS", AQUI.parent)) / "locutor"
AUDIOS = CARPETA / "audios"

frases = {guiones.clave_audio(texto): texto for _, _, texto in guiones.leer(CARPETA / "guiones.txt")}
if not frases:
    sys.exit(f"No hay frases en {CARPETA / 'guiones.txt'}")
AUDIOS.mkdir(parents=True, exist_ok=True)
for viejo in AUDIOS.glob("*.wav"):
    if viejo.stem not in frases:
        viejo.unlink()
nuevas = {clave: texto for clave, texto in frases.items() if not (AUDIOS / f"{clave}.wav").exists()}
print(f"{len(frases)} frases, {len(nuevas)} por convertir")

if nuevas:
    from supertonic import TTS
    tts = TTS(model="supertonic-3", model_dir=AQUI / "modelo", auto_download=False)
    voz = tts.get_voice_style(guiones.VOZ)
    for n, (clave, texto) in enumerate(nuevas.items(), 1):
        print(f"{n}/{len(nuevas)}  {texto[:60]}", flush=True)
        onda, _ = tts.synthesize(texto, voice_style=voz, lang="es")
        temporal = AUDIOS / f"{clave}.tmp.wav"
        tts.save_audio(onda, str(temporal))
        temporal.replace(AUDIOS / f"{clave}.wav")
print("Listo. La radio los usa sola, sin reiniciar.")
