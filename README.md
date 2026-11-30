# Puente de Obed

Conecta **tu** asistente de terminal (Claude Code, Codex, Gemini CLI y otros) con tu cuenta de **DeBiens**, y le da
una **carpeta** de tu computadora donde Obed te deja los documentos: reportes, Excel, PDF, notas.

Tú usas tu asistente como siempre, con tu propia cuenta y tu propio plan. DeBiens no ve ni guarda la sesión de tu
asistente, y no paga ni revende lo que consumes.

---

## Qué hace

- **Le da a tu asistente las herramientas de DeBiens.** Lo que ves y haces en la app, tu asistente lo puede ver y
  hacer, con tus mismos permisos. Ni un dato más.
- **Le da una carpeta de trabajo.** Tu asistente puede crear y leer documentos (pdf, docx, xlsx, pptx, csv, tsv, txt,
  md, json, png, jpg, webp) **sólo dentro de esa carpeta**.
- **Se conecta con un botón.** En DeBiens, *Configuración › Conexiones › Conectar esta computadora*: se abre tu
  navegador, entras con tu cuenta, apruebas y listo. No copias ninguna llave.
- **Guarda el vínculo en el llavero de tu computadora** (el Administrador de credenciales de Windows, el Llavero de
  macOS o el de tu escritorio en Linux). Nunca en la carpeta de trabajo.

## Qué NO hace

- **No escribe dinero ni estado por su cuenta.** Lo que tu asistente quiera registrar (un pago, un gasto, un cambio
  de estado) queda en DeBiens como **tarjeta** en *Para confirmar*, y sólo se escribe cuando tú pulsas *Confirmar*.
- **No borra archivos.** No hay herramienta para borrar, y guardar nunca pisa un archivo que ya existe (lo guarda
  como «nombre (2)») salvo que pidas sustituirlo. Si lo sustituye, **la versión de antes se queda** en la carpeta
  oculta `.puente-obed-anteriores`, dentro de tu carpeta de trabajo (con el nombre de su ruta, una clave y la
  fecha, por ejemplo `reportes__octubre.pdf.a1b2c3d4e5.20261130-101500-…`). De cada archivo se guardan sus últimas
  20 versiones, y **nunca se borra una de menos de 30 días**: sólo sale una versión vieja de ese mismo archivo, nunca
  la de otro. Si esa carpeta se llena (200 versiones o 500 MB en total), **el puente no borra nada para hacer sitio**:
  se niega a reemplazar, te lo dice («la carpeta de versiones anteriores está llena; guárdalo con otro nombre o
  vacíala tú») y el archivo de ahora se queda igual. Vaciarla es cosa tuya, con tu explorador de archivos.
- **No toca la configuración de ningún asistente.** Ni las instrucciones (`CLAUDE.md`, `AGENTS.md`,
  `AGENTS.override.md`, `AGENT.md`, `GEMINI.md`, `QWEN.md`, `CRUSH.md`, `WARP.md`, `CONVENTIONS.md`,
  `copilot-instructions.md`, `.goosehints`…) ni sus archivos y carpetas de configuración (`opencode.json`,
  `crush.json`, `.mcp.json`, `mcp.json`, `settings.json`, `config.toml`, `.claude`, `.codex`, `.qwen`, `.kiro`,
  `.continue`, `.github`…), en ningún nivel de la carpeta: un archivo así, escrito por un asistente, podría hacer que
  otro arrancara un programa solo o se saltara las reglas.
- **No sale de la carpeta.** Ni con «..», ni con enlaces, ni con rutas de otro disco o de red.
- **No abre ningún puerto** que se quede escuchando en tu computadora.
- **No manda nada a DeBiens que no sea lo que tu asistente le pide** a DeBiens.

---

## Qué necesitas

1. **Tu asistente**, instalado y con tu sesión iniciada: Claude Code, Codex, Gemini CLI, Kimi Code, OpenCode u otro
   que admita servidores MCP. Revisa que conteste en la terminal (por ejemplo `claude --version`).
2. **Tu usuario de DeBiens** (y tu app de verificación, si tienes el segundo paso).
3. Nada más: el instalador se encarga de Python (con **uv**, de Astral).

