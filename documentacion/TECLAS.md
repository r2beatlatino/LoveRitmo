# Teclas de juego elegidas (parche en memoria)

El jugador elige en «Ajustes del juego» qué tecla hace **Izquierda, Arriba, Derecha, Abajo y Espacio**: flechas, letras A–Z, números 0–9 o Espacio, sin repetir. Las flechas y el Espacio originales **siguen andando**. Vale para todos los modos de notas: Classic (y los que lo usan), Nonstop, Jump, Audition y Monstruo.

No hace falta Frida ni una DLL: son **datos** (11 sitios con sus bytes originales y una sección nueva, `.lrtecla`) que se escriben en el exe suspendido, igual que la pantalla libre. El código está en [`cliente/teclas.py`](../cliente/teclas.py).

## Dónde lee el cliente las teclas de juego

- No usa DirectInput ni `GetAsyncKeyState` para jugar.
  - El teclado de DirectInput (0x9dcc60) se crea, pero las notas no lo leen.
  - `GetAsyncKeyState` (0x4211f2) solo cuenta cuánto se mantiene Ctrl.
  - `GetKeyboardState` solo mira Bloq Num para convertir el teclado numérico en flechas (0x9dce20).
- La ventana pasa los mensajes por un **enrutador** (objeto en `[0xd95344]`, procedimiento 0x9dd100). Cada suscriptor recibe `(hwnd, msg, wParam, lParam)` y el último que se suscribió recibe el mensaje primero.
- Cada controlador de notas se suscribe a `WM_KEYDOWN`/`WM_KEYUP` con dos funciones. Las dos indexan con el VK (`wParam`) una tabla de 256 «KeyProc»: las flechas, el Espacio, Inicio, RePág, AvPág, Fin y Borrar tienen su KeyProc; el resto, una nula.

| Controlador | Baja | Suelta | Tabla (apretada / KeyProc) |
|---|---|---|---|
| `CKeyNoteController` (Classic y otros) | 0x907dba | 0x907ded | +0x41 / +0x141 |
| `CKeyNoteController_Nonstop` | 0x908f80 | 0x908fa1 | +0x49 / +0x149 |
| `CKeyNoteController_Jump` | 0x90adfa | 0x90ae1b | +0x4e / +0x14e |
| `CKeyNoteController_Audition` | 0x90d15a | 0x90d17e | +0x9c / +0x19c |
| `CMonsterKeyNoteController` | 0x90ec05 | 0x90ec38 | +0x42 / +0x142 |

El lanzador con Frida cambiaba el `wParam` de los cuatro primeros pares, pero no el de Audition. Este parche cubre los cinco.

**`KeyMacro.kif` no tiene que ver.** Son 10 frases de chat de 40 bytes cada una («Hola! Encantado…», «Bye Bye»…), que carga `CGameHelperInfo`. El cliente no guarda las teclas de juego en ningún archivo.

## Qué se parchea

1. **Diez sitios**, uno por función: donde cada una lee el VK (`mov reg, [esp+0xc]` y la instrucción que sigue) se pone un salto a `.lrtecla`. El código de la sección lee el VK, lo traduce con la tabla y rehace las instrucciones desplazadas.
   - **Baja:** traduce solo si ningún control de la interfaz tiene el foco (`[0xd9699c] == [0xd968f8]`). Con el cuadro del chat activo, la tecla llega tal cual: se escribe la letra y no se toca ninguna nota.
   - **Suelta:** traduce siempre. Si no, una tecla podría quedar apretada para el controlador.
2. **Autofoco del chat** (0x4129a2, `CChatForm`, `WM_KEYDOWN`). Al apretar una letra A–Z, el chat se lleva el foco. En la partida le robaría la W de WASD al juego. Ahora no se lo lleva solo si se cumplen las dos cosas:
   - la tecla está reasignada;
   - hay un controlador de notas suscripto a `WM_KEYDOWN` (se recorre la lista del enrutador con su `map::find`, 0x403fcf).

   No depende del orden de los suscriptores.
3. **La sección `.lrtecla`** (solo lectura y ejecución, 654 bytes):
   - desplazamiento 0: la **tabla de 256 bytes**. Vale `tabla[i] = i`, salvo `tabla[VK de la tecla elegida] = VK de la acción`;
   - desplazamiento 0x100: el código.

Las 11 direcciones con sus bytes originales están en `SITIOS` y `CHAT` de `cliente/teclas.py`. Se verifican antes de escribir: si no coinciden, no se aplica nada.

