# Lo que falta probar en el juego

Estado a 10 de diciembre de 2026. Todo esto ya está programado y pasa las pruebas automáticas, pero no se ha probado con el juego. Lo que falta programar o decidir está en [PENDIENTES.md](PENDIENTES.md).

**Cómo probar:**
- Deja abierta la consola en vivo (`herramientas\live_console.py`). Cualquier petición que el servidor no conoce sale como `!!` con su número. Apúntalo.
- Para probar sin ocupar el mouse ni la pantalla: `python herramientas/manejar_juego.py` abre un juego propio fuera de los monitores, mudo, y le manda clics, teclas y fotos. Las órdenes están al principio del archivo.
- Si el juego se cierra o se queda esperando, anota qué pulsaste justo antes y la hora.
- Para dar Cash o Beat a una cuenta de prueba, usa `dar` (ver [SERVIDOR.md](SERVIDOR.md)).

Marca cada punto con `[x]` cuando funcione. Si no funciona, escribe debajo qué pasó.

---

## 1. Con un solo jugador

### Ranuras y género (con el launcher nuevo)
- [ ] Ranura vacía + Jugar → elegir **chica** → el juego ofrece crear una chica; la otra ranura, un chico.
- [ ] Ranura con personaje + Jugar → entra directo con ese personaje (el género elegido antes no cambia nada).
- [ ] Archivar un personaje desde el launcher: desaparece de la lista, la ranura queda vacía y el nombre se
  puede usar con otro personaje. Restaurarlo desde el panel lo devuelve con su ropa, monedas y amigos.

### Pantallas del inicio ([LOGO_INICIO.md](LOGO_INICIO.md))
- [ ] Con las imágenes instaladas (`herramientas/imagen_inicio.py instalar`), al abrir: Ñ2Team en negro con Softnyx,
      Crazy Diamond sobre el degradé y Love Bit con el fondo nuevo, sin deformar y con el fundido. Comparar con
      `imagen_inicio.py vista`. Probar 1024×768, 1920×1080 y una ventana de otra proporción; cambiar el tamaño mientras se ven.
- [ ] Lo mismo con la interfaz panorámica de tamaño fijo.
- [ ] Sin las imágenes nuevas: se ven las de fábrica.

### Arranque en ventana ([PANTALLA_LIBRE.md](PANTALLA_LIBRE.md#siempre-arranca-en-ventana))
- [ ] Con la pantalla completa guardada en las opciones del juego, cerrar y volver a abrir: abre en ventana, sin
      «Failed creating the Direct3D device.». Lo mismo con `UISetting.dat` renombrado.
- [ ] Desde las opciones, pasar a pantalla completa y volver a ventana.
- [ ] En una PC de 1366×768, o con 1920×1080 y la escala de Windows al 150 %: el juego abre, en ventana y sin bordes.

### Ícono de conexión ([ARREGLOS_CLIENTE.md](ARREGLOS_CLIENTE.md))
- [x] En el lobby, con el servidor local: el ícono muestra cinco barras verdes y, al pasar el mouse, dice
      «La conexión al internet es veloz.».

### Sin Cash ([SIN_CASH.md](SIN_CASH.md))
- [ ] La tienda muestra en Beat la ropa, los accesorios, los conjuntos y los generales que antes eran de Cash, a 10 veces
      el número. Comprar uno con Beat: se descuenta lo mismo que muestra.
- [ ] Lo que da bonos sale a 20 veces: «Dobla tu EXP» permanente a 288 000, una mascota con bono (Michi Blanco) a
      288 000, una sala VIP (Discoteca, permanente) a 134 400. Comprarlo descuenta eso.
- [ ] Los objetos que tenían la banda «DESCUENTO» muestran un solo precio, en Beat, sin «antes → ahora».
- [ ] VIP › «Sala de espera» lista las 22 salas en venta (con la cinta «Nuevo»), cada una con un solo precio.
- [ ] El botón Tienda del lobby muestra solo la remera y «Tienda», sin la estrella «80 %»; al pasar el mouse se aclara
      y al hacer clic baja un píxel.
