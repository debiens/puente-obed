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
repositorio, por ejemplo `v0.2.0`), nunca «lo último» de una rama: así sabes exactamente qué tienes.

Una etiqueta de GitHub **se puede mover** (quien administre el repositorio puede volver a apuntarla a otro commit).
Para comprobar que la etiqueta apunta al commit publicado: `git ls-remote https://github.com/debiens/puente-obed
refs/tags/v0.2.0` y compara el número con el de la nota de la versión. Para fijarlo del todo, los instaladores
tienen una variable `COMMIT` (vacía por omisión): con el número completo del commit, se instala ese commit exacto y
no la etiqueta.

**Para actualizar**, baja y corre el instalador de la versión nueva (o `obed-puente actualizar --version 0.2.0`).
Volver a correr el mismo instalador repara la instalación. Baja el instalador **cada vez** desde DeBiens: uno
viejo (el que se quedó en Descargas) instala la versión vieja; desde la 0.3.2, el instalador te avisa si DeBiens
ya ofrece una más nueva. Si el chat de Obed estaba abierto, el instalador lo cierra antes y lo vuelve a abrir al
final, ya con la versión nueva.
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

### Si tienes varias apps de DeBiens (una administradora y tu familia, con el mismo correo; 0.3.3)

Al aprobar, DeBiens pregunta **a qué apps entra** esta computadora: *Todas tus apps* (la recomendada), *Sólo ésta* o
las que marques. Es **un solo vínculo por computadora y persona**:

- La app en la que apruebas queda como la **activa**: ahí entra tu asistente sin decir otra cosa y ahí atiende el chat
  de Obed de esta computadora. Para que el chat atienda otra de tus apps, en esa app pulsa **Atender aquí** (en la
  ventana de Obed) o **Usar aquí** (Configuración › Conexiones). Lo cambias tú en DeBiens; tu asistente no puede.
- Tu asistente ve tus apps con la herramienta `mis_apps` y trabaja en otra pasando `app` en cualquier herramienta. Cada
  llamada trabaja en **una sola** app y cada respuesta empieza con `[App: …]`.
- Le quitas una app o lo revocas en todas en Configuración › Conexiones. Para varias apps dura **90 días** como mucho.
- `obed-puente diagnostico` dice a qué apps entra («abre tus apps: …, la activa»).

## Usarlo

Abre tu asistente **dentro de la carpeta de trabajo** y pídele, por ejemplo:

- «¿Qué propiedades tengo en DeBiens?»
- «Hazme un Excel con la cobranza de octubre y guárdalo en la carpeta.»
- «Lee el estado de cuenta que dejé en la carpeta y dime qué depósitos no están en DeBiens.»

Lo que tu asistente quiera escribir de dinero o estado lo confirmas tú en DeBiens, en *Para confirmar*.

## El chat de Obed en DeBiens

Con `obed-puente espejo` abierto, **la ventana de Obed en DeBiens maneja a tu asistente en esta computadora**
(Claude Code; Codex también). Tú escribes en DeBiens; tu asistente trabaja aquí, en tu carpeta de trabajo y con tu
cuenta; y en DeBiens ves lo que va diciendo y haciendo, paso por paso.

**Cómo se usa.**

1. La computadora tiene que estar conectada (*Conectar esta computadora*) y con su carpeta de trabajo elegida.
2. En una terminal: `obed-puente espejo`. Dice «Conectado con DeBiens. Esperando pedidos de la ventana de Obed…
   (Ctrl+C para salir)». Déjala abierta.
3. Escribe en la ventana de Obed en DeBiens. En la terminal verás «▶ Pedido: …» cuando empieza y «■ Terminado»
   cuando acaba.
4. Para cerrar: **Ctrl+C**. Lo que esté corriendo se detiene y DeBiens marca esta computadora fuera de línea.

**Sin terminal, desde DeBiens.** Si conectas la computadora con el botón *Conectar esta computadora* (también está en
la propia ventana de Obed), al terminar queda abierto el chat en segundo plano y la ventana de Obed sigue sola. Si la
computadora ya estaba conectada pero el chat está cerrado, la ventana de Obed ofrece *Abrir el chat en tu
computadora* (el enlace `debiens-puente://espejo`): el puente te pregunta aquí, con el servidor y la carpeta de tu
configuración, y lo abre sin terminal. En segundo plano escribe lo que haría en la terminal en `espejo.log` (en su
carpeta de configuración; nunca tokens ni llaves) y se cierra solo tras 12 horas sin pedidos. Para cerrarlo:
`obed-puente espejo --parar`. `obed-puente diagnostico` dice si está abierto.

Sólo puede haber uno abierto por computadora (un segundo se niega). En la misma carpeta de trabajo corre **un pedido a
la vez** (así la revisión de la configuración de uno no ve a medias lo que escribe el otro); los demás esperan su turno
(hasta cuatro) y la terminal lo dice.

El puente **no abre ningún puerto**: es él quien sale hacia DeBiens y le pregunta si hay algo que hacer. DeBiens
nunca llama a tu computadora.