VK de las acciones: Izquierda 0x25, Arriba 0x26, Derecha 0x27, Abajo 0x28, Espacio 0x20. VK de las teclas: A–Z son 0x41–0x5A y 0–9 son 0x30–0x39 (los de arriba de las letras, no los del teclado numérico).

## El chat

- **Fuera de la partida** no hay ningún controlador de notas suscripto, así que los sitios parcheados ni se ejecutan. Escribir «a» en el chat del lobby o de la sala no mueve nada.
- **En la partida:**
  - Las teclas elegidas juegan y no abren el chat.
  - Una letra sin asignar abre el chat como siempre.
  - Si el chat tiene el foco (se lo hizo clic), las letras se escriben y no juegan. Las flechas siguen jugando, como en el original.

## Cómo se prueba en vivo

```
python cliente/lanzar_firmado.py --cliente <carpeta del cliente> --teclas izq=A,arr=W,der=D,aba=S,esp=Espacio -- -windowed
```

- Se combina con las otras opciones (`--interfaz libre`, `--sin-bordes`, etc.).
- Las acciones son `izq`, `arr`, `der`, `aba` y `esp` (o `izquierda`, `arriba`, …).
- Las teclas son `A`–`Z`, `0`–`9`, `Izquierda`, `Arriba`, `Derecha`, `Abajo` y `Espacio`, sin distinguir mayúsculas.
- Las acciones que no se nombran quedan como están.
- Si una tecla se repite, el lanzador se niega a arrancar (`validate_bindings`).
- Con las flechas por defecto no se escribe nada.

## Qué tiene que mandar el launcher

El launcher aplica la misma lista que genera `apply_lab_patch.patch(..., teclas=...)`. `lanzar_firmado.parches_en_memoria(..., teclas=...)` la devuelve como `(tramos, bloques)`. Para verla en JSON:

```
python cliente/teclas.py <ruta al LoveRitmo.exe original> --teclas izq=A,arr=W,der=D,aba=S
```

Esto imprime los 11 sitios (`address`, `before`, `after`) y la sección (`section`, `address`, `size`, `table_address`, `bytes`).

- **Entrada desde los ajustes:** `{"left": "A", "up": "W", "right": "D", "down": "S", "space": "Espacio"}`. Es el mismo formato de `cliente/key_bindings.py` (`validate_bindings`): las cinco acciones y sin teclas repetidas.
- **Si las cinco son las de siempre:** no se escribe nada.
- **Si no:**
  1. Dar permiso de ejecución y escritura (`VirtualProtectEx`) al hueco **0xCAE500**, que es memoria del propio exe. No se reserva memoria nueva: ver [dónde van los bloques](PANTALLA_LIBRE.md#dónde-van-los-bloques-en-la-memoria).
  2. Escribir ahí los `bytes` del bloque.
  3. Escribir los 11 sitios, comprobando antes los `before`.
- **Para parametrizar sin regenerar:** con la VA fija, el código y los 11 sitios no cambian con las teclas. Solo cambian los **256 bytes de la tabla**, al principio de la sección: `tabla[i] = i` y, por cada acción, `tabla[VK de su tecla] = VK de la acción`.

## Riesgos y lo que falta probar en vivo

- **El foco:** se supone que en la partida el foco está en «ninguno». Si el foco queda en el cuadro del chat (por ejemplo, porque se escribía en la sala justo antes de empezar), las teclas elegidas no juegan hasta que el chat pierda el foco. No se verificó cómo se le saca (¿un clic fuera?, ¿Esc?, ¿Enter al enviar?). Las flechas sí juegan.
- **Otros usos de las letras:** si la partida usa una letra o un número para otra cosa, esa función sigue andando además de la nota. No se encontró ninguno: los únicos suscriptores de `WM_KEYDOWN` son los cinco controladores, el chat y el minijuego de la boda (flechas).
- **El modo de 8 teclas** (Inicio, RePág, AvPág y Fin; en Monstruo, el teclado numérico) no se reasigna: sigue en sus teclas.
- **Audition no estaba en el lanzador con Frida.** Está verificado en el emulador, pero no en vivo.
- **Lo verificado:** las pruebas (`pruebas/test_teclas.py`) ejecutan las diez funciones parcheadas y el autofoco del chat en un emulador x86 (unicorn) con un controlador y un enrutador falsos. En el juego (16-dic, Clásico, con WASD): las cuatro letras llegan como flechas, las flechas y el Espacio siguen andando, una letra sin asignar abre el chat y en el lobby se escribe normal.
