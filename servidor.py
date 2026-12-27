"""Emisora de radio personal. Accesible desde este ordenador y, con clave, por Tailscale."""
import base64
import hashlib
import ipaddress
import json
import os
import random
import re
import secrets
import socket
import ssl
import subprocess
import sys
import threading
import time
import unicodedata
import webbrowser
from collections import Counter, defaultdict
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlsplit

import mutagen
import segno
from mutagen.flac import Picture

import guiones

BASE = Path(__file__).resolve().parent
DATOS = Path(os.environ.get("RADIO_DATOS", BASE))
MUSICA = DATOS / "musica"
PAPELERA = DATOS / "papelera"
PETICIONES = DATOS / "canciones pedidas.txt"
FICHAS = DATOS / "fichas.json"
GENEROS = DATOS / "generos.json"
DISPOSITIVOS = DATOS / "dispositivos.txt"
ARCHIVO_CLAVE = DATOS / "clave movil.txt"
CERTIFICADO = DATOS / "certificado"
LOCUTOR = DATOS / "locutor"
TAILSCALE = Path(os.environ.get("ProgramFiles", r"C:\Program Files")) / "Tailscale" / "tailscale.exe"
RED_TAILSCALE = ipaddress.ip_network("100.64.0.0/10")
PUERTO = int(os.environ.get("RADIO_PUERTO", "8765"))
PUERTO_SEGURO = PUERTO + 1  # HTTPS, solo por Tailscale: Android lo exige para instalar la app
MAX_SUBIDA = 500 * 1024 * 1024
ESPERA_OYENTE = 10  # segundos sin noticias de ningun reproductor antes de pausar la emision
MARGEN_FINAL = 5  # segundos de cortesia antes de pasar de cancion sin aviso del reproductor

TIPOS = {
    ".mp3": "audio/mpeg",
    ".m4a": "audio/mp4",
    ".flac": "audio/flac",
    ".ogg": "audio/ogg",
    ".opus": "audio/ogg",
    ".wav": "audio/wav",
}


ICONOS = {"/icono-192.png", "/icono-512.png"}
MANIFIESTO = {
    "id": "/",
    "name": "Mi radio",
    "short_name": "Mi radio",
    "lang": "es",
    "start_url": "/",
    "scope": "/",
    "display": "standalone",
    "background_color": "#17130f",
    "theme_color": "#17130f",
    "icons": [
        {"src": f"/icono-{n}.png", "sizes": f"{n}x{n}", "type": "image/png", "purpose": uso}
        for n in (192, 512) for uso in ("any", "maskable")
    ],
}


class ErrorRadio(Exception):
    pass


def primera_etiqueta(etiquetas, *claves):
    for clave in claves:
        try:
            valor = etiquetas.get(clave)
        except (KeyError, ValueError):
            continue
        if valor is None:
            continue
        valor = getattr(valor, "text", valor)
        if isinstance(valor, (list, tuple)):
            valor = valor[0] if valor else ""
        if str(valor).strip():
            return str(valor).strip()
    return ""


def simple(texto):
    """Minusculas y sin acentos, para ordenar."""
    texto = unicodedata.normalize("NFD", texto.casefold())
    return "".join(c for c in texto if not unicodedata.combining(c))


def huella(texto):
    """Iguala formas de escribir el mismo nombre: Ska-P, SKA-P y skap."""
    return "".join(c for c in simple(texto) if c.isalnum()) or simple(texto)


def limpiar_genero(texto):
    texto = texto.strip()
    bajo = texto.casefold()
    if bajo in ("music", "other", "unknown", "genre", "hits") or "www." in bajo:
        return ""
    if re.search(r"\brap\b|hip.?hop", bajo):
        return "Rap"
    if re.search(r"\bska\b", bajo):
        return "Ska"
    if bajo in ("alternative", "vaihtoehtoinen"):
        return "Alternativo"
    return texto[:1].upper() + texto[1:]


def nombre_genero(texto):
    texto = " ".join(str(texto or "").split())
    if not texto:
        raise ErrorRadio("El género necesita un nombre")
    if len(texto) > 60:
        raise ErrorRadio("El nombre del género es demasiado largo")
    return texto