- [ ] Con 0 Cash se puede comprar; sin Beat suficiente sale el aviso de falta de Beat.
- [ ] Vender uno de esos objetos: el cartel y el Beat que se suma coinciden (un cuarto del precio permanente).
- [ ] Regalar uno desde la tienda y comprar un anillo de pareja: se cobran en Beat.
- [ ] El botón «Cargar Cash» (tienda y jardín) no abre el navegador ni minimiza el juego.
- [ ] La caja «Abrir todo» sigue funcionando (su código está junto al de sin Cash en el exe).
- [ ] General › Pareja: los objetos de Cash se ven en Beat ×10 y las joyas con EXP ×20; comprar uno descuenta eso.
- [ ] General › Fam: las skins de Cash se ven en Beat ×10; comprar una descuenta eso.
- [ ] Jardín: macetas, semillas y fondos de Cash se ven en Beat ×10; comprar descuenta eso; vender suma lo que dice el
      cartel; «completar ya» cobra los corazones que muestra (1 cada 90 minutos).
- [ ] Altavoz con la opción de pago que era Cash: revisa y descuenta Beat (8800 servidor, 2400 canal). La compra rápida
      del ticket desde el chat también pide Beat.

### Bonos ([BONOS.md](BONOS.md))
- [ ] Comprar «Dobla tu EXP»: el inventario muestra 100 usos. Tras una canción de más de 30 s, la EXP sale doble y al
  volver a la sala quedan 99.
- [ ] En la sala de espera, tocar el personaje y usar un superpoder: se ve el efecto y el icono. Con uno encendido no deja
  usar otro.
- [ ] Al terminar la canción sale el panel «Super poder» con su EXP o Beat. Al volver a la sala, el icono se apaga.
- [ ] Con dos jugadores: el superpoder de uno sube el premio de los dos.
- [ ] Al llegar la hora de un bono del horario sale el aviso grande. Una canción empezada en esa hora enseña el panel
  Golden Time o BONUS y el premio sube. Al terminar la hora sale el aviso de fin.
- [ ] **Golden Time**: el panel enseña +1000, +1000 y +100 (que entren los cuatro dígitos). El nivel, el Beat y las
  estrellas suben eso, y siguen igual al volver a entrar. Quien terminó con 0 puntos no recibe estrellas.
- [ ] **Sala VIP:** al terminar sale su panel con los % del tema y el premio sube. Azotea (813), Disfruta la VIDA (1133)
  y Escuela Zombie (1134) ya se pueden elegir como sala VIP.
- [ ] **Accesorios con bono** (mascota, montura, anillo o acompañante raro): sale su panel y el premio sube. Con
  «Sala VIP +%» o «Superpoder +%», el segundo panel raro sale solo dentro de una sala VIP o con un superpoder.