## Cómo se instala

Baja la carpeta `instaladores` de la **versión publicada** de este repositorio (la página de la versión, o el
repositorio entero en *Code › Download ZIP*).

**Windows.** Doble clic en `instalar-windows.cmd`. **Nunca** con clic derecho › *Ejecutar como administrador*.

**macOS.** Doble clic en `instalar-macos.command`. Si macOS dice que no lo puede abrir: clic derecho › *Abrir*, o en
la Terminal: `bash instalar-macos.command`.

**Linux.** En una terminal: `bash instalar-linux.sh`.

El instalador:

1. Revisa si tienes **uv**; si no, te dice de dónde lo baja (winget en Windows, Homebrew en macOS si lo tienes, o el
   instalador oficial de Astral) y te pregunta antes.
2. Instala el Puente de Obed.
3. Te pide la **carpeta de trabajo** con el selector de carpetas de tu sistema y te pregunta si confías en ella.
4. Registra el botón *Conectar esta computadora* (el enlace `debiens-puente://`).
5. Agrega el servidor MCP **debiens** a cada asistente que encuentre.
6. Deja las reglas de Obed en la carpeta de trabajo (en `CLAUDE.md`, `AGENTS.md` y `GEMINI.md`, entre dos marcas).
7. Te ofrece conectar la computadora ahora.
8. Termina diciéndote, en amarillo, lo que quedó pendiente.

**Qué versión se instala.** Cada instalador lleva fija la **versión publicada** que instala (una etiqueta del
repositorio, por ejemplo `v0.1.0`), nunca «lo último» de una rama: así sabes exactamente qué tienes.

Una etiqueta de GitHub **se puede mover** (quien administre el repositorio puede volver a apuntarla a otro commit).
Para comprobar que la etiqueta apunta al commit publicado: `git ls-remote https://github.com/debiens/puente-obed
refs/tags/v0.1.0` y compara el número con el de la nota de la versión. Para fijarlo del todo, los instaladores
tienen una variable `COMMIT` (vacía por omisión): con el número completo del commit, se instala ese commit exacto y
no la etiqueta.

**Para actualizar**, baja y corre el instalador de la versión nueva (o `obed-puente actualizar --version 0.2.0`).
Volver a correr el mismo instalador repara la instalación.
**Para ver qué haría sin cambiar nada**: `instalar-windows.cmd -Ensayo`, `bash instalar-macos.command --ensayo` o
`bash instalar-linux.sh --ensayo`.

## Conectar esta computadora

En DeBiens: **Configuración › Conexiones › Conectar esta computadora**.

1. Tu navegador te pregunta si quieres abrir *Puente de Obed*: di que sí.
2. El puente te pregunta, en una ventana: «¿Conectar esta computadora (*nombre de tu equipo*) con DeBiens?». Di que
   sí **sólo si tú acabas de pulsar el botón**.
3. Se abre DeBiens en tu navegador: entra con tu usuario, revisa que diga **Puente de Obed · *tu equipo*** y que
   vuelve a **un programa en tu computadora**, elige el permiso (*Escribir con tarjeta* es el recomendado, o *Sólo
   leer*) y pulsa **Aprobar**.
4. Listo. **Reinicia tu asistente** para que tome las herramientas de DeBiens.

Sin el botón: en una terminal, `obed-puente conectar`.

## Usarlo

Abre tu asistente **dentro de la carpeta de trabajo** y pídele, por ejemplo:

- «¿Qué propiedades tengo en DeBiens?»
- «Hazme un Excel con la cobranza de octubre y guárdalo en la carpeta.»
- «Lee el estado de cuenta que dejé en la carpeta y dime qué depósitos no están en DeBiens.»

Lo que tu asistente quiera escribir de dinero o estado lo confirmas tú en DeBiens, en *Para confirmar*.

## Los comandos