def leer_json(ruta, vacio):
    try:
        return json.loads(ruta.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return vacio


def guardar_json(ruta, datos):
    temporal = ruta.with_suffix(".tmp")
    temporal.write_text(json.dumps(datos, ensure_ascii=False, indent=1), encoding="utf-8")
    temporal.replace(ruta)


def leer_cancion(ruta):
    audio = mutagen.File(ruta)
    if audio is None or not getattr(audio.info, "length", 0):
        raise ErrorRadio("No parece un archivo de audio válido")
    etiquetas = audio.tags if audio.tags is not None else {}
    titulo = primera_etiqueta(etiquetas, "TIT2", "\xa9nam", "title")
    artista = primera_etiqueta(etiquetas, "TPE1", "\xa9ART", "artist")
    album = primera_etiqueta(etiquetas, "TALB", "\xa9alb", "album")
    if artista.casefold() in ("artist", "unknown artist", "unknown"):
        artista = ""
    if not titulo:
        titulo = ruta.stem.strip()
        partes = re.split(r"\s+[-\u2013\u2014]\s+", titulo, maxsplit=1)
        if len(partes) == 1:  # tambien se ve "Titulo   Artista", con tres espacios
            partes = re.split(r"\s{3,}", titulo, maxsplit=1)[::-1]
        if len(partes) == 2:
            titulo = partes[1]
            artista = artista or partes[0]
    genero = etiquetas.get("TCON")
    if genero is not None:
        genero = next(iter(genero.genres), "")  # traduce los codigos numericos de ID3
    else:
        genero = primera_etiqueta(etiquetas, "\xa9gen", "genre")
    return {
        "base": {"titulo": titulo, "artista": artista, "genero": limpiar_genero(genero)},
        "album": album,
        "duracion": audio.info.length,
        "caratula": leer_caratula(ruta, audio) is not None,
    }


def leer_caratula(ruta, audio=None):
    audio = audio if audio is not None else mutagen.File(ruta)
    if audio is None:
        return None
    if getattr(audio, "pictures", None):
        return audio.pictures[0].data
    etiquetas = audio.tags
    if etiquetas is None:
        return None
    if hasattr(etiquetas, "getall"):
        imagenes = etiquetas.getall("APIC")
        return imagenes[0].data if imagenes else None
    for clave in ("covr", "metadata_block_picture"):
        try:
            valores = etiquetas.get(clave)
        except (KeyError, ValueError):
            continue
        if valores:
            if clave == "covr":
                return bytes(valores[0])
            try:
                return Picture(base64.b64decode(valores[0])).data
            except Exception:
                return None
    return None


def tipo_imagen(datos):
    if datos.startswith(b"\xff\xd8"):
        return "image/jpeg"
    if datos.startswith(b"\x89PNG"):
        return "image/png"
    if datos[:4] == b"RIFF" and datos[8:12] == b"WEBP":
        return "image/webp"
    return None


class Locutor:
    """Frases ya convertidas en audio que la radio pone antes de algunas canciones."""

    def __init__(self):
        leido = leer_json(LOCUTOR / "ajustes.json", {})
        self.activo = leido.get("activo") is True
        self.cada = leido.get("cada") if leido.get("cada") in range(1, 11) else 3
        self.canciones = {}  # (artista, titulo) -> frases
        self.artistas = {}
        self.bromas = []
        self.audios = {}  # clave -> {"id", "duracion", "texto"}
        self.uso = None  # ultima medicion del uso de Claude, escrita desde un chat
        self.pendientes = []  # bromas que aun no han sonado en esta vuelta
        self.sin_hablar = 0
        self.intervenciones = 0

    def recargar(self):
        canciones, artistas, bromas, audios = defaultdict(list), defaultdict(list), [], {}
        for tipo, destino, texto in guiones.leer(LOCUTOR / "guiones.txt"):
            clave = guiones.clave_audio(texto)
            frase = self.audios.get(clave)
            if not frase:
                try:
                    duracion = mutagen.File(LOCUTOR / "audios" / f"{clave}.wav").info.length
                except Exception:
                    continue  # todavia sin convertir
                frase = {"id": clave, "duracion": duracion, "texto": texto.replace("<laugh>", "").replace("  ", " ")}
            audios[clave] = frase
            if tipo == "broma":
                bromas.append(frase)
            elif tipo == "artista":
                artistas[huella(destino)].append(frase)
            else:
                artista, _, titulo = destino.partition("|")
                canciones[huella(artista.strip()), huella(titulo.strip())].append(frase)
        try:
            uso = leer_json(LOCUTOR / "uso claude.json", None)
        except ValueError:
            uso = None
        self.canciones, self.artistas, self.bromas, self.audios, self.uso = canciones, artistas, bromas, audios, uso

    def ajustar(self, activo, cada):
        if not isinstance(activo, bool) or cada not in range(1, 11):
            raise ErrorRadio("Petición no válida")
        LOCUTOR.mkdir(exist_ok=True)
        guardar_json(LOCUTOR / "ajustes.json", {"activo": activo, "cada": cada})
        if activo and not self.activo:
            self.sin_hablar = cada  # habla ya en la siguiente cancion
        self.activo, self.cada = activo, cada

    def elegir(self, cancion):
        """La frase que va antes de esta cancion, o None. Una de cada tres veces es una broma."""
        if not self.activo:
            return None
        self.sin_hablar += 1
        if self.sin_hablar < self.cada:
            return None
        artista = huella(cancion["artista"])
        frases = self.canciones.get((artista, huella(cancion["titulo"]))) or self.artistas.get(artista)
        if self.bromas and self.intervenciones % 3 == 2:
            self.pendientes = [b for b in self.pendientes if b in self.bromas]
            if not self.pendientes:
                self.pendientes = random.sample(self.bromas, len(self.bromas))
            frase = self.pendientes.pop()
        elif frases:
            frase = random.choice(frases)
        else:
            return None
        self.sin_hablar = 0
        self.intervenciones += 1
        return frase


class Radio:
    def __init__(self):
        self.cerrojo = threading.RLock()
        self.cerrojo_escaneo = threading.Lock()
        self.canciones = {}
        self.pedidas = []
        self.bolsa = []
        self.actual = None
        self.inicio = 0.0
        self.oyente_hasta = 0.0  # pasado este momento sin oyentes, la emision queda en pausa
        self.emision = 0  # cambia con cada cancion emitida, aunque se repita
        self.filtro = None  # {"tipo": "genero" | "artista", "valor": ...}
        self.locutor = Locutor()
        self.locucion = None  # frase que suena antes de la cancion actual
        self.version = 0  # cambia cuando cambia la biblioteca
        self.generos = leer_json(GENEROS, [])
        self.fichas = leer_json(FICHAS, {})
        for ficha in self.fichas.values():  # antes cada cancion tenia un solo genero
            if "genero" in ficha:
                genero = ficha.pop("genero")
                ficha.setdefault("generos", [genero] if genero else [])

    def _catalogar(self):
        """Aplica las correcciones, unifica nombres y completa generos con los del mismo artista."""
        campos, nombres, habituales = {}, defaultdict(Counter), defaultdict(Counter)
        formas = {huella(g): g for g in self.generos}
        for clave, c in self.canciones.items():
            ficha, base = self.fichas.get(c["ruta"].name, {}), c["base"]
            generos = ficha.get("generos", [base["genero"]] if base["genero"] else [])
            generos = {formas.setdefault(huella(g), g) for g in generos}
            artista = ficha.get("artista", base["artista"])
            campos[clave] = {
                "titulo": ficha.get("titulo", base["titulo"]),
                "artista": artista,
                "generos": sorted(generos, key=simple),
            }
            nombres[huella(artista)][artista] += 1
            habituales[huella(artista)].update(campos[clave]["generos"])
        for clave, datos in campos.items():
            grupo = huella(datos["artista"])
            datos["artista"] = nombres[grupo].most_common(1)[0][0]
            corregido = "generos" in self.fichas.get(self.canciones[clave]["ruta"].name, {})
            if grupo and not datos["generos"] and not corregido and habituales[grupo]:
                datos["generos"] = [habituales[grupo].most_common(1)[0][0]]
            self.canciones[clave] = {**self.canciones[clave], **datos}
        self.generos = sorted(formas.values(), key=simple)
        self.version += 1
        emitibles = self._emitibles()
        if not emitibles:
            self.filtro = None
        else:
            self.bolsa = [c for c in self.bolsa if c in emitibles]
            if self.filtro:  # el nombre puede haber cambiado de forma: SKA-P -> Ska-P
                tipo, marca = self.filtro["tipo"], huella(self.filtro["valor"])
                valores = self._valores(self.canciones[min(emitibles)], tipo)
                self.filtro = {"tipo": tipo, "valor": next(v for v in valores if huella(v) == marca)}

    @staticmethod
    def _valores(cancion, tipo):
        return cancion["generos"] if tipo == "genero" else [cancion["artista"]]

    def _emitibles(self):
        if not self.filtro:
            return set(self.canciones)
        tipo, marca = self.filtro["tipo"], huella(self.filtro["valor"])
        return {c for c, datos in self.canciones.items() if marca in map(huella, self._valores(datos, tipo))}

    def _aplicar(self, cambios, generos):
        """Guarda los cambios de cada cancion ({id: campos}) y la lista de generos."""
        fichas = dict(self.fichas)
        for c in self.canciones.values():  # fija los heredados: editar una cancion no debe cambiar otras
            if c["generos"]:
                fichas[c["ruta"].name] = {**fichas.get(c["ruta"].name, {}), "generos": c["generos"]}
        for clave, nuevo in cambios.items():
            c = self.canciones[clave]
            fichas[c["ruta"].name] = {k: c[k] for k in ("titulo", "artista", "generos")} | nuevo
        guardar_json(FICHAS, fichas)
        self.fichas, self.generos = fichas, generos
        self._catalogar()
        guardar_json(GENEROS, self.generos)

    def guardar_genero(self, antes, nombre, poner, quitar):
        """Crea un genero (antes=None) o cambia el nombre y las canciones de uno existente."""
        nombre = nombre_genero(nombre)
        if not isinstance(poner, list) or not isinstance(quitar, list):
            raise ErrorRadio("Petición no válida")
        with self.cerrojo:
            if antes is not None and antes not in self.generos:
                raise ErrorRadio("Ese género ya no existe")
            if any(huella(g) == huella(nombre) and g != antes for g in self.generos):
                raise ErrorRadio("Ya hay un género con ese nombre")
            cambios = {}
            for clave, c in self.canciones.items():
                generos = [g for g in c["generos"] if g != antes]
                tenia = len(generos) < len(c["generos"])
                if (tenia or clave in poner) and clave not in quitar:
                    generos.append(nombre)
                if set(generos) != set(c["generos"]):
                    cambios[clave] = {"generos": generos}
            if self.filtro == {"tipo": "genero", "valor": antes}:
                self.filtro = {"tipo": "genero", "valor": nombre}
            self._aplicar(cambios, [g for g in self.generos if g != antes] + [nombre])

    def borrar_genero(self, nombre):
        with self.cerrojo:
            if nombre not in self.generos:
                raise ErrorRadio("Ese género ya no existe")
            cambios = {clave: {"generos": [g for g in c["generos"] if g != nombre]}
                       for clave, c in self.canciones.items() if nombre in c["generos"]}
            self._aplicar(cambios, [g for g in self.generos if g != nombre])

    def filtrar(self, tipo, valor):
        with self.cerrojo:
            anterior = self.filtro
            self.filtro = None
            if tipo in ("genero", "artista") and valor:
                self.filtro = {"tipo": tipo, "valor": str(valor)}
            elif tipo:
                self.filtro = anterior
                raise ErrorRadio("Ese filtro no es válido")
            emitibles = self._emitibles()
            if self.filtro and not emitibles:
                self.filtro = anterior
                raise ErrorRadio("No hay canciones de ese tipo")
            self.bolsa = []
            if self.actual and self.actual not in emitibles:
                self._siguiente()

    def editar(self, clave, datos):
        ficha = {k: " ".join(str(datos.get(k) or "").split())[:200] for k in ("titulo", "artista")}
        if not ficha["titulo"]:
            raise ErrorRadio("La canción necesita un título")
        if not isinstance(datos.get("generos"), list):
            raise ErrorRadio("Petición no válida")
        ficha["generos"] = [nombre_genero(g) for g in datos["generos"][:50]]
        with self.cerrojo:
            if clave not in self.canciones:
                raise ErrorRadio("Esa canción ya no está en la biblioteca")
            cambios = {clave: ficha}
            if datos.get("a_todas") and ficha["artista"]:
                # Se aplica la diferencia, para respetar los demas generos de cada cancion.
                antes = set(map(huella, self.canciones[clave]["generos"]))
                quitados = antes - set(map(huella, ficha["generos"]))
                nuevos = [g for g in ficha["generos"] if huella(g) not in antes]
                for otra, c in self.canciones.items():
                    if otra != clave and (nuevos or quitados) and huella(c["artista"]) == huella(ficha["artista"]):
                        cambios[otra] = {"generos": [g for g in c["generos"] if huella(g) not in quitados] + nuevos}
            self._aplicar(cambios, self.generos)

    def escanear(self):
        with self.cerrojo_escaneo:
            with self.cerrojo:
                conocidas = dict(self.canciones)
            nuevas = {}
            for ruta in MUSICA.iterdir():
                if ruta.suffix.lower() not in TIPOS or ruta.name.startswith("."):
                    continue
                try:
                    datos = ruta.stat()
                    firma = f"{ruta.name}|{datos.st_size}|{datos.st_mtime_ns}"
                    clave = hashlib.sha256(firma.encode()).hexdigest()[:16]
                    if clave in conocidas:
                        nuevas[clave] = conocidas[clave]
                    else:
                        nuevas[clave] = {"id": clave, "ruta": ruta, **leer_cancion(ruta)}
                except Exception:
                    continue  # a medio copiar o ilegible: se reintenta en el proximo escaneo
            with self.cerrojo:
                anadidas = [c for c in nuevas if c not in self.canciones]
                cambio = nuevas.keys() != self.canciones.keys()
                self.canciones = {c: self.canciones.get(c, datos) for c, datos in nuevas.items()}
                if cambio:
                    self._catalogar()
                self.pedidas = [c for c in self.pedidas if c in nuevas]
                self.bolsa = [c for c in self.bolsa if c in nuevas]
                if self.actual is not None:
                    emitibles = self._emitibles()
                    for clave in anadidas:
                        if clave in emitibles:
                            self.bolsa.insert(random.randint(0, len(self.bolsa)), clave)
                if self.actual not in nuevas:
                    self._siguiente()

    def _rellenar(self, minimo):
        while self.canciones and len(self.bolsa) < minimo:
            tanda = list(self._emitibles())
            random.shuffle(tanda)
            anterior = self.bolsa[-1] if self.bolsa else self.actual
            if len(tanda) > 1 and tanda[0] == anterior:
                tanda.append(tanda.pop(0))
            self.bolsa.extend(tanda)

    def _reloj(self):
        """La hora de la emision: se detiene cuando no escucha nadie."""
        return min(time.time(), self.oyente_hasta)

    def _oyendo(self):
        ahora = time.time()
        if ahora > self.oyente_hasta:
            self.inicio += ahora - self.oyente_hasta  # descuenta el rato en pausa
        self.oyente_hasta = ahora + ESPERA_OYENTE

    def dejar_de_oir(self):
        # Si hay otro reproductor en marcha, reanuda la emision en su siguiente aviso.
        with self.cerrojo:
            self.oyente_hasta = self._reloj()

    def _siguiente(self, inicio=None):
        self.emision += 1
        self.inicio = self._reloj() if inicio is None else inicio
        self.locucion = None
        if not self.canciones:
            self.actual = None
            return
        if self.pedidas:
            self.actual = self.pedidas.pop(0)
            if self.actual in self.bolsa:
                self.bolsa.remove(self.actual)
        else:
            self._rellenar(1)
            self.actual = self.bolsa.pop(0)
        self.locucion = self.locutor.elegir(self.canciones[self.actual])

    def _poner_al_dia(self):
        ahora = self._reloj()
        while self.actual:
            sonando = self.locucion or self.canciones[self.actual]
            fin = self.inicio + sonando["duracion"] + MARGEN_FINAL
            if ahora < fin:
                break
            self._avanzar(fin)

    def _avanzar(self, inicio=None):
        """De la locucion a su cancion, o de la cancion a la siguiente."""
        if not self.locucion:
            return self._siguiente(inicio)
        self.locucion = None
        self.emision += 1
        self.inicio = self._reloj() if inicio is None else inicio

    def ajustar_locutor(self, activo, cada):
        with self.cerrojo:
            self.locutor.ajustar(activo, cada)
            if not activo and self.locucion:
                self._avanzar()

    def estado(self, oyendo=False):
        with self.cerrojo:
            if oyendo:
                self._oyendo()
            self._poner_al_dia()
            self._rellenar(5)
            return {
                "emision": self.emision,
                "posicion": max(0, self._reloj() - self.inicio),
                "en_marcha": time.time() < self.oyente_hasta,
                "actual": self._publica(self.actual),
                "siguientes": [
                    {**self._publica(c), "pedida": i < len(self.pedidas)}
                    for i, c in enumerate((self.pedidas + self.bolsa)[: max(5, len(self.pedidas))])
                ],
                "total": len(self.canciones),
                "version": self.version,
                "filtro": self.filtro,
                "generos": self.generos,
                "locucion": self.locucion,
                "locutor": {"activo": self.locutor.activo, "cada": self.locutor.cada,
                            "frases": len(self.locutor.audios), "uso": self.locutor.uso},
            }

    def _publica(self, clave):
        if clave is None:
            return None
        return {k: v for k, v in self.canciones[clave].items() if k not in ("ruta", "base")}

    def biblioteca(self):
        with self.cerrojo:
            lista = [self._publica(c) for c in self.canciones]
        return sorted(lista, key=lambda c: (not c["artista"], simple(c["artista"]), simple(c["titulo"])))

    def buscar(self, clave):
        with self.cerrojo:
            return self.canciones.get(clave)

    def saltar(self, emision, oyendo=False):
        """Avanza solo si el cliente habla de la emision en curso (evita saltos dobles)."""
        with self.cerrojo:
            if oyendo:
                self._oyendo()
            if emision == self.emision and self.actual:
                self._avanzar()

    def pedir(self, clave):
        with self.cerrojo:
            if clave not in self.canciones:
                raise ErrorRadio("Esa canción ya no está en la biblioteca")
            if clave not in self.pedidas:
                self.pedidas.append(clave)

    def quitar(self, clave):
        cancion = self.buscar(clave)
        if not cancion:
            raise ErrorRadio("Esa canción ya no está en la biblioteca")
        PAPELERA.mkdir(exist_ok=True)
        try:
            cancion["ruta"].rename(ruta_libre(PAPELERA, cancion["ruta"].name))
        except PermissionError:
            raise ErrorRadio("El archivo está en uso. Salta la canción y prueba otra vez")
        self.escanear()


def ruta_libre(carpeta, nombre):
    ruta = carpeta / nombre
    n = 2
    while ruta.exists():
        ruta = carpeta / f"{Path(nombre).stem} ({n}){Path(nombre).suffix}"
        n += 1
    return ruta


def nombre_seguro(nombre):
    nombre = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", nombre).strip(" .")
    raiz, ext = Path(nombre).stem[:150].strip(" ."), Path(nombre).suffix.lower()
    if ext not in TIPOS:
        raise ErrorRadio("Formato no compatible. Usa MP3, M4A, FLAC, OGG, OPUS o WAV")
    if not raiz or re.fullmatch(r"(?i)con|prn|aux|nul|com\d|lpt\d", raiz.split(".")[0]):
        raiz = f"cancion {raiz}".strip()
    return raiz + ext


class Peticiones:
    """Lista de canciones por conseguir: un archivo de texto, una por linea, editable a mano."""

    def __init__(self):
        self.cerrojo = threading.Lock()

    def _leer(self):
        try:
            datos = PETICIONES.read_bytes()
        except FileNotFoundError:
            return []
        try:
            texto = datos.decode("utf-8-sig")
        except UnicodeDecodeError:
            texto = datos.decode("cp1252", "replace")
        return [linea.strip() for linea in texto.splitlines() if linea.strip()]

    def _guardar(self, lineas):
        temporal = PETICIONES.with_suffix(".tmp")
        temporal.write_text("".join(f"{linea}\n" for linea in lineas), encoding="utf-8-sig")
        temporal.replace(PETICIONES)

    def lista(self):
        with self.cerrojo:
            return self._leer()

    def anadir(self, texto):
        texto = " ".join(str(texto or "").split())
        if not texto:
            raise ErrorRadio("Escribe el nombre de la canción")
        if len(texto) > 200:
            raise ErrorRadio("El texto es demasiado largo")
        with self.cerrojo:
            lineas = self._leer()
            if texto.casefold() in (linea.casefold() for linea in lineas):
                raise ErrorRadio("Esa canción ya está en la lista")
            self._guardar(lineas + [texto])

    def tachar(self, texto):
        with self.cerrojo:
            self._guardar([linea for linea in self._leer() if linea != texto])


def pedir_certificado():
    """Pide a Tailscale el certificado de este ordenador, o lo renueva si le queda poco.

    Devuelve el nombre del ordenador, o None si los certificados no estan activados en Tailscale."""
    def tailscale(*orden, espera):
        return subprocess.run([str(TAILSCALE), *orden], capture_output=True, timeout=espera, check=True,
                              creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)).stdout

    try:
        dominios = json.loads(tailscale("status", "--json", espera=15)).get("CertDomains")
        if not dominios:
            return None
        CERTIFICADO.mkdir(exist_ok=True)
        tailscale("cert", "--min-validity", "336h", "--cert-file", str(CERTIFICADO / "radio.crt"),
                  "--key-file", str(CERTIFICADO / "radio.key"), dominios[0], espera=180)
        return dominios[0]
    except (OSError, ValueError, subprocess.SubprocessError):
        return None


