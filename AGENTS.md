# Guía para agentes (y personas nuevas) — Love Bit Server (LoveRitmo)

Leé esto primero: es el mapa del repositorio, de cómo se trabaja y de dónde está documentado cada tema. El repositorio
está en español y la documentación también.

## Qué es

Un servidor privado del juego de ritmo LoveRitmo (2008), que en la plataforma se llama **Love Bit**, escrito en Python (asyncio), hecho a partir del protocolo
leído del propio cliente, con fines de preservación. Además trae herramientas y **parches en memoria** para el cliente
original, sin tocar nunca el `LoveRitmo.exe` en disco (sha256 `c9d6f39b…`, base fija 0x400000). Forma parte de la
plataforma Eñeños (Cuenta Eñeños, launcher, panel del Coordinador); también se puede usar solo.

## Reglas que no se rompen

- **Nombre**: lo que ve el jugador dice **Love Bit** (título de la ventana, franja del marco, launcher, panel).
  Los identificadores técnicos no cambian: pases `loveritmo` / `loveritmo-prueba`, carpetas, `LoveRitmo.exe`, el repositorio.
- **Nada del juego en git**: ni audio, ni tablas extraídas, ni el exe ni imágenes. Tampoco datos personales: nombres,
  rutas locales, IPs públicas ni correos. Lo controlan `herramientas/audit_release.py` y
  `pruebas/test_datos_personales.py`. Las llaves de música de Softnyx no existen (ver [documentacion/MUSICA.md](documentacion/MUSICA.md)); la de
  laboratorio `LoveRitmoLab2026` sí es pública.
- **`release-manifest.json`**: cada vez que se agrega o cambia un archivo versionado hay que regenerarlo. Lleva el
  sha256 del blob de git de cada archivo de `git ls-files` (sin él mismo), en orden, con 2 espacios de sangría y
  finales de línea **CRLF**. `.gitattributes` tiene `* -text`: se respetan los finales de línea de cada archivo, así
  que no conviertas CRLF↔LF al editar.
- **Pruebas**: `python -m unittest discover -s pruebas` (igual que la CI). Tienen que quedar verdes. Las que necesitan
  el exe o el juego se saltan solas si no están.
- **No abrir el juego ni ventanas en la pantalla de nadie sin avisar.** Para probar en vivo, lo lanza una persona o se
  le pide permiso.
- **Ramas**: `develop` = servidor de prueba, `main` = prod. La plataforma actualiza cada entorno sola desde su rama, así
  que lo que llega a `main` llega a los jugadores.

## Mapa

| Carpeta | Qué hay |
|---|---|
| `servidor/` | `main.py` (login + game server), `login/` (cuentas, tickets, Cuenta Eñeños), `juego/` (lobby, salas, modos, tienda, mensajero, parejas, Fam, música), `comun/` (protocolo, configuración, rutas), `gestion/` (puerta interna del panel y comandos de GM) |
| `cliente/` | lanzadores y **parches en memoria**: `lanzar_firmado.py` (abre el exe original suspendido, escribe los parches y lo reanuda), `apply_lab_patch.py` (arma la lista de cambios), `pantalla_libre.py`, `teclas.py`, `musica_plana.py`, `lrmarco/` (franja para mover la ventana sin bordes) |
| `herramientas/` | `music_porter.py` + `Abrir_Gestor_Musicas.bat` (importar música), `musica_plana.py`, `fabricar_setup.py` + `vorbis_cabeceras/` (donadores fabricados con libvorbis), `armar_version_cliente.py` (publicar la música plana), `live_console.py` (paquetes en vivo), `manejar_juego.py` (abrir y manejar un juego de prueba fuera de la pantalla, sin usar el mouse), `audit_release.py` |
| `analisis/` | lo leído del ejecutable: paquetes, modos, render (`analisis/pantalla/mapa_render.md`), orden de la tienda (`analisis/pantalla/tienda_orden.md`) |
| `pruebas/` | pruebas automáticas, con clientes simulados |
| `despliegue/` | Docker, compose y `LEEME.md` de la plataforma |
| `documentacion/` | toda la documentación por tema (tabla de abajo) |
| `data/`, `evidence/`, `local-media/`, `client/` | generado en cada PC, **no se sube** |

## Documentos por tema

