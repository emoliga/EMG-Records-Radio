# Mi radio

Emisora de radio personal y privada, para una sola persona. Se ejecuta en su torre (Windows 10) y se escucha en el navegador de la torre o del móvil. La interfaz, los mensajes y las respuestas en el chat van en español, con lenguaje sencillo.

## Archivos

| Archivo | Qué es |
|---|---|
| `Abrir radio.bat` | Lanzador. Crea `.venv` e instala dependencias si faltan. Deja la radio en segundo plano, sin ventana (`pythonw`) |
| `servidor.py` | Todo el servidor (`http.server` de Python 3.12) |
| `interfaz.html` | Toda la interfaz: HTML, CSS y JavaScript sin librerías |
| `requirements.txt` | `mutagen` (etiquetas y carátulas) y `segno` (código QR) |
| `guiones.py` | Lee `guiones.txt`; lo usan el servidor y el conversor. `VOZ` = M3 |
| `Preparar locutor.bat` | Convierte en audio las frases nuevas o cambiadas |
| `locutor/` | `guiones.txt` (datos, editable a mano), `audios/` (generados), `ajustes.json`, `uso claude.json`, `convertir.py`, `muestras.py`, `.venv` y `modelo/` (Supertonic 3) |
| `copias/` | Copias hechas antes de cambios grandes |
| `imagen/` | `logo.png` (original de la persona usuaria, blanco sobre transparente: «EMG Records») y los iconos `icono-192.png` e `icono-512.png`, hechos a partir de él |

Datos de la persona usuaria. No borrarlos ni sobrescribirlos:

| Archivo | Qué es |
|---|---|
| `musica/` | Canciones (MP3, M4A, FLAC, OGG, OPUS, WAV). Nunca se modifican los archivos |
| `papelera/` | Canciones quitadas desde la interfaz |
| `fichas.json` | Correcciones: `{nombre de archivo: {titulo, artista, generos: []}}`. Puede quedar el formato antiguo, con `genero` como texto; se convierte al cargar |
| `generos.json` | Lista de géneros, incluidos los que no tienen canciones. Se crea al guardar el primer cambio |
| `canciones pedidas.txt` | Canciones por conseguir, una por línea. También se edita a mano |
| `clave movil.txt` | Clave de acceso del móvil. Es secreta: no mostrarla ni copiarla |
| `dispositivos.txt` | Direcciones de Tailscale que ya entraron con la clave |
| `certificado/` | Certificado HTTPS y su clave privada. Los crea y renueva el servidor. Son secretos |

**GitHub:** `.gitignore` ignora todo salvo una lista de archivos permitidos. Al crear un archivo del programa, añadirlo a esa lista. Lo personal (direcciones, nombres de equipo, preferencias) va en `CLAUDE.local.md`, que no se sube.

En esta torre hay Git desde el 27/12/2026, pero no Node, ffmpeg ni Docker. Los datos de la persona usuaria no están en Git: ahí no hay historial para deshacer cambios.

## Cómo funciona

**Emisión** (clase `Radio`)
- El servidor decide qué suena y en qué segundo va; todos los dispositivos oyen lo mismo. `emision` es un contador que cambia con cada canción emitida, y evita saltos dobles.
- Solo avanza si alguien escucha. El reproductor lo avisa con `/api/estado?oyendo=1` cada 3 segundos; sin avisos durante 10 segundos, o con `/api/parar`, se pausa y luego sigue por donde iba. `_reloj()` es la hora de la emisión: usarla en lugar de `time.time()` para calcular posiciones.
- Un móvil con la pantalla bloqueada puede dejar de avisar. Por eso, al acabar una canción, `/api/saltar` avanza aunque la emisión figure en pausa.
- Orden aleatorio (`bolsa`), con prioridad para las elegidas con «Poner» (`pedidas`).
- «Qué suena» filtra por género o artista. El filtro no se guarda al reiniciar.

**Biblioteca**
- `musica/` se revisa cada 5 segundos. El orden es por artista y luego título, sin contar acentos ni mayúsculas.
- `_catalogar()` aplica las fichas, unifica nombres equivalentes con `huella()` (Ska-P = SKA-P = skap) y da a las canciones sin género el más habitual de su artista.
- `_aplicar()` guarda los cambios y fija los géneros heredados. Sin eso, editar una canción podía cambiar el género de otra.

**Géneros**
- Una canción puede tener varios.
- En la ficha de una canción, los cambios de género se aplican por defecto a todas las del mismo artista, con una casilla para limitarlo a esa. Solo se aplica la diferencia: los demás géneros de cada canción se respetan.
- En Configuración se crean, renombran y borran géneros, y se marcan sus canciones una a una.