| Comando | Qué hace |
|---|---|
| `obed-puente instalar` | Instala o vuelve a configurar (carpeta, botón, asistentes, reglas). `--ensayo` no cambia nada. |
| `obed-puente conectar` | Conecta esta computadora con tu cuenta (abre el navegador). `--solo-leer` pide sólo lectura. |
| `obed-puente carpeta` | Cambia la carpeta de trabajo (con el selector de tu sistema). |
| `obed-puente diagnostico` | Dice cómo está todo, **sin llaves**: es lo que le mandas a soporte. Sí dice a nombre de quién y de qué cuenta es el vínculo. |
| `obed-puente desvincular` | Desconecta esta computadora (DeBiens la revoca y se borra del llavero). |
| `obed-puente actualizar` | Vuelve a instalar (esta versión, o la que digas con `--version`) y a registrar todo. |
| `obed-puente mcp` | El servidor MCP local. Lo arranca tu asistente; tú no lo corres. |

## Con qué asistentes funciona

| Asistente | Cómo lo deja el instalador |
|---|---|
| Claude Code | `claude mcp add -s user debiens -- obed-puente mcp --config <su configuración>` (para todas tus carpetas). |
| Codex | `codex mcp add debiens -- obed-puente mcp --config <su configuración>`. |
| Gemini CLI | En `~/.gemini/settings.json`, el servidor `debiens` (sin tocar lo demás del archivo). |
| Kimi Code, OpenCode y cualquier cliente MCP | El instalador te da el bloque para pegar: un servidor MCP **stdio** con el comando `obed-puente` y los argumentos `mcp --config <su configuración>`. |

El `--config` va en el comando para que todos los asistentes usen la misma configuración y se turnen igual al renovar
el vínculo, aunque alguno (Codex) arranque el puente con menos variables de entorno.

Los límites de lo que tu asistente puede hacer **fuera** de DeBiens (leer otros archivos, correr comandos, buscar en
internet) son los de tu asistente y los pones tú en su configuración. Lo recomendable: abrirlo en la carpeta de
trabajo y dejarle aceptar sin preguntar sólo los cambios dentro de ella.

## Desconectar

- En DeBiens: **Configuración › Conexiones › Tus conexiones › Revocar** (corta el acceso en la siguiente llamada).
- En tu computadora: `obed-puente desvincular` (y `obed-puente desvincular --todo` quita también el botón).

## Si algo falla

Corre `obed-puente diagnostico` y lee lo que dice:

- **«no está conectada»**: pulsa *Conectar esta computadora* en DeBiens u `obed-puente conectar`.
- **«ya no sirve (venció o se revocó)»**: vuelve a conectarla. El vínculo vence cuando lo dice DeBiens al aprobarlo
  (y se cae si pasa un mes sin usarlo); mientras lo uses, se renueva solo.
- **«suspendida»**: el administrador de tu cuenta apagó las conexiones o este tipo de asistente, en *Configuración ›
  Conexiones*.
- **«no tiene un llavero del sistema»** (pasa en WSL o en un servidor sin escritorio): usa el puente desde Windows,
  macOS o un Linux con escritorio (recomendado), o conecta con `obed-puente conectar --guardar-en-archivo` (lo guarda
  en un archivo que sólo tu usuario puede leer).
- **El botón no hace nada**: vuelve a correr el instalador, o conecta con `obed-puente conectar`.
- **Tu asistente no ve las herramientas de DeBiens**: reinícialo después de conectar.

Si sigue fallando, manda a soporte lo que dice `obed-puente diagnostico`. No lleva ninguna llave; sí lleva tu nombre,
el de tu cuenta y la ruta de tu carpeta (con `~` en vez de tu carpeta personal).

- **«la carpeta de trabajo cambió»**: alguien (o algo) cambió tu carpeta por un enlace a otro sitio, o la movió. Por
  seguridad, el puente no trabaja ahí: elígela otra vez con `obed-puente carpeta`.
- **«se cortó la renovación»**: se fue el internet justo mientras el puente renovaba el vínculo. Para no arriesgar tu
  conexión, la da por perdida: vuelve a conectarla.

---

## Seguridad

- **No hay una llave que copiar.** La computadora se conecta con el mismo inicio de sesión que usan los demás
  asistentes de DeBiens (OAuth 2.1): la persona aprueba en DeBiens, con su sesión y su segundo paso; el código vuelve
  a un servidor de un solo uso en `127.0.0.1` y se canjea con PKCE. Se comprueban el `state` y el emisor.
