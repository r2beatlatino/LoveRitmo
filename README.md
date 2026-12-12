# Love Bit Server

**Love Bit** es el nombre del juego en la plataforma Eñeños (el cliente original es LoveRitmo; los identificadores técnicos siguen siendo `loveritmo`).

Servidor privado de LoveRitmo, con fines de preservación. Los servidores oficiales del juego cerraron, y este proyecto los reemplaza a partir del protocolo leído del propio cliente. Así se puede volver a jugar en línea entre amigos.

El repositorio solo contiene código. No incluye el juego, la música, las imágenes, las tablas extraídas ni datos de jugadores: cada persona usa **su propia instalación original** de LoveRitmo.

## Qué funciona

- **Login server y game server** en el mismo programa o por separado, abiertos a Internet con cuentas propias (contraseñas con scrypt) o con **Cuenta Eñeños**.
- **Entrada al juego con ticket de un solo uso**: el lanzador pide el ticket y abre el juego, que entra solo. XIGNCODE queda apagado con el interruptor del propio cliente: no se carga y no aparece su alerta.
- **Lobby compartido**: chat con antispam, ocupación de canales y ficha de otros jugadores.
- **Salas multijugador**: hasta 8 jugadores, dueño de la sala, chat, elección de canción y resultados conjuntos.
- **Personaje e inventario**: ropa, conjuntos guardados, tienda y monedas (oro, cash, puntos y corazones).
- **Mensajero**:
  - amigos con grupos, solicitudes y aviso de conexión;
  - bloqueos;
  - susurros y mensajes instantáneos;
  - perfil del diario.
- **Parejas**:
  - proponer, aceptar y romper;
  - diario de pareja;
  - nivel de pareja que sube jugando juntos;
  - juego en pareja.
- **Colgante del destino**: el cuestionario de afinidad.
- **Amigo secreto**: medidor que se llena jugando en la misma sala y premio en oro.
- **Modo local**: jugar solo en tu PC con bots y autoplay.
- **Música** ([documentacion/MUSICA.md](documentacion/MUSICA.md)): reconstrucción de las canciones del juego (también la del tutorial), importador de canciones de otros clientes y modo **sin llaves**, en el que el juego lee cada canción como un Ogg completo ([documentacion/MUSICA_SIN_LLAVES.md](documentacion/MUSICA_SIN_LLAVES.md)).
- **Teclas elegidas** ([documentacion/TECLAS.md](documentacion/TECLAS.md)): WASD u otras letras o números para jugar, sin perder las flechas ni el chat.
- **Panel del Coordinador y GM** ([documentacion/PANEL.md](documentacion/PANEL.md)): buscar jugadores, ver su ficha, monedas, nivel, apodo, avisos, desconectar, y poner bots en una sala desde el panel o con `.bots` en el chat.
- **Pantalla y FPS** (pestaña de opciones del lanzador):
  - **Pantalla libre** ([documentacion/PANTALLA_LIBRE.md](documentacion/PANTALLA_LIBRE.md)):
    - acepta cualquier resolución y proporción, la de tu monitor o el tamaño de la ventana, y la calcula en ejecución sin tablas por resolución;
    - la interfaz queda como fue hecha, en 4:3 al centro, con la escena a lo ancho y las pantallas completas (cargas, fundidos, logos) estiradas;
    - funciona en ventana o en ventana sin bordes, con una franja propia arriba para moverla.

    Por ahora se lanza con `cliente/lanzar_firmado.py --interfaz libre`. La pestaña del lanzador todavía ofrece las resoluciones fijas del HUD panorámico.
  - FPS sin límite (el juego original ya no los limita) o sincronizados con el monitor (vsync), que consume menos. En ventana, Windows los limita a la frecuencia del monitor.

El detalle de cada función, lo que falta y cómo administrar el servidor está en **[documentacion/SERVIDOR.md](documentacion/SERVIDOR.md)**. Si trabajás con un agente de IA, que empiece por **[AGENTS.md](AGENTS.md)**: ahí están el mapa del repositorio, las reglas y dónde está documentado cada tema.