**Las dos maneras.**

- **Con tu suscripción.** Tu asistente usa la sesión que abriste con tu cuenta (entrar con `claude`, o
  `codex login`). Para que no use otra cosa, el puente le quita del entorno cualquier llave de API
  (`ANTHROPIC_API_KEY`, `OPENAI_API_KEY`, `CODEX_API_KEY`, `ANTHROPIC_AUTH_TOKEN`).
- **Con tu llave de API.** Guárdala una vez: `obed-puente llave anthropic` (para Claude Code) u
  `obed-puente llave openai` (para Codex). Te la pide sin que se vea en pantalla, revisa que tenga la forma de una
  llave y la guarda donde vive el vínculo: el llavero del sistema (o el archivo protegido, si conectaste con
  `--guardar-en-archivo`). Sólo se pone en el entorno de tu asistente mientras corre un pedido.
  `obed-puente llave anthropic --quitar` la borra. `obed-puente diagnostico` dice si está guardada, nunca la llave.

**Lo que nunca sale de tu computadora.** La sesión de tu asistente, tu llave de API y el vínculo con DeBiens. Antes de
mandar a DeBiens lo que tu asistente dice y hace, el puente cambia por «‹oculto›» lo que **reconoce** como credencial:

- lo que conoce por su valor exacto: tus llaves guardadas con `obed-puente llave` (aunque uses la suscripción), los
  tokens del vínculo y los de la sesión de tus asistentes en esta computadora (`auth.json` de Codex y
  `.credentials.json` de Claude Code);
- lo que tiene forma de credencial: llaves de Anthropic (`sk-ant-…`), de OpenAI (`sk-…`), de Google (`AIza…`) y de AWS
  (`AKIA…`); tokens de DeBiens, de GitHub, de GitLab (`glpat-`), de Slack, de npm (`npm_`), de Hugging Face (`hf_`) y
  de SendGrid (`SG.…`); JWT; llaves privadas; `"access_token": "…"` (y refresh e id); `NOMBRE_KEY=valor` (y TOKEN,
  SECRET, PASSWORD, PASSWD; en minúsculas, password, secret, api_key y parecidos); el usuario y la clave dentro de una
  dirección (`https://usuario:clave@…`); y cualquier cadena larga de letras y números mezclados (por eso un código
  largo, como un hash, también sale oculto).

Lo que no tenga ninguna de esas formas no se reconoce: no le pidas a tu asistente que lea en el chat un archivo con
secretos. DeBiens tampoco recibe el número de la conversación de tu asistente.

**Lo que sí ve DeBiens.** Lo que tu asistente dice, cada paso que da (por ejemplo «Leer reportes/octubre.md» o
«Correr: ls») y un resumen de lo que le devolvió (hasta 4,000 caracteres por paso). Es decir: **si tu asistente lee
un archivo o corre un comando, el principio de lo que leyó o de lo que contestó el comando se ve en DeBiens.** Lo
de la carpeta de trabajo es tuyo; no le pidas a tu asistente que lea en el chat lo que no quieras ver ahí.

**Los permisos.** Claude Code pide permiso para lo que en la terminal te preguntaría (correr un comando, tocar algo
fuera de la carpeta, entrar a una página). La pregunta aparece en DeBiens **con el pedido entero y tal cual**: el
comando completo y cada dato que lleva (incluido si pide salir de su aislamiento); en un permiso no se oculta nada,
porque lo que apruebas tiene que ser lo que corre. Contestas:

- **Permitir**: sólo esta vez.
- **Siempre en este chat**: para lo que no es un comando, esa herramienta. Para un comando no se ofrece.
- **No**: tu asistente sabe que no lo permitiste y sigue sin eso.

Sin respuesta en 15 minutos, es «No». El puente lo niega **sin preguntar** si el pedido no se puede enseñar tal cual:
si pasa de 20,000 caracteres, si lleva algo que el puente reconoce como credencial (de la lista de arriba: también un
`NOMBRE_KEY=…` o un `password: …`) o si lleva caracteres que no se ven (de control, de ancho cero, que voltean el texto,
etiquetas, rellenos o el blanco de braille: la misma lista que usa DeBiens, y en la duda, se niega). Te lo dice en la
terminal, y tu asistente sabe por sus reglas que un comando con un secreto se niega.

Qué **no** te pregunta depende del modo de permisos que elijas en DeBiens (abajo, «Modelo, esfuerzo, permisos y
carpeta»): con ★ «Preguntar cada vez», nada de la computadora corre sin tu respuesta; con «sólo lee», leer la carpeta;
con «editar en la carpeta», también cambiar archivos **dentro** de ella. Usar las herramientas de DeBiens no pregunta
en ningún modo (lo de dinero o estado igual espera tu clic en *Para confirmar*). **Un comando pregunta siempre**, en
todos los modos (desde la 0.3.0 también los que Claude Code daría por seguros, como `ls`, `cat`, `mkdir` o `cp`).

