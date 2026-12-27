<p align="center">
  <img src="imagen/icono-512.png" alt="EMG Records logo" width="220">
</p>

<h1 align="center">EMG Records</h1>

<p align="center">A personal radio station for Windows that plays your own music.</p>

Listen in the browser on your computer or phone. Every device hears the same thing at the same time.

- Library with search, genre and artist filters, and title and genre editing.
- Song queue, plus a wish list for songs you don't have yet.
- Optional radio host, with lines turned into speech on your own computer.
- Installable as an app on your phone.

The interface and the host's lines are in Spanish. No music is included: only use songs you have the right to listen to.

## Setup

1. Install [Python 3.12](https://www.python.org/downloads/) or later.
2. Copy your songs into `musica/` (MP3, M4A, FLAC, OGG, OPUS or WAV). You can also add them from the page.
3. Open `Abrir radio.bat`. The first time, it downloads two small dependencies.

The radio runs in the background at `http://127.0.0.1:8765`. To turn it off, go to **Configuración** (Settings) → **Apagar la radio** (Turn off the radio).

## On your phone

The radio uses [Tailscale](https://tailscale.com/), which connects your devices over a private network. It is never exposed to your Wi-Fi or the internet.

1. Install Tailscale on your computer and phone, using the same account.
2. On the computer, click **Escuchar en el móvil** (Listen on your phone) and scan the code.
3. To install it as an app on Android, first enable HTTPS Certificates on the [Tailscale DNS page](https://login.tailscale.com/admin/dns).

## Radio host (optional)

The host's lines are in `locutor/guiones.txt`. Turning them into speech requires a Python environment in `locutor/.venv` with the `supertonic` package, and its voice model in `locutor/modelo/`. Neither is included here. Once they are in place, open `Preparar locutor.bat`. Without them, the radio works the same, just without a host.

## Private files

The radio creates an access key, a certificate and your lists inside its folder. `.gitignore` only lets the program's own files through, so if you add a new one, include it in that list.