## Requisitos

- Windows de 64 bits y Python 3.11 o superior con Tkinter y el comando `py`.
- Una instalación propia de LoveRitmo. Ejecutable admitido (SHA-256):
  `c9d6f39b0cd6d41cafea6f6cac479cdd3bc38b706c915c68a2adfa165e788803`
- FFmpeg, para verificar la música que se reconstruye desde tu instalación.

## Inicio rápido

Extrae el proyecto en una carpeta escribible, fuera del juego y de Archivos de programa. Luego abre `Launcher.bat` una vez: crea el entorno de Python, te pide la carpeta del juego y `ffmpeg.exe`, y prepara las tablas y la música en tu PC. No descarga contenido del juego.

| Quiero… | Abre |
|---|---|
| Montar el servidor para mis amigos | `Iniciar_Servidor.bat` (la primera vez crea `server.json`: pon tu IP pública) y `Crear_Cuenta.bat` |
| Conectarme a un servidor con usuario y contraseña | `Conectar_a_Servidor.bat` |
| Conectarme con mi Cuenta Eñeños | `Conectar_con_Cuenta_Enenos.bat` |
| Jugar solo en mi PC (bots, autoplay) | `Launcher.bat` → Lanzar juego |
| Importar o reparar música | `herramientas\Abrir_Gestor_Musicas.bat` (ver [documentacion/MUSICA.md](documentacion/MUSICA.md)) |
| Probar con varios jugadores en un PC | `herramientas\otro_cliente_sandboxie.ps1` (con Sandboxie-Plus; ver [documentacion/GUIA_TESTERS.md](documentacion/GUIA_TESTERS.md)) |