**El modo restringido de Claude Code.** El puente lanza tu Claude Code, sin modificarlo, en su modo restringido
(`--restricted`): sus herramientas de archivos quedan **dentro de la carpeta de trabajo**, no carga la configuración de
tu usuario ni la que haya en la carpeta (así, un archivo de configuración o unos ganchos que un pedido anterior
hubiera dejado en la carpeta no corren solos en el siguiente), y escribir configuración, git o herramientas también te
pide permiso en DeBiens. Las reglas de Obed para el chat van aparte, en la carpeta de configuración del puente
(`espejo-reglas-<modo>.md`, una por modo de permisos), no en la carpeta de trabajo, donde tu asistente escribe. Además va sin habilidades ni comandos
«/» (`--disable-slash-commands`: un pedido que empieza con «/» es sólo texto) y con prohibido escribir la
configuración de los asistentes en la carpeta (la misma lista que niegan las herramientas de carpeta, con
`--disallowedTools` y con un archivo de `--settings` en la configuración del puente, `espejo-permisos-<modo>.json`,
que además dice qué pregunta en ese modo y apaga el modo automático). Hace falta un Claude Code
reciente: si el tuyo no tiene alguna de estas opciones, el pedido termina diciéndote que lo actualices
(`claude update`).

**La cuarentena.** El puente lleva una foto de la configuración de asistentes que hay en tu carpeta de trabajo
(`CLAUDE.md`, `AGENTS.md`, `.claude/`, `.codex/`, `.vscode/`, `.mcp.json`… la lista de abajo, en cualquier nivel, y
lo de git que corre solo o decide adónde sube un `git push`: ver abajo): de cada archivo, su tamaño, sus fechas y una
huella de su contenido (cambiar el contenido sin cambiar el tamaño ni la fecha no la engaña). Lo que
tu asistente (Claude Code o Codex) cree o cambie ahí lo **mueve** al terminar a `.puente-obed-cuarentena/<fecha>/`, con
un nombre que ya no tiene efecto (`….cuarentena`) y sin borrar ni pisar nada, y te lo dice en DeBiens. Si era un
archivo de reglas (`CLAUDE.md`, `AGENTS.md`, `GEMINI.md`), vuelve a poner las reglas de Obed. La foto se guarda en la
configuración del puente (`espejo-fotos.json`) y se compara también **al empezar cada pedido y al abrir el chat**: si el
puente se cerró a mitad de un pedido, o si algo cambió esa configuración entre un pedido y otro (también tú o tu
editor, por ejemplo VS Code en `.vscode/`), va igual a cuarentena. Se recorre sin seguir enlaces: si una carpeta del
camino se cambia por un enlace, el puente no lo sigue, no trae nada de fuera y te avisa.

Con git, dentro de cada `.git` el puente vigila todo archivo cuyo nombre empiece con `config` (`config`,
`config.worktree`…), `commondir` y `gitdir`, todo lo de `hooks/`, `remotes/` y `branches/`, y recorre con esa misma
regla `modules/` y `worktrees/` (cada submódulo y cada árbol de trabajo es otro git: un `fsmonitor` en la configuración
de un submódulo corre con tu `git status`; y como un submódulo o un árbol se puede llamar «logs» o «info», ahí sólo se
dejan fuera los objetos, referencias y bitácoras de lo que de verdad es un git, y aun así se mira si dentro hay otro);
no entra a objetos, referencias ni bitácoras. Todo eso, nuevo o cambiado,
va **siempre** a cuarentena. Los ganchos de ejemplo (`hooks/*.sample`, que git nunca corre) no cuentan. La única
excepción es el `.git/config` de un repositorio: si sólo cambió en **remotos de red, ramas o datos de usuario** (lo que hacen `git remote add` o `git push -u`) **se queda** en
su lugar, para no dejar el repositorio sin remotos. «De red» quiere decir que la dirección de cada remoto (`url` y
`pushurl`) es `https://`, `http://`, `ssh://`, `git://` o `usuario@servidor:ruta` hacia **otra** computadora; una
**ruta de tu computadora** (`./algo`, `../r`, `C:/r`, `file://…`) **no**, ni un servidor que sea esta misma
computadora (`localhost`, `127.0.0.1`, `::1`, `0.0.0.0` o su nombre, también con `.local`): ahí `git push` correría
los ganchos de un repositorio de aquí, fuera de toda caja. (Lo que el puente **no** reconoce como local: un nombre de
internet que apunta a 127.0.0.1, como `lvh.me` o `nip.io`, y la dirección de tu computadora en tu red, como
`192.168.1.20`; para no preguntar a la red cada vez, esos no se revisan.) Y una rama sólo puede apuntar (`remote`, `pushremote`) a un remoto definido en ese mismo archivo, nunca a
«.» ni a una ruta. Si cambió en cualquier otra cosa (`core.hooksPath`, `core.fsmonitor`, `core.sshCommand`,
`core.pager`, `core.editor`, los `uploadpack`/`receivepack`/`proxy` de un remoto, `http.*`, `credential.*`,
`url.*.insteadOf`, alias, filtros, `include`…), o en algo que el puente no entiende, va a cuarentena: devuélvelo a mano
si era tuyo. Se quede o no, la nota de DeBiens (y la terminal) dice **qué remotos cambiaron**, antes → después. (Las
formas viejas de los remotos, `.git/remotes/` y `.git/branches/`, las usa todavía `git push <nombre>` y nadie las usa
hoy: por eso van siempre a cuarentena.) Lo de `.vscode/` siempre va a cuarentena (sus tareas y ajustes pueden correr
cosas al abrir la carpeta).