class AccesoMovil:
    """Abre la radio en la direccion de Tailscale, y solo en ella, cuando esta disponible."""

    def __init__(self):
        self.cerrojo = threading.Lock()
        self.ip = None
        self.servidor = None
        self.clave = ""
        self.dispositivos = set()
        self.dominio = None
        self.contexto = None
        self.seguro = None  # servidor HTTPS
        self.ip_segura = None
        self.renovar = 0.0

    def leer_clave(self):
        """Si se borra el archivo, se crea otra clave al arrancar."""
        try:
            clave = ARCHIVO_CLAVE.read_text(encoding="ascii").strip()
        except (FileNotFoundError, UnicodeDecodeError):
            clave = ""
        if not re.fullmatch(r"[A-Za-z0-9_-]{16,}", clave):
            clave = secrets.token_urlsafe(16)
            ARCHIVO_CLAVE.write_text(clave, encoding="ascii")
            DISPOSITIVOS.unlink(missing_ok=True)  # clave nueva: todos tienen que volver a entrar
        self.clave = clave
        if DISPOSITIVOS.exists():
            self.dispositivos = set(DISPOSITIVOS.read_text(encoding="ascii").split())

    def recordar(self, ip):
        """Tailscale da a cada dispositivo una direccion fija y no deja suplantarla."""
        with self.cerrojo:
            if ip not in self.dispositivos:
                self.dispositivos.add(ip)
                DISPOSITIVOS.write_text("\n".join(sorted(self.dispositivos)), encoding="ascii")

    def abrir(self):
        with self.cerrojo:
            try:
                ips = {d[4][0] for d in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET)}
            except OSError:
                ips = set()
            ip = next((i for i in sorted(ips) if ipaddress.ip_address(i) in RED_TAILSCALE), None)
            if ip == self.ip:
                return ip
            if self.servidor:
                self.servidor.shutdown()
                self.servidor.server_close()
                self.servidor = self.ip = None
            if ip:
                try:
                    self.servidor = Servidor((ip, PUERTO), Peticion)
                except OSError:
                    return None
                threading.Thread(target=self.servidor.serve_forever, daemon=True).start()
                self.ip = ip
            return self.ip

    def abrir_seguro(self):
        """Mantiene la direccion HTTPS. Solo la llama vigilar_https: pedir el certificado puede tardar."""
        if time.time() >= self.renovar:
            dominio = pedir_certificado()
            if dominio:
                contexto = self.contexto or ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
                contexto.load_cert_chain(CERTIFICADO / "radio.crt", CERTIFICADO / "radio.key")
                self.contexto, self.dominio = contexto, dominio
                self.renovar = time.time() + 12 * 3600
        ip = self.ip
        if self.contexto is None or ip == self.ip_segura:
            return
        if self.seguro:
            anterior, self.seguro, self.ip_segura = self.seguro, None, None
            anterior.shutdown()
            anterior.server_close()
        if ip:
            servidor = Servidor((ip, PUERTO_SEGURO), Peticion)
            # El saludo TLS se hace en el hilo de cada peticion, para que un cliente lento no pare a los demas.
            servidor.socket = self.contexto.wrap_socket(servidor.socket, server_side=True, do_handshake_on_connect=False)
            threading.Thread(target=servidor.serve_forever, daemon=True).start()
            self.seguro, self.ip_segura = servidor, ip

    def enlace(self):
        if self.seguro:
            return f"https://{self.dominio}:{PUERTO_SEGURO}/?clave={self.clave}"
        return f"http://{self.ip}:{PUERTO}/?clave={self.clave}"

    def clave_correcta(self, clave):
        return secrets.compare_digest(clave.encode(), self.clave.encode())