Para abrir el servidor a Internet tienes que abrir los puertos 16101, 16102 y 16103 en el firewall y en el router. Los pasos están en [documentacion/SERVIDOR.md](documentacion/SERVIDOR.md#montar-el-servidor-pc-anfitrión). El juego original nunca se modifica: se trabaja sobre una copia en `client\`.

## Carpetas

```
├─ *.bat               lo que se abre con doble clic
├─ servidor/
│  ├─ main.py          arranca el login server y el game server
│  ├─ login/           cuentas, tickets, Cuenta Eñeños, lista de servidores
│  ├─ juego/           lobby, salas, mensajero, parejas, amigo secreto, tienda
│  └─ comun/           protocolo, cifrado, configuración
├─ cliente/            lanzador, preparación y parches de la copia del juego
├─ herramientas/       consola en vivo, informes, auditoría, firewall
├─ pruebas/            pruebas automáticas
├─ despliegue/         imagen de Docker y compose de la plataforma Eñeños
├─ documentacion/      toda la documentación (empieza por AGENTS.md en la raíz)
├─ analisis/           lo leído del ejecutable: paquetes, modos, render
├─ data/               tablas generadas y bases de datos locales (no se suben)
└─ evidence/           registros y diagnósticos locales (no se suben)
```

## Desarrollo

- **Pruebas** (no necesitan el juego): `py -3 -m unittest discover -s pruebas`. Incluyen el chequeo de datos personales (`pruebas/test_datos_personales.py`).
- **Consola en vivo**: `.venv\Scripts\python.exe herramientas\live_console.py` muestra cada paquete mientras juegas. Las peticiones que el servidor aún no conoce aparecen como `!!`, y son el punto de partida para implementarlas.
- **Formatos de los paquetes**: están documentados en el código de cada módulo, con la dirección del ejecutable donde se leyó cada campo.
- **GitHub Actions**: valida cada push en Windows, con la auditoría del paquete, las pruebas y la compilación; en `main` y `develop` también corre las pruebas en Linux y arma la imagen de Docker.

## Despliegue (Docker)

En la plataforma Eñeños el servidor corre en Linux con Docker: `despliegue/Dockerfile` arma la imagen (con las pruebas adentro) y `despliegue/docker-compose.yml` la levanta. `main` es prod (16101-16103) y `develop` es prueba (17101-17103); el canje solo escucha en 127.0.0.1 y va detrás de HTTPS. Se configura con variables `LR_*`, que pisan `server.json`:

- `LR_ENTORNO` (`prod` o `prueba`), `LR_MODO`, `LR_ESCUCHA`, `LR_IP_PUBLICA` y los puertos `LR_PUERTO_LOGIN`, `LR_PUERTO_JUEGO` y `LR_PUERTO_CANJE`.
- `LR_AUTH`, `LR_PASE_JUEGO` (`loveritmo` o `loveritmo-prueba`), `LR_PORTERO_URL` y `LR_CLAVE_PUBLICA` (o `R2_CUENTAS_CLAVE_PUBLICA`).
- `LR_PROXIES`: proxies de confianza para tomar la IP real del jugador.
- `LR_PUERTO_PANEL` y `R2_CUENTAS_FICHA_INTERNA`: la puerta interna del panel del Coordinador; `R2_CUENTAS_URL` (o `LR_PERMISOS_URL`): el servicio de cuentas al que se le pregunta quién es GM (`.bots` en el chat; se asigna en el panel). `LR_GM_ENENOS` queda solo como respaldo del laboratorio sin Coordinador ([documentacion/PANEL.md](documentacion/PANEL.md)).
- `LR_TABLAS` (tablas del juego, solo lectura) y `LR_ESTADO` (bases y copias).

`GET /salud` en el puerto del canje dice si anda y cuántos jugadores hay en línea. Los pasos y el detalle están en [despliegue/LEEME.md](despliegue/LEEME.md) y [documentacion/SERVIDOR.md](documentacion/SERVIDOR.md#docker-y-la-plataforma-eñeños).

## Límites conocidos

- **Funciones sin implementar**: caja aleatoria, combinación «Lala Jackpot», agua del árbol del amor, eventos de sellos y palabras, y los modos que el juego no ha enviado nunca (batalla, bomba, cita, partida rápida e instancias). Lista completa en [documentacion/PENDIENTES.md](documentacion/PENDIENTES.md).
- **Sin probar en el juego**: mucho de lo programado solo ha pasado las pruebas automáticas; lo que falta probar está en [documentacion/PROBAR.md](documentacion/PROBAR.md). Para la alfa, ver [documentacion/GUIA_TESTERS.md](documentacion/GUIA_TESTERS.md).
- **Música**: solo se recupera el audio cuya cabecera puede reconstruirse y que FFmpeg valida. Si una canción no tiene donador, su cabecera se puede fabricar con la versión de libvorbis con que se grabó ([documentacion/MUSICA.md](documentacion/MUSICA.md)).
- **Bots, autoplay y HUD**: los bots simulan puntuaciones sin todas las reglas y el autoplay no cubre todos los modos. El HUD panorámico es experimental (4:3 por defecto): algún elemento puede quedar descolocado, sobre todo en 21:9.
- **Errores de preparación**: se guardan en `evidence/setup-error.log`. Los diagnósticos exportados pueden contener nombres y rutas locales; revísalos antes de compartirlos.

## Publicar el código

Sube solo el contenido limpio del repositorio. `python herramientas/audit_release.py` comprueba que no se hayan colado recursos del juego ni datos personales. No subas `client`, `local-media`, `evidence`, `.venv`, `local_settings.json`, `server.json` ni las bases de datos de `data/`.

El proyecto no descarga ni redistribuye el ejecutable original. Las dependencias de terceros conservan sus licencias.

## Licencia

El código de este repositorio se publica con la **GNU Affero General Public License v3.0** ([LICENSE](LICENSE)). Copyright © 2026 Eñeños Team.

- Puedes usarlo, copiarlo, cambiarlo y compartirlo, también para montar tu propio servidor.
- Si cambias el código y lo repartes, o **montas con él un servidor al que se conectan otras personas**, tienes que ofrecer a esos jugadores el código fuente de tu versión con la misma licencia (sección 13).
- Se ofrece sin ninguna garantía.

La licencia cubre solo el código del proyecto. LoveRitmo, su ejecutable, su música, sus imágenes y sus tablas son de sus dueños y no forman parte del repositorio ni de esta licencia.