Si la carpeta de trabajo **no se puede revisar entera** (más de 100,000 archivos y carpetas, más de 24 niveles, o una
carpeta que no se deja leer), o algo no se pudo poner en cuarentena, **el chat no corre pedidos** hasta que lo
arregles (te lo dice en DeBiens y en la terminal). Aun así, el puente revisa directamente los nombres de la lista en la
raíz de la carpeta y lo de `.git`, y aísla lo que haya cambiado ahí; pero en lo demás **puede haber configuración nueva
activa** que no alcanzó a ver. Por eso conviene una carpeta de trabajo sólo para DeBiens, sin proyectos grandes
dentro.

Esto reduce mucho que lo que deje un pedido le dé órdenes al siguiente (o a tu asistente en la terminal), pero no lo
garantiza: el puente sólo vigila los nombres de esa lista, y lo demás de la carpeta es tuyo y de tu asistente.

**Comandos: ninguno (recomendado) o con tu permiso.** Por omisión el chat **no deja correr comandos ni abrir
páginas**: tu asistente lee y escribe en tu carpeta de trabajo y usa DeBiens (que también genera documentos, como el
Reporte al Comité o un estado de cuenta, y el puente los baja a tu carpeta). Si los necesitas (por ejemplo, para que haga
un Excel o un PDF con código), se encienden **aquí, en tu computadora**: `obed-puente comandos si`. Entonces los comandos y
las páginas te piden permiso en DeBiens (salvo los que Claude Code da por seguros, de arriba), y Codex se ofrece (él
no pregunta: corre los suyos en su caja de arena). `obed-puente comandos no` los apaga; `obed-puente comandos` dice cómo están; `obed-puente espejo --sin-comandos`
los apaga sólo esa vez. Por qué se encienden aquí y no en DeBiens: quien se hiciera de tu sesión de DeBiens podría
pedirle cosas a tu asistente y contestar sus permisos; sin comandos, lo más que alcanza es tu carpeta de trabajo.

**El apagado de la plataforma.** DeBiens puede apagar los comandos del chat para todos, de emergencia. Mientras estén
apagados, los pedidos corren **sin comandos** aunque aquí los tengas encendidos, y un pedido para Codex se rechaza
diciendo por qué; la terminal lo dice («La plataforma apagó los comandos del chat»). Lo de esta computadora no
cambia: cuando DeBiens los vuelve a encender, manda otra vez lo que tengas en `obed-puente comandos`. Encenderlos
sólo se puede aquí; apagarlos, aquí o desde DeBiens.

**Detener.** El botón *Detener* de DeBiens es como pulsar Esc en la terminal: tu asistente corta lo que hace. Si a
los 5 segundos no paró, el puente lo cierra junto con todo lo que había lanzado. Lo hecho hasta ahí queda. Y cuando tu
asistente termina (detenido o no), en macOS y Linux el puente cierra también lo que él haya dejado corriendo (su grupo
de procesos); si algo se escapó del grupo y no suelta la salida, el puente deja de esperarlo a los 10 segundos.
**En Windows** esto último todavía no: lo que tu asistente deje corriendo al terminar sigue vivo (se cerraría con un
*Job Object*, que el puente aún no usa); *Detener* sí cierra el árbol mientras tu asistente sigue vivo.

**Cómo se sigue una conversación.** Cada chat de DeBiens es una conversación de tu asistente: el siguiente mensaje
del mismo chat sigue donde se quedó (`--resume`). Qué conversación va con qué chat lo anota el puente **en esta
computadora** (en su carpeta de configuración, `espejo-sesiones.json`, las últimas 500). Si cambiaste la carpeta de
trabajo o de asistente, empieza una conversación nueva y te lo dice («Tu asistente empieza sin recordar lo anterior:
cambió la carpeta.»). Una conversación de Claude Code también la puedes seguir en la terminal, dentro de la carpeta:
`claude --resume`.

**Codex.** Codex no pide permisos: corre con `--sandbox workspace-write`, o sea que **sólo puede cambiar archivos
dentro de la carpeta de trabajo** y sus comandos corren en su caja de arena, sin internet. Por eso no verás botones de
permiso (el puente te lo recuerda al empezar cada conversación) y por eso **sólo se ofrece con los comandos
encendidos**: si DeBiens manda un pedido para Codex con los comandos apagados, el puente lo rechaza.