- [ ] Ya se sabe que la pantalla no aplica los topes (+300 % / +150 %): el premio real sí los aplica.
- [ ] **Mascota evolutiva** puesta ([BONOS.md](BONOS.md#mascotas-evolutivas)): al terminar sale el panel de su bono con los
  % de su paso y el panel de EXP de la mascota con la EXP base de la canción; el diario la suma. Sin comida, el panel
  del bono sale y el de EXP no.
- [ ] **Comida de la mascota:** comer 1, 7 o 30 días cobra 24, 48 o 96 corazones y el saldo queda bien. El diario enseña
  el tiempo de comida y el cumpleaños (la fecha de compra). Sin corazones, sale el aviso. Al acabarse la comida sale
  el aviso y el globo.
- [ ] **Evolucionar** (solo cuando la tienda enseñe a la venta la «Evolución de mascota», 754, por 120.000 Beat): con la
  EXP del paso siguiente sale el globo; se gasta el objeto, sube el paso y cambia el modelo. Con otro jugador en la
  sala, él ve el aviso de evolución y el modelo nuevo.
- [ ] **Tiempo conectado** ([BONOS.md](BONOS.md#tiempo-conectado)): el botón de la barra de tiempo sale en el lobby al
  terminar la carga y al volver de una sala, sin que el juego se cierre. La ventana enseña el nivel y los minutos que
  faltan. A los 20 minutos, «try» sube de nivel y «present» cobra: salen sus avisos (mirar que el texto «Nivel…» se
  vea bien) y llega un correo con 100 Beat por nivel, que se recoge. El sexto regalo del día dice que el evento ya
  está completado.
- [ ] **Misiones diarias** ([BONOS.md](BONOS.md#misiones-diarias)): el icono de misiones del lobby enseña 5 diarias,
  con su nombre y su barra; al reconectar o cambiar de canal son las mismas. La lista normal sigue vacía y nada se queda
  colgado.
  - Una de «jugar N canciones» (BPM o cualquier modo): cada canción de más de 30 s sube la barra en 1, nunca 2 por
    canción. Al llegar a la meta sale «¡Quest terminado!» y la misión queda marcada.
  - Una de recolectar (WOW, Beats, globos o combos): sube lo que se juntó en la canción, sin pasar de la meta.
  - Una de figuras o de jugar con alguien de cierto nivel (con dos jugadores): cuenta cuando se cumple.
  - Cobrar: sale «Revise su recompensa en el inventario», la misión sale de la lista y el premio está en el inventario
    sin volver a entrar: la emoción, el objeto general o la prenda de 7 días (del género del personaje y que le quede);
    el Beat sube en el momento. Cobrar en la sala de espera sube también la EXP y el nivel; en el lobby, ver si se ven
    al volver a entrar. El cupón (premio de las de recolectar más difíciles) aparece al volver a entrar.
  - Renunciar a una: sale de la lista al momento (el servidor manda la lista nueva con el 297 0E: ver que la ventana la
    redibuje) y no sale otra en su lugar.
  - Quedarse conectado a las 05:00 (hora de Perú): llega la lista nueva y las de ayer desaparecen.

### Tienda e inventario
- [ ] **Duración de lo comprado:** comprar una prenda, un accesorio y un conjunto por 1 día y otro indefinido.
  - El de 1 día muestra el tiempo que le queda («0 día(s) 23 hora(s)»); el indefinido, «Período indefinido» o «Ilimitado».
  - Las dos prendas se pueden poner y guardar en el armario (con el primer arreglo, la de 1 día no se dejaba poner).
  - Igual al volver a entrar y con un regalo recibido por correo.
  - Se cobra el precio de la opción elegida.
- [ ] **Vender** una prenda, un accesorio y un conjunto desde la papelera del inventario.
  - El Beat que recibes debe coincidir con el que muestra el aviso de venta.
  - No deja vender lo que llevas puesto ni los anillos de pareja.
- [ ] **Usar un paquete de corazones** desde el inventario. Debe desaparecer y sumar los corazones.
- [ ] **Ropa desde el panel del Coordinador** ([PANEL.md](PANEL.md#la-ropa)), con el jugador conectado:
  - `item/dar` de una prenda, un accesorio y un conjunto: aparecen al momento en el inventario (2006) y se pueden
    poner y guardar en el armario. Probarlo en el lobby, en la tienda y en una sala.
  - `item/quitar` de algo que no tiene puesto: desaparece al momento (128).
  - `item/quitar` de algo puesto, `ropa/poner` y `cuerpo`: al volver a entrar se ve lo guardado.

### Diario
- [ ] **Colecciones** ([BONOS.md](BONOS.md#colecciones-diario--colección)):
  - Primera vez: el aviso «nueva colección» del lobby parpadea; al abrir Diario › Colección deja de parpadear y en la
    siguiente sesión ya no sale.
  - Con una máscara de animal en el inventario de antes: al abrir la pestaña Colección su casilla sale en color.
  - Abrir una caja 427, 499 o 695 y recoger la máscara del correo: la casilla se colorea sin volver a entrar y se puede
    seguir registrando otras (antes la segunda ya no se registraba).
  - Completar un tema (con `item/dar` del panel): sale el cartel «¡La Colección está completa!»; el botón de recompensa
    manda el correo con el unicornio, la foca o el polluelo de tu género. Pulsarlo otra vez no da nada.
  - Dejar caducar una máscara registrada: la casilla sigue en color.
  - Ver el diario de otro jugador: salen sus casillas, no las tuyas, y el juego no se cierra.
  - Con un cuerpo M3, M4, F3 o F4, el unicornio del tema 1 (no se lo puede poner: pendiente de decidir).
- [ ] **Horóscopo:** elegir sangre y signo. Gasta 1 corazón y sale el texto. Sin corazones, sale el aviso de error.
- [ ] **Tiempo de conexión:** la ventana abre con el nivel 1 y no se cierra el juego.
- [ ] **Ranking:**
  - Abre la ventana: deben salir los tres primeros de cada pestaña (nivel, popular, pareja y boda).
  - Cambia de página y de pestaña.
  - Busca a un jugador por nombre.
  - Pestaña Fam: las Fam por puntos. Pestaña de guerra: solo las Fam que han jugado alguna guerra. «Semana pasada» sale vacía la primera semana; desde la segunda, muestra la clasificación del lunes.
  - En la fila de Fam salen dos números: comprobar cuál es los puntos y cuál el nivel.
  - Desde la segunda semana, la flecha o el número de puesto anterior: comprobar que sale bien (el servidor manda el puesto de la foto del lunes, o 0 si no estaba).

### Mensajero
- [ ] **Gritar** gratis. Lo ve todo el mundo conectado, también quien grita, y el segundo grito antes de 2 minutos no sale.
- [ ] **Altavoz**, una vez con cada forma de pago:
  - El pago que era Cash, ahora en Beat: 8800 para el servidor y 2400 para el canal.
  - Corazones: 11 para el servidor y 3 para el canal, como en el juego original (la ventana muestra lo mismo).
  - Cupón.

  En los tres casos el mensaje sale para todos y se descuenta el saldo o el cupón. Sin saldo, sale el aviso de «sin Cash».

### Jardín de flores
- [ ] Comprar, plantar, regar y cosechar.
- [ ] Al cosechar, la semilla desaparece del almacén al momento.
- [ ] «Conservar semillas» la devuelve al almacén.
- [ ] El premio aleatorio llega por correo y se recoge. Hay que ver si sale demasiado o demasiado poco.
- [ ] «Completar ya» cuesta 1 corazón por hora que falta.

### Correo
- [ ] El buzón al entrar, «recibir todo» y borrar.

### Sala (solo)
- [ ] Crear una sala: la selección dice canción al azar. Al empezar suena una; en la siguiente partida, otra. Elegir una
  concreta y comprobar que se queda.
- [ ] **Barra de tiempo de un evento:** sale «No es tiempo del evento» y el botón no se queda bloqueado.

### Música
- [ ] Probar canciones del grupo que se use. La consola avisa con `musicdata_unavailable` de las que faltan en el catálogo.
- [ ] **Canciones recuperadas:** al abrir `Launcher.bat` sale una vez «Reintentando las canciones que no se recuperaron...». Después suenan Let Me Go (STEEP), SIGNAL (Phrenia), Reach the Stars y Five O Clock (JEKK) y Tree Of Life (Kellee Maize), también como música del lobby.
- [ ] **Música sin llaves** (`lanzar_firmado.py --musica plana`, ver [MUSICA_SIN_LLAVES.md](MUSICA_SIN_LLAVES.md)): suenan el lobby, la vista previa de la sala y la partida, con la duración de siempre, y la consola no muestra ningún `CS_REQ_MUSICDATA` (157). Anotar qué pasa en el tutorial.

---

## 2. Con dos jugadores

Hacen falta dos clientes, por ejemplo con Sandboxie.

### Mensajero y correo
- [ ] **Visitar a un amigo:**
  - Si está en el lobby, te lleva a su canal.
  - Si está en una sala, a esa sala.
  - Si no es tu amigo o no está conectado, no te lleva a ningún sitio.
- [ ] **Correo:** una carta, un regalo de la tienda, enviar corazones y un deseo. Al otro le llega el aviso en el momento.
- [ ] **Buzón de notas** (4.ª pestaña del buzón): un mensaje instantáneo deja una nota al destinatario, también si no estaba conectado (le sale al entrar).
  - Abrir el buzón: la nota sale con el remitente, el texto y los días que le quedan (30).
  - Marcarla y Eliminar: desaparece y no vuelve al entrar otra vez.
  - Si la nota no sale con el buzón abierto, cerrarlo y abrirlo.

### Sala
- [ ] **Listo:** el dueño pulsa empezar sin que el otro confirme: sale el aviso y puede volver a pulsar. Cada uno ve la marca del
  otro, también quien entra después. Tras una partida las marcas están apagadas en los dos.
- [ ] **Mini tienda:** ponerse una prenda propia y cerrar: los dos la ven, y sigue puesta en otra sala, tras una partida y al
  volver a entrar. Probarse una sin comprar y cerrar: los dos vuelven a ver la ropa de antes, con pelo.
- [ ] **Accesorios:** con dos o más accesorios puestos, el otro los ve bien (antes le llegaban números corridos).
- [ ] **Expulsar:**
  - El dueño expulsa al otro desde su menú y al expulsado le sale «Usted fue expulsado».
  - Si intenta volver a esa sala, no puede.
  - Un jugador que no es el dueño no puede expulsar.
- [ ] **Emociones de dos:**
  - Pedírsela al otro: debe salirle la ventana para aceptar o rechazar.
  - Si acepta, la animación de los dos la ve toda la sala. Si rechaza, sale el aviso.
- [ ] **Ropa nueva en la sala:** uno guarda otro conjunto y el otro lo ve cambiado sin salir.
- [ ] **Espectadores:**
  - Pasar a mirar y volver.
  - Jugar una partida con un espectador: no juega, pero ve la partida y los resultados.
  - El chat del espectador (el grupo del 48 no está comprobado en el cliente).
  - El dueño no puede pasar a mirar.
- [ ] **Emoción especial** (objeto de la sala de espera): se gasta el objeto y los dos ven el efecto.
- [ ] **Caja de la suerte** (2004/2005): esperar en la sala de espera (sale cada 4 a 10 minutos y se va al minuto).
  - Los dos la ven; la grande dice «Ya llegué~~!!!» en el chat.
  - El primero que la pulsa se la queda: los dos ven la animación y al ganador le sale «Recibiste Beats~~!», «Recibiste corazones~~!» o «Recibiste EXP~~!» y le suben (la experiencia, también el nivel si toca).
  - Si nadie la pulsa, se va; si se empieza la partida, también. Al volver a la sala no reaparece.

### Parejas
- [ ] **Diario de pareja:** la cara de la chica sale bien. Guardar el mensaje y las decoraciones.
- [ ] **Nivel de amor:** jugar juntos en la misma sala y ver que sube a buen ritmo.
- [ ] **Joya de pareja:** con una joya elegida en el diario y los dos en la sala, sale el panel de la joya con su % y la
  EXP de pareja ganada, y el nivel de amor sube eso mismo. Si uno no está en la sala, no sale.
- [ ] **Tienda de pareja** (General → Pareja):
  - Comprar una pose o un fondo; la ventana se cierra sin que el juego se cierre.
  - Lo tienen los dos y se puede poner en el diario.
- [ ] **Anillos de la pestaña Corazón:** comprar uno para la pareja. A los dos les llega y se activa. Hay que comprobar también la duración (día, semana, mes o permanente).
- [ ] **Bodas:**
  - Pedirla con «Gran boda» y aceptar.
  - La ceremonia sale en la sala y después aparece el diario de casados.
- [ ] **Extras de boda** (casados):
  - **Historia de amor y de boda:** avanzan jugando, se cobra la recompensa y llega el correo con los objetos.
  - **Anillo de boda:** mejora al subir de nivel de boda. Se ve al volver a abrir el diario. El nivel de boda solo se ve en el anillo: en el diario sigue saliendo el nivel de pareja.
  - **«Recuerdo infinito»:** el objeto elegido deja de caducar y el 357 se gasta.
  - **Árbol del amor:** debe contestar sin colgarse, aunque no se puede jugar (no hay agua del amor).
- [ ] **Divorcio:** pedido (el otro lo acepta) e inmediato.
- [ ] **Montar juntos e ir de la mano.** Las emociones salen escritas en el chat del otro.

### Amigo secreto
- [ ] Jugar en la misma sala hasta llenar el medidor.
- [ ] El premio llega por correo: Beat en los niveles 1 a 4 y, en el 5, el accesorio elegido (distinto para chico y chica), por un mes.

### Jardín
- [ ] **Ayudantes:** ayudar en el jardín del otro (3 veces gratis al día, después 3 corazones), aceptar o rechazar la ayuda y recoger la recompensa.

### Fam
- [ ] **Crear Fam** con el objeto «Crear Fam» (SN 1) desde la tienda. Sale «Una Fam fue creada» y el lobby la muestra.
- [ ] **Invitar** desde la Comunidad: al otro le sale la invitación. Si acepta, los dos lo ven en la lista de miembros.
- [ ] **Pedir unirse** desde el Diario y que el líder lo acepte; al nuevo le llega el correo.
- [ ] **Rangos, chat de Fam, presentación y URL:** los cambios llegan a los dos al momento.
- [ ] **«[Fam]»** junto al nombre en la sala.
- [ ] **Diario de Fam:** la pestaña de la Fam aparece, la asistencia funciona una vez al día y el tablón deja escribir y borrar.
  - Si la pestaña de la Fam nueva no aparece: el nombre de la Fam va en la ficha (554) en un sitio sin confirmar. Avísame.
- [ ] **Historia de Fam:** jugar con miembros de la Fam hasta cumplir la primera historia (crear la Fam y 10 de lo que pida). Al recoger la recompensa suben los puntos de Fam y pasa a la siguiente historia, también en la pantalla de los demás miembros.
- [ ] **Salir y expulsar**, y **disolver** cuando solo queda el líder.
- [ ] **Cambiar líder, marca y nombre** con sus objetos de la tienda (SN 23, 707 y 709).
- [ ] Al cambiar de canal, al otro le sale «Acaba de conectarse…» (puede salir en cada cambio de canal).
- [ ] **Nivel de Fam en los resultados:** dos de la misma Fam en una sala: sale el panel de Fam con el % del nivel y
  «+1 pt», y el premio sube. Con uno solo de la Fam, no sale.
- [ ] **Bonus_Fam de los accesorios:** con un accesorio que lo tenga, mirar qué enseña el panel de Fam, para saber si
  el juego lo cuenta como % o como puntos.

---

## 3. Con varios jugadores (4 a 8)

- [ ] **Salas de 8 plazas:** entrar 7 u 8 jugadores. Con la sala llena, el siguiente entra a mirar.
- [ ] **Fiesta de parejas** (modo 3) con 2 y con 4 parejas:
  - Cambiar de pareja con los botones de color.
  - No deja empezar con una pareja incompleta.
  - El marcador y el medidor de corazón se mueven.
  - En los resultados sale la compatibilidad.
  - Ajustar el medidor de corazón si se llena demasiado rápido o demasiado lento.
- [ ] **Escenario amistoso, Parejas al ataque y Salta salta** (9, 15 y 19):
  - Suben las puntuaciones y el medidor.
  - En Parejas al ataque llega el tiempo de Beat.
  - En Salta salta saltan juntos.
- [ ] **Modos de la primera tanda** (2, 4, 7, 13, 17, 18, 20, 21 y 22): la puntuación sube durante la canción y llega a los resultados.
- [ ] **Segunda tanda de modos** (4, 5, 8, 14, 23, 25, 27 y 30): ajustar el rival del torneo, las estrellas, la bomba y la eliminación tras 10 Miss. En Fiesta de encuentros, ver cuándo salen las parejas (166).
  - En Revientate bomba, nadie debe salir con el error de conexión al aparecer la bomba; tras cada explosión debe volver a salir a los 2 s, una sola vez, en el siguiente jugador; y la partida debe llegar a los resultados y volver a la sala.
- [ ] **Tercera tanda de modos** (12, 16, 20, 21 y 30):
  - Ajustar la duración de duelos y peleas, la vida del jefe y los premios.
  - En la escalera, comprobar el sentido de los carriles.
  - En la escalera, que nadie se cierre al empezar (con 2 jugadores, con más y con alguien mirando) y que se vuelva a la sala.
- [ ] **Derrota al monstruo** (30):
  - Los ataques se ven y se esquivan con WOW.
  - El Beat y los corazones no se descuentan dos veces.
- [ ] **Batalla Fam** (22):
  - Pasa de ronda.
  - Todas las canciones del grupo deben estar en el catálogo; si no, ese jugador se queda esperando.
  - **Guerra de Fam:** si cada equipo es de una Fam distinta, al terminar sale en el historial de guerras del Diario (ganada, empatada o perdida) y en el ranking de guerra. Los puntos que enseña la pantalla (50, 20 o 15) son los que suma la Fam.
  - **Partida rápida** (2040, botón de «Mi Fam», dos Fam con dos jugadores conectados cada una): cada Fam se registra con «2 vs 2»; al registrarse la segunda, al líder de la primera le sale el aviso de 10 s y pasa solo al canal «Fam batalla 1» a crear la sala; a los demás, el aviso y entran en ella. Cada Fam queda en un equipo y al acabar cuenta como guerra de Fam.
    - Cancelar antes de emparejar: sale el aviso de cancelación a los de esa Fam.
    - Mientras está registrado, el dueño de otra sala no puede empezar la partida (lo bloquea el propio juego).
    - Si el cambio de canal falla o se queda parado, avísame: es lo que menos se ha podido comprobar.
  - **Ganadores de la Batalla Fam** (470/0x18): la semana después de una guerra, la lista de ganadores muestra la temporada 1 con el nombre de la Fam y las fechas de lunes a domingo. La semana en curso no sale.

---

## 4. Desde otra PC (antes de la alfa)

- [ ] Conectar desde otra PC: puertos abiertos, cortafuegos y `server.example.json`.
- [ ] Crear una cuenta nueva siguiendo las instrucciones para testers.
- [ ] Las canciones suenan igual en las dos PC (misma versión del juego).

---

## Reglas propias que hay que ajustar jugando

Estos valores no salen del juego; los decidimos nosotros:

| Qué | Valor actual |
|---|---|
| Altavoz pagado con corazones | la décima parte del precio en Cash (88 y 24) |
| Horóscopo | 1 corazón |
| Ayudas gratis en el jardín | 3 al día; después, 3 corazones |
| Premio aleatorio del jardín | el valor de la tabla como porcentaje |
| Popularidad en el ranking | número de amigos |
| Experiencia de pareja por canción | Por el puesto de los dos y la gente en la sala (145 el 1.º … 42 el 8.º, ×0,625 con dos jugadores), más el % de Amor de la sala VIP, los accesorios, la mascota y el superpoder 351; topa en 750 |
| Puntos de Fam | +10 por asistencia al día y +1 por canción de cada miembro |
| Nivel de Fam en el premio | solo con 2 o más de la misma Fam en la sala |
| Ranking de guerra | 3 por victoria y 1 por empate |
| Sobrevivencia en equipo: espera por secuencia | 1 s (`SURVIVAL_WAIT_S`) a los de pie que faltan; después se decide sin ellos. Un sentado no abre ni cierra la secuencia de los de pie |
| Objeto «Corazón» (8:37), sin número en el nombre | 50 corazones, por costar lo mismo que el «Corazón x50» |
| Cajas de cupones «Random (Cupón de DC)» (8:435) y «Cofre al azar» (8:460) | Retiradas de la venta (`RETIRED_GENERAL_SNS` en `shop.py`) |
| Paquetes de descuento SP_ (8:389, 8:390, 8:491 y 8:492) | Retirados de la venta. Ningún premio da cupones: asistencia diaria día 4 y sellos de 3 → SP_Corazón x10 (8:336); sellos de 10 → SP_Corazón x50 (8:337); cajas de nivel 470/471/985/986 → SP_Corazón x10. El calendario del juego sigue mostrando un cupón el día 4 (su tabla) |
| Venta de ropa, accesorios y conjuntos (198) | Un cuarto del precio de la duración que tiene el objeto (de 1 día, semana, mes o indefinido), nunca el del permanente: el diálogo del juego muestra el del permanente (20-dic) |
| EXP de la mascota evolutiva por canción | la EXP base de la canción; sin comida da el bono pero no crece |
| Comida de la mascota | 1, 7 o 30 días por 24, 48 o 96 corazones (los corazones son de la tabla) |
| «Evolución de mascota» (8:754) | solo por Beat, 120.000 |
| Tiempo conectado | 5 niveles de 20 min; 100 Beat por nivel al cobrar, por correo; 5 regalos al día |
| Misiones diarias | 5 al día, cambian a las 05:00; un avance por canción; renunciar no repone; premios: 214 = 1000 EXP, 215 = 500 Beat, 216 / 217 / 218 = emoción, general o prenda de 7 días al azar |
| Caja de la suerte | cada 4 a 10 min en la sala de espera, dura 60 s; 300 Beat, 3 corazones o 100 de EXP; la grande (10 %), 10 corazones |
