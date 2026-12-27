# Mi radio

Emisora de radio personal para Windows. Emite tu propia música y se escucha en el navegador del ordenador o del móvil. Todos los dispositivos oyen lo mismo a la vez.

- Biblioteca con búsqueda, filtros por género y artista, y edición de títulos y géneros.
- Cola de canciones y lista de canciones por conseguir.
- Locutor opcional, con frases convertidas en audio en tu propio ordenador.
- Se puede instalar como app en el móvil.

No incluye música. Usa solo canciones que tengas derecho a escuchar.

## Instalación

1. Instala [Python 3.12](https://www.python.org/downloads/) o posterior.
2. Copia tus canciones en `musica/` (MP3, M4A, FLAC, OGG, OPUS o WAV). También se pueden añadir desde la página.
3. Abre `Abrir radio.bat`. La primera vez descarga dos dependencias pequeñas.

La radio queda en segundo plano en `http://127.0.0.1:8765`. Para apagarla: Configuración → «Apagar la radio».

## En el móvil

Se usa [Tailscale](https://tailscale.com/), que conecta tus dispositivos por una red privada. La radio no se abre a la wifi ni a internet.

1. Instala Tailscale en el ordenador y en el móvil, con la misma cuenta.
2. En la radio del ordenador, pulsa «Escuchar en el móvil» y escanea el código.
3. Para instalarla como app en Android, activa antes «HTTPS Certificates» en la [página DNS de Tailscale](https://login.tailscale.com/admin/dns).

## Locutor (opcional)

Las frases están en `locutor/guiones.txt`. Para convertirlas en audio hace falta un entorno de Python en `locutor/.venv` con el paquete `supertonic` y su modelo de voz en `locutor/modelo/`, que no se incluyen aquí. Después, abre `Preparar locutor.bat`. Sin esto, la radio funciona igual, sin locutor.

## Archivos privados

La radio crea en tu carpeta una clave de acceso, un certificado y tus listas. `.gitignore` solo permite subir los archivos del programa: si añades uno nuevo, inclúyelo en esa lista.