**Locutor** (clase `Locutor`)
- Apagado por defecto; se activa en la interfaz y se recuerda (`locutor/ajustes.json`). Apagado, la radio funciona como sin él.
- La locución va antes de su canción como una emisión aparte (`Radio.locucion`, `/locucion/<clave>`): al acabar, `_avanzar()` sube `emision` y empieza la canción. «Saltar» durante la locución salta solo la locución.
- Habla cada N canciones: presentación de la canción, si no la del artista, si no nada. Una de cada tres veces, una broma.
- Personaje: canalla y sarcástico, con bromas pesadas e ingeniosas. No inventar datos de artistas reales.
- Los guiones se escriben una vez; al emitir no se usa Claude ni internet. El conversor borra los audios de frases que ya no están. Visual C++ (Microsoft) es necesario para convertir y ya está instalado.
- **Panel de uso de Claude:** la radio no puede leer ese dato. En cada trabajo sobre el locutor, llamar a `mcp__ccd_session_mgmt__get_usage` al empezar y al acabar y escribir `locutor/uso claude.json`: `{"medido": iso, "cinco_horas": {"porcentaje", "renueva"}, "semanal": {…}}`. No usar credenciales de Claude ni direcciones no documentadas.

**Interfaz**
- En el ordenador: reproductor arriba; debajo, la biblioteca a la izquierda y «A continuación» y «Pedir una canción» a la derecha.
- En el móvil (hasta 760 px): una sección cada vez, con pestañas abajo. La sección va en la dirección (`#ver-biblioteca`) para que funcione el botón Atrás. No usar como dirección el `id` de un elemento: el navegador se desplazaría hasta él.
- El reproductor pequeño (`#mini`) aparece cuando los mandos grandes no están a la vista.
- Los filtros de la biblioteca (texto, género, artista y orden) solo cambian lo que se ve. Lo que se emite lo decide «Qué suena».

**Acceso y seguridad**
- Puerto 8765. Escucha en `127.0.0.1` y en la dirección de Tailscale (`100.64.0.0/10`), nunca en la wifi: la red Ethernet está marcada como pública en Windows. No cambiarlo a `0.0.0.0`.
- La torre entra sin clave. Los demás dispositivos entran la primera vez con el QR de «Escuchar en el móvil» y después se recuerdan por su dirección.
- HTTPS en el puerto 8766 (`PUERTO` + 1), solo en la dirección de Tailscale. Android lo exige para instalar la app. Lo abre `AccesoMovil.abrir_seguro()` con el certificado de `tailscale cert`, si los certificados HTTPS están activados en la web de Tailscale. Si no, todo sigue funcionando por HTTP. El QR usa HTTPS en cuanto está disponible.
- Se sirve el certificado directamente, no con `tailscale serve`: así se conserva la dirección real de cada dispositivo y `es_local()` sigue siendo fiable.
- La app es el manifiesto `/app.webmanifest` (en `servidor.py`) más el botón «Instalar app», que solo aparece cuando el navegador permite instalar.
- Se comprueba la cabecera `Host`, y todos los POST exigen `X-Radio: 1`. Mantenerlo en cualquier ruta nueva.
- En la interfaz, los textos se ponen con `textContent`, nunca con `innerHTML`.

## Al hacer cambios

- `interfaz.html` se lee en cada visita, pero `servidor.py` solo al arrancar. Tras un cambio hay que apagarla (Configuración → «Apagar la radio», solo desde la torre), abrir `Abrir radio.bat` y recargar la página en el móvil.
- Sin ventana, los errores van a `errores.txt`, que se vacía en cada arranque.
- No cerrar la radio si está abierta: pedir que la reinicie quien la usa.
- Probar siempre con datos y puerto aparte, nunca con los reales:

```powershell
$env:RADIO_DATOS = "$env:TEMP\radio_prueba"; $env:RADIO_PUERTO = '8799'; & '.\.venv\Scripts\python.exe' servidor.py --sin-navegador
```

- Comprobar la interfaz también en ancho de móvil (375 px).
- Las pruebas usadas hasta ahora no están en esta carpeta; se hicieron en una carpeta temporal.

## Decisiones tomadas

- App propia y ligera en vez de AzuraCast, porque es para una sola persona.
- Tailscale en vez de abrir la radio a la wifi: funciona fuera de casa y no toca el cortafuegos.
- Junto al artista salen solo sus géneros, a la izquierda; al pulsarlos se editan. Se quitó el botón «Cambiar géneros» a petición suya.

## Pendiente

- **Locutor:** hecho el 27/12/2026. Falta que la persona usuaria reinicie la radio, lo active y diga si le gustan las bromas. Hay presentación propia para 15 canciones.
- **Ideas sin decidir:** franjas por horas y un bot de Telegram propio para apuntar peticiones.