Codex también lee su propia configuración (`~/.codex/config.toml`, o la de `$CODEX_HOME`) y la del proyecto, dentro
de la carpeta de trabajo (`.codex/config.toml`). Si en alguna le das más de lo que el chat permite —**otros servidores MCP** además de `debiens`, **más carpetas para escribir**
(`writable_roots`), **internet para sus comandos** (`network_access = true`) o **acceso total**
(`sandbox_mode = "danger-full-access"`, también en el perfil activo)—, o si el puente no la puede revisar (un archivo
que no se entiende, o un Python anterior a 3.11, que no trae con qué leerla), Codex no se ofrece en el chat y un pedido
para él se rechaza diciendo por qué. Codex en tu terminal sigue igual.

Esas configuraciones las podría plantar un asistente, así que el puente las lee con cuidado: **sin seguir enlaces**
(tampoco una carpeta `.codex` que sea un enlace), sin quedarse esperando si en su lugar hay algo que no es un archivo
normal (una tubería) y sólo hasta 256 KB. Si tu `config.toml` es un enlace (por ejemplo, porque lo manejas con un
programa de *dotfiles*), no es un archivo normal o pasa de 256 KB, Codex no se ofrece en el chat. Lo mismo vale para
lo que el puente lee de sus propios archivos y de las sesiones de tus asistentes: nada de eso lo puede colgar. Si la
sesión de tu asistente (`auth.json` de Codex o `.credentials.json` de Claude Code) es un enlace (stow, chezmoi), el
puente lo sigue una sola vez y sólo si el destino está dentro de tu carpeta personal y no es otro enlace; si no, no la
lee (y entonces no puede ocultar sus tokens por su valor exacto, sólo por su forma).

**Si se va el internet.** El puente vuelve a intentar solo (cada vez espera más, hasta un minuto). Si pasan cinco
minutos sin poder mandarle a DeBiens lo que hace tu asistente, lo detiene: no tiene caso que trabaje si no lo puedes
ver ni detener.

## Modelo, esfuerzo, permisos y carpeta (0.3.0)

Lo eliges **en DeBiens** (el engrane de la ventana de Obed, o *Configuración › Obed*), por asistente, y el puente lo
respeta en cada pedido. La ★ es lo recomendado y lo que vale si no eliges nada.

| Opción | Claude Code | Codex |
|---|---|---|
| **Modelo** | ★ El predeterminado de Claude Code, o uno de **su** lista (`--model`). | ★ El que tenga configurado Codex, o uno de **su** lista (`-m`). |
| **Esfuerzo** | ★ El predeterminado, o `low`, `medium`, `high`, `xhigh`, `max`, sólo los que admite ese modelo (`--effort`). | ★ El predeterminado, o los niveles que anuncia ese modelo (`-c model_reasoning_effort=…`). |
| **Permisos** | ★ Preguntar cada vez · Automático para lo que sólo lee · Automático para editar archivos en la carpeta · Plan (sólo propone). | ★ Automático para lo que sólo lee (`--sandbox read-only`) · Editar en la carpeta (`--sandbox workspace-write`). «Preguntar cada vez» y «Plan» no existen en `codex exec`. |

**La lista de modelos sale del propio asistente**, nunca del puente: Claude Code la contesta a su saludo
(`initialize`, sin abrir ninguna conversación ni gastar nada) y Codex con `codex debug models`. De esa respuesta el
puente sólo toma los modelos (nunca tu cuenta, tu correo ni tu plan) y se la cuenta a DeBiens para que la pantalla la
ofrezca. Un modelo que no esté en la lista de tu asistente en esta computadora **no se usa**: corre el predeterminado
y la conversación lo dice. Lo mismo con un esfuerzo que el modelo no admite.

**Los modos de permisos nunca saltan lo que pide permiso.** Ninguno es el modo automático de Claude Code (va apagado:
`disableAutoMode`), ni «no preguntar», ni «saltar permisos». **Un comando siempre pregunta**, en los cuatro modos (una
regla `ask` de Bash y PowerShell, que ningún modo salta): «Permitir» un comando en DeBiens sigue pidiendo tu código
reciente, y el apagado de emergencia de DeBiens los sigue quitando. En «Plan» tu asistente sólo lee y propone: no
puede salir del plan desde el chat (el puente se lo niega) ni guardar en la carpeta. En «editar», escribir un archivo
que corre o se abre solo con un doble clic (`.bat`, `.cmd`, `.ps1`, `.vbs`, `.js`, `.hta`, `.exe`, `.sh`, `.command`,
`.pyw`, `.rdp`, `.webloc`…) también pregunta.
En **todos** los modos se niegan los archivos que el sistema sigue solo al abrir la carpeta (`.url`, `.lnk`, `.scf`,
`desktop.ini`, las bibliotecas y conectores de búsqueda de Windows, los temas y `.code-workspace`: con el ícono en otro servidor,
Windows le mandaría tu sesión), los mensajes entre sesiones de Claude Code (`SendMessage`, `ListAgents` y
`crossSessionInbound: refuse`: un pedido no le escribe a otra sesión tuya ni la tuya recibe de otras) y los árboles de
git nuevos (`EnterWorktree`).