| Tema | Documento |
|---|---|
| Qué funciona, requisitos, inicio rápido | [README.md](README.md) |
| Montar y administrar el servidor, Docker, seguridad | [documentacion/SERVIDOR.md](documentacion/SERVIDOR.md), [despliegue/LEEME.md](despliegue/LEEME.md) |
| **Música**: formato, llaves, importar, recuperar, publicar | [documentacion/MUSICA.md](documentacion/MUSICA.md) → [documentacion/LLAVES_MUSICA.md](documentacion/LLAVES_MUSICA.md), [documentacion/MUSICA_SIN_LLAVES.md](documentacion/MUSICA_SIN_LLAVES.md) |
| Cualquier resolución y proporción (parche) | [documentacion/PANTALLA_LIBRE.md](documentacion/PANTALLA_LIBRE.md) |
| Teclas de juego elegidas, como WASD (parche) | [documentacion/TECLAS.md](documentacion/TECLAS.md) |
| Pantallas del inicio (Ñ2Team, Crazy Diamond, Love Bit) a la medida de cada pantalla (parche + `herramientas/imagen_inicio.py`) | [documentacion/LOGO_INICIO.md](documentacion/LOGO_INICIO.md) |
| Bonos: horario semanal, dobladores, superpoderes, topes y lo que falta | [documentacion/BONOS.md](documentacion/BONOS.md) |
| Arreglos del cliente en memoria (`CLIENT_FIXES`) y su FF | [documentacion/ARREGLOS_CLIENTE.md](documentacion/ARREGLOS_CLIENTE.md) |
| Sin Cash: objetos de Cash en Beat ×10 (×20 si dan bonos), sin botón de cargar (parche + servidor) | [documentacion/SIN_CASH.md](documentacion/SIN_CASH.md) |
| Panel del Coordinador, GM y `.bots` | [documentacion/PANEL.md](documentacion/PANEL.md) |
| Lo hecho / lo que falta / lo que falta probar | [documentacion/HECHO.md](documentacion/HECHO.md), [documentacion/PENDIENTES.md](documentacion/PENDIENTES.md), [documentacion/PROBAR.md](documentacion/PROBAR.md) |
| Jugabilidad: puntuación, combos, sincronización y recompensas (diciembre de 2026) | [docs/correcciones-gameplay/README.md](docs/correcciones-gameplay/README.md) |
| Testers | [documentacion/GUIA_TESTERS.md](documentacion/GUIA_TESTERS.md) |

## Antes de tocar el cliente: buscar el FF

**FF** viene del framing del protocolo del cliente: cada paquete empieza con el byte `0xFF` (`FF <cmd> <len:u16>`,
ver `servidor/cifrado.py` del repositorio hermano R2beat-2013) y `FFxx` nombra un comando. Aquí el paquete es
`u16 largo | u16 id` sin ese byte, pero se usa igual: un **FF existente** es un paquete que el cliente original ya
envía o recibe, con su emisor o receptor en el exe (`analisis/paquetes/`, `analisis/modos/`).

Antes de proponer cualquier cambio al cliente:

1. Buscar exhaustivamente si ya hay un FF que lo resuelva desde el servidor: el receptor del paquete, sus campos,
   otros modos o pantallas que hagan lo mismo y las tablas `.slk` / `.ini` que el juego ya lee.
2. Distinguir y anotar con evidencia (dirección del exe, `R` o `I`): FF existente y funcional, existente pero mal
   usado, existente pero no comprendido, sin confirmar o funcionalidad realmente ausente. No concluir que falta
   por no encontrarlo en una primera búsqueda.
3. Solo si de verdad hace falta el cliente: parche **en memoria** con el método de abajo. El `LoveRitmo.exe` en
   disco nunca se modifica (sha256 `c9d6f39b…`, firma Authenticode válida). Si no se puede sin tocarlo, se
   documenta y queda pendiente de revisión del equipo.

La auditoría de 2026-12 está en [documentacion/reparacion_modos/00_AUDITORIA_GENERAL.md](documentacion/reparacion_modos/00_AUDITORIA_GENERAL.md).

## Cómo se hace un parche en memoria

Todos siguen el mismo método, para que el launcher de la plataforma (en otro repositorio) aplique **la misma lista de
cambios** sin DLL:

1. Cada sitio se verifica contra sus bytes originales antes de escribir.
2. El código nuevo va en una sección propia (`.lrlibre`, `.lrtecla`…) que se reserva con `VirtualAllocEx` en el
   siguiente múltiplo de 64 KB.
3. Se documenta en su `.md`, con direcciones, y se prueba con el emulador (unicorn) en `pruebas/`.

Modelo: `cliente/pantalla_libre.py` + [documentacion/PANTALLA_LIBRE.md](documentacion/PANTALLA_LIBRE.md). Si un cambio de estos toca
`apply_lab_patch.py`, `pantalla_libre.py`, `teclas.py` o `musica_plana.py`, hay que avisar al launcher para que
regenere su base.

## Probar en local

- `Launcher.bat`: preparación inicial (tablas y música) y lanzador de laboratorio.
- Servidor: `Iniciar_Servidor.bat`, o `python servidor/main.py --config server.json`.
- Cliente con parches:
  `python cliente/lanzar_firmado.py --cliente <copia del cliente> --server-ip 127.0.0.1 --fps vsync --interfaz libre [--musica plana] [--teclas izq=A,arr=W,der=D,aba=S,esp=Espacio] -- -windowed`
- Con Cuenta Eñeños el exe entra con un **ticket de un solo uso** en `NetSetup.ini`: hay que canjear un pase nuevo
  antes de cada lanzamiento (si no, «Revise su contraseña»).
- Los comandos de GM del chat empiezan con **punto** (`.bots 3`): la barra `/` la usa el juego para sus atajos.
  Con Cuenta Eñeños, quién es GM se asigna en el panel del Coordinador (el servidor le pregunta en `R2_CUENTAS_URL`);
  `gm_enenos` / `LR_GM_ENENOS` es solo el respaldo del laboratorio sin Coordinador.