movil = AccesoMovil()
radio = Radio()
peticiones = Peticiones()
cerrojo_subida = threading.Lock()


class Peticion(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, *args):
        pass

    def host_valido(self):
        # Impide que otras webs lleguen a la radio a traves del navegador.
        host = self.headers.get("Host")
        if self.es_seguro():
            return host == f"{movil.dominio}:{PUERTO_SEGURO}"
        if self.es_local():
            return host in (f"127.0.0.1:{PUERTO}", f"localhost:{PUERTO}")
        return host == f"{self.connection.getsockname()[0]}:{PUERTO}"

    def es_seguro(self):
        return isinstance(self.connection, ssl.SSLSocket)

    def es_local(self):
        return self.client_address[0] == "127.0.0.1" and not self.es_seguro()

    def autorizado(self):
        ip = self.client_address[0]
        if self.es_local() or ip in movil.dispositivos:
            return True
        galleta = re.search(r"(?:^|;\s*)radio=([A-Za-z0-9_-]+)", self.headers.get("Cookie", ""))
        if galleta and movil.clave_correcta(galleta[1]):
            movil.recordar(ip)
            return True
        return False

    def responder(self, datos, tipo="application/json; charset=utf-8", codigo=200, cache="no-store"):
        if not isinstance(datos, bytes):
            datos = json.dumps(datos, ensure_ascii=False).encode()
        self.send_response(codigo)
        self.send_header("Content-Type", tipo)
        self.send_header("Content-Length", str(len(datos)))
        self.send_header("Cache-Control", cache)
        self.send_header("X-Content-Type-Options", "nosniff")
        if codigo >= 400:
            self.send_header("Connection", "close")
            self.close_connection = True
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(datos)

    def fallo(self, mensaje, codigo=400):
        self.responder({"error": mensaje}, codigo=codigo)

    def do_GET(self):
        if not self.host_valido():
            return self.fallo("Acceso no permitido", 403)
        partes = urlsplit(self.path)
        ruta = partes.path
        if ruta == "/" and not self.es_local():
            clave = parse_qs(partes.query).get("clave", [""])[0]
            if movil.clave_correcta(clave):
                movil.recordar(self.client_address[0])
                self.send_response(303)
                self.send_header("Location", "/")
                segura = "; Secure" if self.es_seguro() else ""
                self.send_header("Set-Cookie", f"radio={clave}; Path=/; Max-Age=31536000; HttpOnly; SameSite=Lax{segura}")
                self.send_header("Cache-Control", "no-store")
                self.send_header("Content-Length", "0")
                self.end_headers()
                return
        if not self.autorizado():
            aviso = "Para entrar, escanea el código que muestra la radio en el ordenador."
            return self.responder(aviso.encode(), "text/plain; charset=utf-8", 403)
        if ruta == "/api/movil":
            ip = movil.abrir() if self.es_local() else None
            if not ip:
                return self.fallo("Tailscale no está conectado en este ordenador. Ábrelo y prueba otra vez")
            enlace = movil.enlace()
            qr = segno.make(enlace, micro=False).svg_data_uri(scale=6, border=3, light="#fff")
            return self.responder({"enlace": enlace, "qr": qr, "app": enlace.startswith("https:")})
        if ruta == "/":
            return self.responder((BASE / "interfaz.html").read_bytes(), "text/html; charset=utf-8")
        if ruta == "/app.webmanifest":
            return self.responder(MANIFIESTO, "application/manifest+json")
        if ruta in ICONOS:
            return self.responder((BASE / "imagen" / ruta[1:]).read_bytes(), "image/png", cache="max-age=86400")
        if ruta == "/api/estado":
            return self.responder(radio.estado("oyendo" in parse_qs(partes.query)))
        if ruta == "/api/biblioteca":
            return self.responder(radio.biblioteca())
        if ruta == "/api/peticiones":
            return self.responder(peticiones.lista())
        if ruta.startswith("/locucion/"):
            clave = ruta.removeprefix("/locucion/")
            if clave in radio.locutor.audios:
                try:
                    return self.enviar_audio(LOCUTOR / "audios" / f"{clave}.wav")
                except FileNotFoundError:
                    pass
        if ruta.startswith(("/audio/", "/caratula/")):
            _, clase, clave = ruta.split("/", 2)
            cancion = radio.buscar(clave)
            if cancion:
                try:
                    if clase == "audio":
                        return self.enviar_audio(cancion["ruta"])
                    imagen = leer_caratula(cancion["ruta"])
                    if imagen and tipo_imagen(imagen):
                        return self.responder(imagen, tipo_imagen(imagen), cache="max-age=86400")
                except FileNotFoundError:
                    pass
        self.fallo("No encontrado", 404)

    do_HEAD = do_GET

    def enviar_audio(self, ruta):
        with open(ruta, "rb") as archivo:
            total = os.fstat(archivo.fileno()).st_size
            desde, hasta, codigo = 0, total - 1, 200
            rango = re.fullmatch(r"bytes=(\d*)-(\d*)", self.headers.get("Range", ""))
            if rango and any(rango.groups()):
                a, b = rango.groups()
                if a:
                    desde, hasta = int(a), min(int(b), total - 1) if b else total - 1
                else:
                    desde = max(0, total - int(b))
                if desde > hasta:
                    self.send_response(416)
                    self.send_header("Content-Range", f"bytes */{total}")
                    self.send_header("Content-Length", "0")
                    self.end_headers()
                    return
                codigo = 206
            self.send_response(codigo)
            self.send_header("Content-Type", TIPOS[ruta.suffix.lower()])
            self.send_header("Content-Length", str(hasta - desde + 1))
            self.send_header("Accept-Ranges", "bytes")
            if codigo == 206:
                self.send_header("Content-Range", f"bytes {desde}-{hasta}/{total}")
            self.end_headers()
            if self.command == "HEAD":
                return
            archivo.seek(desde)
            quedan = hasta - desde + 1
            try:
                while quedan > 0:
                    trozo = archivo.read(min(65536, quedan))
                    if not trozo:
                        self.close_connection = True
                        break
                    self.wfile.write(trozo)
                    quedan -= len(trozo)
            except (ConnectionError, ssl.SSLError):
                self.close_connection = True

    def do_POST(self):
        if not self.host_valido() or not self.autorizado() or self.headers.get("X-Radio") != "1":
            return self.fallo("Acceso no permitido", 403)
        partes = urlsplit(self.path)
        try:
            largo = int(self.headers.get("Content-Length", "0"))
        except ValueError:
            return self.fallo("Petición no válida")
        try:
            if partes.path == "/api/subir":
                nombre = parse_qs(partes.query).get("nombre", [""])[0]
                return self.recibir(nombre, largo)
            if not 0 <= largo <= 1_000_000:
                return self.fallo("Petición no válida")
            datos = json.loads(self.rfile.read(largo) or b"{}")
            if partes.path == "/api/peticiones/anadir":
                peticiones.anadir(datos.get("texto"))
                return self.responder(peticiones.lista())
            if partes.path == "/api/peticiones/tachar":
                peticiones.tachar(datos.get("texto"))
                return self.responder(peticiones.lista())
            if partes.path == "/api/saltar":
                radio.saltar(datos.get("emision"), bool(datos.get("oyendo")))
            elif partes.path == "/api/parar":
                radio.dejar_de_oir()
            elif partes.path == "/api/locutor":
                radio.ajustar_locutor(datos.get("activo"), datos.get("cada"))
            elif partes.path == "/api/pedir":
                radio.pedir(datos.get("id"))
            elif partes.path == "/api/filtro":
                radio.filtrar(datos.get("tipo"), datos.get("valor"))
            elif partes.path == "/api/editar":
                radio.editar(datos.get("id"), datos)
            elif partes.path == "/api/genero/guardar":
                radio.guardar_genero(datos.get("antes"), datos.get("nombre"), datos.get("poner", []), datos.get("quitar", []))
            elif partes.path == "/api/genero/borrar":
                radio.borrar_genero(datos.get("nombre"))
            elif partes.path == "/api/apagar":
                if not self.es_local():
                    return self.fallo("La radio solo se apaga desde el ordenador", 403)
                self.responder({"ok": True})
                threading.Thread(target=self.server.shutdown).start()  # main() termina y cierra todo
                return
            elif partes.path == "/api/quitar":
                radio.quitar(datos.get("id"))
            else:
                return self.fallo("No encontrado", 404)
            self.responder(radio.estado())
        except ErrorRadio as error:
            self.fallo(str(error))
        except (ValueError, AttributeError):
            self.fallo("Petición no válida")
        except PermissionError:
            self.fallo("No se ha podido guardar. Cierra el archivo si lo tienes abierto y prueba otra vez")

    def recibir(self, nombre, largo):
        if not 0 < largo <= MAX_SUBIDA:
            raise ErrorRadio("El archivo está vacío o supera los 500 MB")
        nombre = nombre_seguro(nombre)
        # El nombre temporal empieza por punto para que el escaneo lo ignore.
        temporal = MUSICA / f".{os.urandom(8).hex()}{Path(nombre).suffix}"
        try:
            with open(temporal, "wb") as archivo:
                quedan = largo
                while quedan:
                    trozo = self.rfile.read(min(65536, quedan))
                    if not trozo:
                        raise ErrorRadio("La subida se ha cortado")
                    archivo.write(trozo)
                    quedan -= len(trozo)
            try:
                leer_cancion(temporal)
            except Exception:
                raise ErrorRadio("No parece un archivo de audio válido")
            with cerrojo_subida:
                temporal.rename(ruta_libre(MUSICA, nombre))
        finally:
            temporal.unlink(missing_ok=True)
        radio.escanear()
        self.responder({"ok": True})