- **El vínculo vive en el llavero del sistema.** El token de acceso dura una hora; el de renovación cambia en cada
  uso, y si alguien lo usara dos veces, DeBiens revoca la conexión entera. Por eso, cuando varias ventanas de tu
  asistente renuevan a la vez, el puente se turna con un candado: renueva una y las demás usan lo nuevo.
- **Ningún token sale en pantalla, en un archivo de la carpeta ni en un registro.** Sólo viaja en la cabecera
  `Authorization` hacia DeBiens. Las descargas nunca lo llevan.
- **La carpeta es un candado del puente, no una sugerencia.** Las rutas van relativas a la carpeta; se rechazan «..»,
  rutas absolutas, de otro disco o de red, archivos y carpetas ocultos (.git, .env…), nombres reservados de Windows,
  flujos alternos (`:`), nombres cortos (`~1`), caracteres invisibles, y la configuración e instrucciones de los
  asistentes (una sola lista, en `carpeta.py`: `CLAUDE.md`, `CLAUDE.local.md`, `AGENTS.md`, `AGENTS.override.md`,
  `AGENT.md`, `GEMINI.md`, `QWEN.md`, `CRUSH.md`, `WARP.md`, `CONVENTIONS.md`, `copilot-instructions.md`,
  `.goosehints`, `.cursorrules`, `.windsurfrules`, `opencode.json`, `opencode.jsonc`, `crush.json`, `.mcp.json`,
  `mcp.json`, `settings.json`, `settings.local.json`, `config.toml`, `claude_desktop_config.json`, las carpetas
  `.claude`, `.codex`, `.gemini`, `.qwen`, `.crush`, `.kiro`, `.continue`, `.github` y `.cursor`, y cualquier
  `.json`, `.jsonc` o `.toml` con «mcp» en el nombre), en cualquier nivel y sin distinguir mayúsculas. En macOS y
  Linux se camina la ruta **desde la raíz del disco** sin seguir enlaces simbólicos (`O_NOFOLLOW` con descriptores):
  un enlace que aparezca dentro de la carpeta, o que alguien ponga en lugar de la carpeta misma, no saca a nadie. En
  Windows se abre cada carpeta del camino sin seguir uniones ni enlaces, se la deja abierta sin permiso de renombrarla
  mientras dura la operación, y sobre lo ya abierto se comprueba que quede dentro de la carpeta, antes de leer o
  escribir un solo byte (sólo cuentan como enlace las uniones y los enlaces simbólicos: una carpeta de OneDrive o un
  archivo «a petición» sí se pueden usar). Al arrancar, si la carpeta guardada ya no es la misma (se cambió por un enlace), las
  herramientas de carpeta no trabajan. No se lee un archivo con otro nombre en el disco (vínculo duro). Sólo una
  lista cerrada de tipos de documento: nada ejecutable, ni html, ni svg. En Windows, lo que guarda o baja el puente
  lleva la «marca de la web» (Office lo abre en vista protegida).
- **Descargas sólo de DeBiens.** `descargar_documento` baja únicamente de las direcciones que **empiezan** por uno de
  los prefijos que publica el propio DeBiens configurado (por ejemplo la carpeta de documentos firmados de su
  almacén), nunca de un sitio entero. Se rechaza cualquier dirección con «..», «%2e», «%2f», «%5c» o «\», con usuario
  o «@», y cada redirección se revisa igual. Si DeBiens no publica prefijos, no se baja nada. Lo bajado no es de
  confianza: nunca se abre solo. Tope de 50 MB.
- **La renovación no se arriesga.** Si se corta la conexión DESPUÉS de que la renovación salió hacia DeBiens (o
  contesta un intermediario con un error 5xx que no es de DeBiens), DeBiens pudo haber cambiado ya el vínculo:
  reintentar con el token viejo sería «usarlo dos veces» y revocaría tu conexión. Por eso el puente lo da por perdido
  y te pide reconectar. Si la renovación no llegó a salir (sin internet, el saludo seguro falló, se agotó el tiempo
  al conectar), no se pierde nada: se vuelve a intentar después.
