"""Lectura de los guiones del locutor. La usan la radio y el programa que crea los audios."""
import hashlib
import re

VOZ = "M3"


def clave_audio(texto):
    """El audio se llama segun el texto y la voz: al cambiar una frase, se crea otro."""
    return hashlib.sha256(f"{VOZ}|{texto}".encode()).hexdigest()[:16]


def leer(ruta):
    """Devuelve [(tipo, destino, texto)]. tipo: cancion, artista o broma."""
    try:
        contenido = ruta.read_bytes()
    except FileNotFoundError:
        return []
    try:
        contenido = contenido.decode("utf-8-sig")
    except UnicodeDecodeError:
        contenido = contenido.decode("cp1252", "replace")
    frases, tipo, destino = [], None, ""
    for linea in contenido.splitlines():
        linea = linea.strip()
        if not linea or linea.startswith("#"):
            continue
        titulo = re.fullmatch(r"\[\s*(cancion|canción|artista|broma)\s*\](.*)", linea, re.IGNORECASE)
        if titulo:
            tipo = titulo[1].lower().replace("ó", "o")
            destino = titulo[2].strip()
        elif tipo:
            frases.append((tipo, destino, linea))
    return frases