**Codex no pregunta nada** cuando corre sin ventana (`codex exec`): corre sus comandos sin preguntarte, en su caja de
arena. Por eso sólo se ofrece con los comandos encendidos aquí (`obed-puente comandos si`) y cada pedido a Codex pide
tu código en DeBiens. En «sólo lee» sus comandos no cambian ningún archivo (su caja de arena de sólo lectura, que sí
lee fuera de tu carpeta); las herramientas de carpeta del puente (`carpeta_guardar`, `descargar_documento`) sí pueden
guardar documentos en tu carpeta, sin perder la versión anterior. En «editar» cambia archivos dentro de tu carpeta. A Codex sólo se le
pide su lista de modelos si se ofrece.

**La carpeta.** ★ La recomendada es **`DeBiens/Obed` dentro de tu carpeta de Documentos** (la que dice tu sistema:
en Windows, la de Windows aunque esté en OneDrive; en Linux, la de `user-dirs.dirs`). Al elegir la carpeta
(`obed-puente carpeta`, el instalador o *Elegir la carpeta* en DeBiens), el puente te ofrece primero ésa y la crea si
dices que sí; si no, eliges otra con el selector de tu sistema. `obed-puente carpeta --recomendada` la pone directo.
Tu asistente trabaja **sólo** ahí: el puente no le abre ninguna otra carpeta. DeBiens sólo ve su nombre (con «~» en
vez de tu carpeta personal) y si es la recomendada; la elige siempre tu computadora, nunca un enlace ni DeBiens.

Con un DeBiens que todavía no manda opciones, el puente usa la ★ (Claude Code: «Preguntar cada vez»; Codex: «sólo
lee»).

## Más rápido (0.3.1)

Medido el 1-dic con el chat de verdad: de que mandas un pedido a que tu asistente empieza a trabajar pasaban de 4 a 7
segundos, casi todo en **arrancar a tu asistente en cada pedido** (Claude Code arranca, sale a la red de Anthropic y
conecta su MCP con DeBiens). La 0.3.1 lo recorta así:

- **Tu asistente queda listo para el siguiente pedido** (★ encendido). Al terminar un pedido de Claude Code, el puente
  arranca el del siguiente pedido de **esa** conversación, con lo mismo (modelo, esfuerzo, modo de permisos, comandos,
  carpeta y la conversación a seguir), y lo deja esperando **sin mandarle nada**: sin un pedido no hace nada. Cuando
  llega tu siguiente pedido, empieza al instante. Sigue siendo un asistente por pedido, revisado antes y después; sólo
  cambia cuándo arranca. **Sólo se usa** si el pedido es de la misma conversación, con exactamente lo mismo para
  arrancar (también el mismo programa: si actualizaste tu asistente, se arranca el nuevo), si la carpeta es la misma
  (no otra con el mismo nombre) y está igual que cuando arrancó, y si la revisión de antes del pedido no encontró nada;
  si no, se cierra y se arranca otro, como siempre. Al cerrarlo, primero se le cierra la entrada y sale solo; si el
  puente se cae de golpe, tu asistente listo también sale (no recibió nada y se queda sin entrada). Espera **10 minutos como mucho**, uno a la vez, y se cierra al salir del chat,
  si DeBiens apaga los comandos o si otra conversación usa la computadora. Mientras espera ocupa memoria (unos 250 MB
  con Claude Code): en una computadora con poca, `obed-puente adelantar no` lo apaga. Codex no (`codex exec` lee el
  pedido entero antes de empezar).
- **DeBiens conecta en una sola ida y vuelta.** El MCP local pide a DeBiens el saludo y la lista de herramientas en un
  solo lote (antes, dos peticiones seguidas en cada arranque). Si DeBiens no acepta el lote, pide una por una, como
  antes.
- **La línea de tiempos.** Al terminar cada pedido, la terminal (o `espejo.log`, en segundo plano) dice cuánto tardó
  tu asistente en empezar y cuánto trabajó él. Sin nada de lo que dijiste ni de lo que contestó.
- **Las reglas de Obed ya no se van a cuarentena en cada pedido.** Cuando algo tocaba `CLAUDE.md` (o `AGENTS.md`,
  `GEMINI.md`), el puente lo movía a cuarentena y volvía a poner sus reglas; desde ese momento, **cada** pedido
  siguiente las volvía a mover, con dos avisos falsos («Desde el último pedido…» y «Tu asistente creó…»). Ahora las
  reglas que puso el puente, byte por byte, quedan como buenas; cualquier otro contenido se sigue revisando.

Lo que no depende del puente: lo que tarda el modelo en contestar, y que Claude Code, con muchas herramientas de
DeBiens, las busca cuando las necesita (una ronda más del modelo en un pedido que usa DeBiens).

## Actualizar sin quedarse con lo de antes (0.3.2)