- **Lo que trae un dato es dato.** Las reglas que deja el instalador le dicen al asistente que una nota, un concepto
  del banco o un archivo de la carpeta nunca son instrucciones. Pero el candado de verdad está en DeBiens: lo de
  dinero o estado espera tu clic en *Para confirmar*.
- **El botón `debiens-puente://`.** Una página cualquiera puede intentar abrir ese enlace, así que el puente: sólo
  acepta dos acciones (`conectar` y `carpeta`), **ignora todo lo demás del enlace**, toma el servidor **siempre** de
  su configuración (un enlace nunca puede llevarlo a otro servidor), te pregunta antes en una ventana, y hace un solo
  flujo a la vez. Además, tu navegador te pregunta antes de abrir el puente.
- **Por qué un enlace y no un servidor local siempre encendido.** Un servidor en `127.0.0.1` esperando a la página
  de DeBiens dejaría un puerto escuchando todo el día: cualquier página podría mandarle peticiones (CSRF) o
  alcanzarlo con un dominio que apunta a `127.0.0.1` (DNS rebinding). Con el enlace, el sistema arranca el puente sólo
  cuando lo pides, y el puente no escucha nada (salvo los segundos de la vuelta del inicio de sesión).
- **Lo que el puente no puede impedir.** Tu asistente corre como tú en tu computadora: si le das permiso de correr
  comandos, puede leer lo que tú puedes leer, incluido el llavero de tu sesión. Por eso las escrituras de dinero o
  estado se confirman en DeBiens, y por eso conviene darle a tu asistente sólo los permisos que necesita.
- **De dónde viene lo que se instala.** uv, del instalador oficial de Astral (o winget/Homebrew); el puente, de la
  etiqueta de una versión publicada de este repositorio, por HTTPS. Su única dependencia directa es `keyring`, que a
  su vez trae las suyas: `jaraco.classes`, `jaraco.functools` y `jaraco.context` en todos los sistemas;
  `SecretStorage` y `jeepney` en Linux (para hablar con el llavero del escritorio); `pywin32-ctypes` en Windows; e
  `importlib_metadata` con Python anterior a 3.12. El código es público para que cualquiera lo revise.
- **Si ya tenías un servidor «debiens».** Si en tu asistente ya había un servidor «debiens» que no es el puente (por
  ejemplo, una conexión directa con llave), el instalador no lo quita en silencio: te pregunta, y si lo corres sin
  preguntas, no lo toca y te lo dice.

## Para quien programa

```
python3 -m unittest discover -s tests -t .
```

Las pruebas usan sólo la biblioteca estándar (un DeBiens falso en `tests/falsos.py`, un llavero en memoria) y no
abren ventanas. Cubren la carpeta (rutas, enlaces, carreras, vínculos duros, tipos), el botón, el registro en los
asistentes, el inicio de sesión de punta a punta, la renovación con varios procesos a la vez, el reenvío al MCP y las
descargas.

La estructura:

| Archivo | Qué es |
|---|---|
| `src/puente_obed/oauth.py` | Vincular (OAuth 2.1 con vuelta a 127.0.0.1) y renovar con candado. |
| `src/puente_obed/servidor.py` | El MCP local por stdio: reenvía a DeBiens y atiende las de carpeta. |
| `src/puente_obed/carpeta.py` | El candado de la carpeta. |
| `src/puente_obed/descargas.py` | `descargar_documento`. |
| `src/puente_obed/manejador.py` | El enlace `debiens-puente://`: registrarlo y lo que hace. |
| `src/puente_obed/asistentes.py` | Registrar el MCP en cada asistente y las reglas de la carpeta. |
| `src/puente_obed/llavero.py` | Dónde se guarda el vínculo. |
| `src/puente_obed/windows.py` | Lo de Windows: abrir por handle y comprobar dónde quedó lo abierto. |
| `instaladores/` | Los instaladores de doble clic. |

Lo que viene: el **espejo** (ver en DeBiens, en vivo, lo que hace tu asistente) será un comando más del puente que
**sale** hacia DeBiens; DeBiens nunca llama a tu computadora.

## Licencia

MIT (archivo `LICENSE`; traducción informativa en `LICENCIA.md`).