class Servidor(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = False  # en Windows permitiria abrir dos radios en el mismo puerto

    def handle_error(self, request, client_address):
        if not isinstance(sys.exc_info()[1], (ConnectionError, ssl.SSLError)):
            super().handle_error(request, client_address)


def vigilar_carpeta():
    while True:
        time.sleep(5)
        try:
            movil.abrir()
            radio.locutor.recargar()
            radio.escanear()
        except OSError:
            pass


def vigilar_https():
    while True:
        try:
            movil.abrir_seguro()
        except OSError:
            pass  # incluye los errores de certificado: se reintenta
        time.sleep(30)


def main():
    MUSICA.mkdir(parents=True, exist_ok=True)
    direccion = f"http://127.0.0.1:{PUERTO}"
    abrir = "--sin-navegador" not in sys.argv
    try:
        servidor = Servidor(("127.0.0.1", PUERTO), Peticion)
    except OSError:
        print(f"El puerto {PUERTO} ya esta en uso. Seguramente la radio ya esta abierta: {direccion}")
        if abrir:
            webbrowser.open(direccion)
        return
    if sys.stderr is None:  # abierta sin ventana (pythonw): los errores van a un archivo
        sys.stdout = sys.stderr = open(DATOS / "errores.txt", "w", encoding="utf-8", buffering=1)
    movil.leer_clave()
    movil.abrir()
    radio.locutor.recargar()
    radio.escanear()
    threading.Thread(target=vigilar_carpeta, daemon=True).start()
    threading.Thread(target=vigilar_https, daemon=True).start()
    print(f"Radio en marcha: {direccion}")
    print("Para apagarla: Configuracion > Apagar la radio.")
    if abrir:
        webbrowser.open(direccion)
    try:
        servidor.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