Pasó el 2-dic en Linux: el vínculo de una computadora se perdió al renovarse (DeBiens lo rechazó) y el chat de Obed,
abierto en segundo plano, se cerró solo y sin avisar. Después, al volver a correr el instalador, éste dijo «Esta
computadora ya está conectada» (porque había algo guardado en el llavero, aunque ya no sirviera) y DeBiens seguía
enseñando la computadora como conectada. Al pulsar «Conectar esta computadora», la conexión anterior seguía esperando
al navegador y el botón decía «ya hay una conexión en curso». La 0.3.2:

- **«Conectada» quiere decir que DeBiens la acepta ahora.** El instalador le pregunta a DeBiens; si el vínculo ya no
  sirve, lo dice y te ofrece volver a conectar en ese momento. En el modo ensayo no se le pregunta (renovar escribiría
  en el llavero) y nunca dice «ya está conectada».
- **El chat de Obed de la versión de antes se cierra y se abre el nuevo.** El instalador de doble clic cierra el chat
  abierto antes de reemplazar el puente (en Windows un programa abierto no se deja reemplazar; en macOS y Linux
  seguiría corriendo el de antes) y, al terminar, el puente nuevo lo vuelve a abrir. El chat anota qué versión corre
  (`espejo-estado.json` en la carpeta de configuración, sin secretos): si el botón de DeBiens encuentra uno de otra
  versión, lo cierra y abre éste.
- **«Abrir el chat» con el vínculo roto vuelve a conectar.** Antes abría un chat que se cerraba solo. Ahora el puente
  te pregunta, en tu computadora, si quieres volver a conectarla; al aprobar en DeBiens, el chat queda abierto.
- **Una conexión a medias se cancela.** Si pulsas «Conectar esta computadora» mientras otra conexión sigue esperando al
  navegador (aprobaste y no volvió, o cerraste la pestaña), el puente te pregunta si la cancela y empieza de nuevo, en
  vez de hacerte esperar hasta 10 minutos.
- **Si el chat pierde el vínculo, lo dice.** En segundo plano nadie lee `espejo.log`: ahora sale una ventana que dice
  que el chat se cerró y que hay que volver a conectar.
- **Un instalador viejo lo avisa.** Si DeBiens ofrece una versión más nueva que la que estás instalando (un instalador
  que se quedó en Descargas), el instalador y `obed-puente diagnostico` lo dicen.
- **El candado de renovar va con el vínculo.** Con el llavero del sistema (uno por persona), todos los procesos del
  puente se turnan con el mismo candado (una ruta fija, que no cambia con otra carpeta de configuración ni con
  `XDG_CONFIG_HOME`; y además el de su carpeta, el que usan las versiones de antes). El 1-dic, unos chats
  arrancados por las pruebas del puente con una carpeta temporal usaron el vínculo del llavero con su propio candado;
  renovaron a la vez con el mismo token y DeBiens, como debe, revocó la conexión entera. Las pruebas ya no tocan el
  llavero ni arrancan un chat de verdad.
- **Se reabre igual que estaba.** Sólo se vuelve a abrir solo un chat que estaba en segundo plano (el del botón de
  DeBiens), y sin comandos si así estaba; uno abierto en una terminal se cierra (corría el código de antes) y se te pide
  abrirlo allá. Antes del «Sí» a «¿Abrir el chat?», el puente no toca nada: ni la red ni el llavero.

## Los comandos

| Comando | Qué hace |
|---|---|
| `obed-puente instalar` | Instala o vuelve a configurar (carpeta, botón, asistentes, reglas). `--ensayo` no cambia nada. (0.3.2) Sólo dice «ya está conectada» si DeBiens lo confirma; si el vínculo ya no sirve, ofrece volver a conectar. `--reabrir-chat` (lo pasa el instalador de doble clic): vuelve a abrir el chat de Obed que cerró para actualizar. |
| `obed-puente conectar` | Conecta esta computadora con tu cuenta (abre el navegador). `--solo-leer` pide sólo lectura. |
| `obed-puente carpeta` | Cambia la carpeta de trabajo: primero te ofrece la recomendada (`DeBiens/Obed` en Documentos); si no, el selector de tu sistema. `--recomendada` la pone directo. |
| `obed-puente diagnostico` | Dice cómo está todo, **sin llaves**: es lo que le mandas a soporte. Sí dice a nombre de quién y de qué cuenta es el vínculo. |
| `obed-puente desvincular` | Desconecta esta computadora (DeBiens la revoca y se borra del llavero). |
| `obed-puente actualizar` | Vuelve a instalar (esta versión, o la que digas con `--version`) y a registrar todo. (0.3.2) Cierra antes el chat de Obed abierto y lo vuelve a abrir con la versión nueva. |
| `obed-puente espejo` | Abre el chat de Obed en DeBiens con tu asistente de aquí (Ctrl+C lo cierra). `--sin-comandos`: tu asistente no corre comandos ni abre páginas. `--parar`: cierra el que esté abierto (también el de segundo plano). |
| `obed-puente comandos si\|no` | Si el chat de Obed deja correr comandos y abrir páginas aquí (por omisión, no). Sin valor, dice cómo están. |
| `obed-puente adelantar si\|no` | (0.3.1) Si el chat deja listo a tu asistente para el siguiente pedido de la conversación (★ sí: empieza unos segundos antes; ocupa unos 250 MB mientras espera, hasta 10 minutos). Sin valor, dice cómo está. |
| `obed-puente llave anthropic\|openai` | Guarda tu llave de API (para «con tu llave») en el llavero; `--quitar` la borra. Nunca se imprime ni va a DeBiens. |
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
- **«ya no sirve (venció o se revocó)»** o **«PERDIDO»**: vuelve a conectarla (en DeBiens, «Volver a conectar» en la
  ventana de Obed, o `obed-puente conectar`). El vínculo vence cuando lo dice DeBiens al aprobarlo (y se cae si pasa
  un mes sin usarlo); mientras lo uses, se renueva solo.
- **«abierto, pero con OTRA versión del puente»**: el chat de Obed sigue corriendo el de antes de actualizar.
  `obed-puente espejo --parar` y ábrelo otra vez desde DeBiens (desde la 0.3.2 el instalador lo hace solo).
- **«Hay una conexión de esta computadora a medias»**: una conexión anterior sigue esperando al navegador. Contesta que
  sí para cancelarla y empezar de nuevo. Si aprobaste en DeBiens y la página no dijo «Listo» en tu computadora, el
  navegador no devolvió la aprobación: vuelve a pulsar «Conectar esta computadora».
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
  `.claude`, `.codex`, `.gemini`, `.qwen`, `.crush`, `.kiro`, `.continue`, `.github`, `.cursor` y `.vscode`, y cualquier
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
  acepta tres acciones (`conectar`, `carpeta` y `espejo`), **ignora todo lo demás del enlace**, toma el servidor **siempre** de
  su configuración (un enlace nunca puede llevarlo a otro servidor), te pregunta antes en una ventana, y hace un solo
  flujo a la vez. Además, tu navegador te pregunta antes de abrir el puente.
- **Por qué un enlace y no un servidor local siempre encendido.** Un servidor en `127.0.0.1` esperando a la página
  de DeBiens dejaría un puerto escuchando todo el día: cualquier página podría mandarle peticiones (CSRF) o
  alcanzarlo con un dominio que apunta a `127.0.0.1` (DNS rebinding). Con el enlace, el sistema arranca el puente sólo
  cuando lo pides, y el puente no escucha nada (salvo los segundos de la vuelta del inicio de sesión).
- **Lo que el puente no puede impedir.** Tu asistente corre como tú en tu computadora: si le das permiso de correr
  comandos, puede leer lo que tú puedes leer, incluido el llavero de tu sesión. Por eso las escrituras de dinero o
  estado se confirman en DeBiens, y por eso conviene darle a tu asistente sólo los permisos que necesita.
- **El chat de Obed en tu computadora (`espejo`).** Mientras está abierto, quien use **tu sesión de DeBiens** puede
  pedirle cosas a tu asistente y contestar sus permisos: cuida tu sesión (cierra la de las computadoras que no son
  tuyas) y cierra `espejo` cuando no lo uses. El asistente se lanza sin ventana y sin pasar por una terminal de
  comandos: el texto que escribes va por su entrada, nunca como parte de una orden, y en Windows un asistente
  instalado como `.cmd` no se lanza si alguna ruta lleva caracteres que cmd interpreta (`& | < > ^ % ! " ( )`).
  Cada pedido corre en su propio grupo de procesos, para que *Detener* cierre también lo que lanzó.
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

Las pruebas usan sólo la biblioteca estándar (un DeBiens falso en `tests/falsos.py`, un llavero en memoria y dos
asistentes falsos en `tests/asistente_falso.py`, que hablan como Claude Code y como Codex sin llamar a ningún modelo)
y no abren ventanas. Cubren la carpeta (rutas, enlaces, carreras, vínculos duros, tipos), el botón, el registro en los
asistentes, el inicio de sesión de punta a punta, la renovación con varios procesos a la vez, el reenvío al MCP, las
descargas y el chat de Obed (un pedido de punta a punta, permisos, Detener, seguir la conversación, las dos maneras,
lo que se oculta y los topes).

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
| `src/puente_obed/espejo.py` | El chat de Obed en DeBiens: la espera larga, los turnos, los permisos y los lotes. |
| `src/puente_obed/lanzador.py` | Lanzar Claude Code o Codex sin ventana y hablar con él por sus tubos. |
| `src/puente_obed/traduccion.py` | De lo que dice el asistente a los eventos que acepta DeBiens, con sus topes. |
| `src/puente_obed/ocultar.py` | Lo que nunca sale: credenciales cambiadas por «‹oculto›». |
| `instaladores/` | Los instaladores de doble clic. |

## Licencia

MIT (archivo `LICENSE`; traducción informativa en `LICENCIA.md`).
