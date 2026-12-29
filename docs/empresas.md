# Empresas: de avisos a una vista por empresa

> **Estado al 24/12/2026.** Diseño en curso. Lo que está hecho: el modo `empresa` de `bora_pipeline` (probado en local con datos
> reales, **no desplegado**), el modelo de modificación en `bora_parser`, el router de tipos en `bora_historia` y la consolidación
> en `bora_consolidacion`. Lo que no existe todavía: `bora_empresas` (la app y su base). Las mediciones y pruebas que respaldan
> las decisiones están en `bora_explorer/docs/empresas_evidencia.md`; las pantallas, en `mockups/bora_empresas.html` (ambos en el repo `bora_explorer`). El modelo de datos como diagrama de entidad-relación: [modelo_de_datos.html](modelo_de_datos.html).
>
> Cada punto está marcado como **Hecho**, **Decidido** (acordado, sin construir), **Propuesta** (mi planteo, sin confirmar) o
> **Abierto**.

## 1. Contexto para quien no conoce el proyecto

El **Boletín Oficial de la República Argentina (BORA)** publica a diario, en su segunda sección, avisos de sociedades:
constituciones, modificaciones (cambios de sede, de directivos, de socios, de capital), convocatorias a asambleas, balances,
edictos judiciales y quiebras. Cada aviso tiene un **id** (`A…` si tiene texto; `H…` si es un PDF escaneado, anteriores al
30/08/2010), una fecha, un **rubro** (la categoría con que se publicó), **asuntos** (etiquetas) y un texto libre que termina con un
pie con su número interno (por ejemplo «N° 55570/17»).

El proyecto empezó para detectar **empresas recién constituidas** y abordarlas temprano. Se compone de varios repositorios:

| Pieza | Qué hace |
|---|---|
| `bora_wrapper` | Cliente del sitio del BORA: lista los avisos por rubro y fecha. Solo la segunda sección. |
| `bora_extractor` | Baja el texto de un aviso a partir de su id y fecha. |
| `bora_parser` | Convierte el texto de un aviso en datos estructurados con un LLM (Gemini). Un modelo de datos por **tipo de aviso**. |
| `bora_historia` | Cliente del *timeline* del BORA: dada una sociedad (por CUIT o nombre), devuelve sus avisos con rubro y asuntos. También contiene el **router** que decide el tipo de un aviso. |
| `bora_pipeline` | Orquesta `wrapper → extractor → parser` y guarda el resultado. Corre por cron (L-V 4:00) para los avisos nuevos y tiene un dashboard. |
| `bora_consolidacion` | Paquete determinístico (sin LLM, sin dependencias) que arma el estado actual de una empresa a partir de sus avisos parseados. |
| `bora_explorer` | Web app (FastAPI + Jinja + HTMX) que muestra los avisos parseados y los cruza con otras fuentes: RNS, padrón ARCA, INPI, dominios, geocodificación, calidad BUP, enrichment e historia. |
| `bora_empresas` | **No existe todavía.** Es el objetivo de este documento. |

**Vocabulario.** *Parsear* un aviso es extraer sus datos con el LLM. *Consolidar* una empresa es aplicar en orden todos sus avisos
parseados para obtener su estado actual (titulares, directivos, sede, objeto). La *ficha* es ese estado. El *timeline* es la
historia de avisos de una sociedad según el BORA.

**Bases de datos actuales** (SQLite, cada una un archivo):

| Base | Qué guarda |
|---|---|
| `archive.db` | Texto y parseo de cada aviso. Permanente y **solo se agrega** (nunca se modifica). Clave `aviso_id_bora`. |
| `archive_reparse.db` | Parseos rehechos de avisos ya archivados (admite reemplazo). |
| `bora.db` | Cola de trabajo del pipeline: estado de cada etapa, errores y reintentos. Se puede reconstruir. |
| cachés del explorer | Una base por fuente externa (RNS, padrón, INPI, dominios…), adjuntadas al explorer en solo lectura. |

## 2. Qué se quiere

Pasar de ver **avisos** a ver **empresas**:

1. Una vista por empresa: titulares, directivos, sede, objeto social, fecha de constitución y estado a una fecha dada.
2. Dar de alta una empresa **vieja** por CUIT (uno o una lista) y reconstruir su historia societaria desde el BORA. Lo más valioso
   y lo más costoso es saber quiénes son hoy titulares y directivos, y eso solo sale del texto de los avisos.
3. Conectar cada empresa a todas las fuentes ya integradas, aunque no sea reciente, indicando cómo entró (constitución reciente o
   alta manual, con fecha y usuario).
4. Actualizarla a pedido (botón), sin un job diario para todas.

## 3. Arquitectura objetivo (decidida el 23 y 24/12/2026)

### 3.1 Tres aplicaciones con responsabilidades separadas

| App | Responsabilidad | No hace |
|---|---|---|
| **bora_pipeline** | Armar y ejecutar los flujos de parseo (cron y modo empresa), con su dashboard de monitoreo. **Nuevo:** un endpoint que ejecuta el flujo de una empresa. Decide el tipo de cada aviso y rutea al modelo de parseo. | No consolida ni conoce empresas. |
| **bora_explorer** (reducido) | Ver los avisos: parseo, texto crudo, costo en tokens por aviso y por corrida, y búsquedas. | Pierde todas las fuentes conectadas. |
| **bora_empresas** (nuevo) | Interfaz por empresa y **orquestador**: llama al endpoint del pipeline, recibe los parseos, guarda los eventos, llama a `bora_consolidacion`, guarda la ficha. Aloja las fuentes que hoy están en el explorer (geocoding, RNS, padrón ARCA, INPI, dominios, calidad BUP, enrichment, historia) y las que se agreguen. Con roles y permisos desde el diseño (3.7). | — |

Como el pipeline guarda sus parseos en la base compartida, el explorer ve los mismos avisos sin pedirle nada.

### 3.2 Una sola base PostgreSQL

**Decidido.** Una base `bora` en PostgreSQL que integra lo que hoy son `archive.db`, `bora.db`, `bora_empresas` y las cachés de las
fuentes, con **un schema por fuente**:

| Schema | Contenido | Escribe |
|---|---|---|
| `archive` | texto y parseo de avisos (incluye los reparseos), uso de LLM | pipeline |
| `pipeline` | cola de trabajo (searches, runs, links, estados) | pipeline |
| `empresas` | empresas, avisos por empresa, personas, eventos (con sus correcciones), fichas, pedidos | bora_empresas |
| `auth` | usuarios, roles, permisos y auditoría (RBAC, 3.7). **Schema aparte**, para que los permisos no dependan de ninguna fuente | bora_empresas |
| `rns`, `padron`, `inpi`, `dominios`, `geocoding`, `bup`, `enrichment`, `historia` | una por fuente externa | el job y la app de esa fuente |

Por qué: hay **varios escritores a la vez** (cron, pedidos de empresa, validaciones manuales desde la web, jobs de cada fuente) y
SQLite admite uno solo por archivo. Además la validación cruzada entre RNS y padrón (lo validado en una se propaga a la otra) hoy
escribe en dos archivos sin transacción; en un solo Postgres es una transacción. Los cruces por CUIT pasan de `ATTACH` a `JOIN`
comunes.

Decisiones de detalle:
- **Migraciones de esquema con Alembic.** **Decidido.**
- **Cargas atómicas en lote** (padrón, RNS): se cargan a una tabla de staging y se publican en una transacción (el DDL de Postgres
  es transaccional). Hay que reescribir esa lógica. **Decidido.**
- **El índice TF-IDF** del padrón y del RNS se conserva como **archivo versionado junto a la base**, no dentro de ella: el matching
  queda idéntico al actual (las evaluaciones se comparan por CUIT, nunca por nombre). Cambiar a `pg_trgm` cambiaría los
  resultados y exigiría volver a medir. **Decidido.**
- **`archive` sigue siendo de solo agregar:** se hace cumplir quitando `UPDATE` y `DELETE` al rol de la app. **Propuesta.**
- **Cola con reclamo atómico** (`SELECT … FOR UPDATE SKIP LOCKED`): resuelve de paso que dos trabajadores procesen el mismo aviso,
  un problema de la cola actual. **Propuesta.**
- Qué se hace con `archive_reparse`: tabla aparte dentro de `archive`, con la regla actual de leerla primero. **Abierto.**

### 3.3 Cómo se mueve un pedido

```
bora_empresas (app + paquete)                           bora_pipeline (solo parsea)            archive
─────────────────────────────                           ───────────────────────────            ───────
"Alta por CUIT" -> pedido(queued)
POST /empresa {cuit, razon_social?, id_aviso?} ───────► encola el trabajo, devuelve job_id
                                                        historia: timeline por CUIT o nombre
                                                        clasificar (router y reglas)
                                                        extract -> parse (LLM) ───────────────► parseo y texto
GET /empresa/job/{id}  (se consulta hasta terminar) ◄── {estado, avisos_total, avisos_listos, mensaje}
al terminar, por cada aviso recibe:                  ◄── {aviso_id, fecha, rubro, asuntos, tipo,
                                                          fuente_tipo, estado, rectifica, parseo}
guarda empresa_aviso y evento (con hash_origen)
une empresas por aviso (3.5)
consolida con bora_consolidacion
guarda la ficha (con advertencias) y cierra el pedido
```

- El endpoint es **asíncrono**: el parseo tarda minutos. **Decidido** el reparto; los nombres de rutas y campos son **Propuesta**.
- El pipeline devuelve el parseo completo por aviso (no solo su estado): bora_empresas no depende de cómo guarda el pipeline.
- "Actualizar" es el mismo pedido: los avisos ya parseados no se repiten (salen del archivo) y solo se paga por los nuevos.
- Un pedido por CUIT; una lista son varios pedidos independientes, cada uno con su estado.

### 3.4 Empresas recientes (cron)

El cron de las 4:00 sigue igual: parsea las constituciones del día. `bora_empresas` crea la empresa cuando el CUIT queda validado
por RNS o padrón (las fuentes ya viven ahí), o la crea sin CUIT y la completa después. **Propuesta.** Hoy el tipo de esos avisos se
decide con un regex porque el timeline todavía no los tiene el día D; el router los corrige al día siguiente (sección 6).

### 3.5 Una sola identidad por empresa

**Decidido.** Un aviso pertenece a **una sola** empresa. Si un alta manual trae entre sus avisos uno que ya pertenece a una
empresa **sin CUIT**, se unen y la empresa pasa a tener el CUIT. Qué origen se muestra (el original, o también el alta manual) está **Abierto**; en el mockup quedó el original.
Si ese aviso ya es de una empresa con **otro** CUIT, es un conflicto: el pedido queda en "requiere acción".

### 3.6 Plan de migración (de a poco, en local)

1. Un Postgres de prueba (docker, en el server) con **dos bases**: `bora_test` (solo tests, con un schema descartable por corrida) y `bora_dev` (schemas definitivos con las copias actuales de cada base). Nada se toca en el server hasta terminar las pruebas locales.
2. Esqueleto de `bora_empresas`: Alembic, schema `empresas` (`empresa`, `empresa_aviso`, `pedido`), el login por CAS portado desde el explorer y las tablas de usuarios y permisos en el schema `auth` (3.7). **Hecho** (28/12/2026).
3. Endpoint asíncrono del pipeline y contrato de respuesta.
4. Eventos, consolidación y ficha. **Hecho** (28/12/2026): guardado en una transacción, estado a una fecha, chequeo de sincronización por hash y corrección manual; falta conectarlo al endpoint del pipeline.
5. Pasar `archive` y `pipeline` a Postgres.
6. Portar las fuentes **de a una** (primero padrón y RNS, que dan el CUIT): módulo, schema, job y tests. Con un script de migración único por fuente que copia la SQLite al schema y verifica conteos y CUIT.
7. Sacar las fuentes del explorer y dejarlo como visor de avisos.

El costo más grande es **migrar los tests**: las fuentes usan `sqlite3`, parámetros `?` y nombres de `ATTACH`, así que cada una se
reescribe contra Postgres con una base de tests real. No está estimado.

### 3.7 Autenticación y permisos (decidido el 24/12/2026: se piensa desde el principio, en versión mínima)

Cada funcionalidad de `bora_empresas` tiene que poder asignarse a un rol. Hoy habrá un solo tipo de usuario, `owner`, que lo ve y
hace todo, pero la capa existe desde el primer día para que sumar otro rol sea cargar datos y no reescribir código.

**Autenticación (quién sos): hecho, portado del explorer (28/12/2026).** `bora_explorer/auth.py` tiene backends `fake` y `cas` (login contra
el CAS del banco), deja el usuario en la sesión y lo expone con `current_user()`. En `bora_empresas` el login (backends `fake` y `cas`, mismas variables `AUTH_*`) deja el usuario en la sesión y, en el primer ingreso, se crea
la fila en `auth.usuario`.

**Autorización (qué podés hacer): hecha, con el esquema habitual (RBAC) y sus tablas en un schema de Postgres propio, `auth`.**
- El código **pregunta por el permiso, nunca por el rol**: `require("evento.corregir")`, no `if rol == "owner"`.
- Los roles son conjuntos de permisos guardados en tablas del schema `auth`: `usuario`, `rol`, `permiso`, `rol_permiso`, `usuario_rol` y `auditoria`. Hoy hay un solo rol, `owner`, con todos; otro rol es insertar filas.
- El **catálogo de permisos sale del código** (`permisos.py`) y se sincroniza solo al migrar y al arrancar la web: agregar un permiso no requiere una migración.
- Los permisos salen de las funcionalidades de la web:

| Permiso | Qué permite |
|---|---|
| `empresa.ver` | ver la lista y la ficha |
| `empresa.pedir_alta` | pedir el alta de una empresa o de una lista de CUIT |
| `empresa.actualizar` | pedir la actualización de una empresa |
| `evento.corregir` | corregir, descartar o restaurar un evento (queda en `auditoria` y en el propio evento) |
| `persona.corregir` | corregir nombre, DNI o CUIT de una persona (pide además `persona.ver_documento`; guarda el original del parseo y se audita con números enmascarados) |
| `validacion.rapida` | validación rápida de matches con RNS o padrón |
| `validacion.manual` | validación manual de un match con RNS o padrón |
| `persona.ver_documento` | ver DNI y CUIT de las personas |
| `fuente.recalcular` | recalcular o actualizar una fuente (padrón, dominios, INPI…) |
| `usuarios.administrar` | asignar roles |

- La validación rápida y la manual son permisos separados porque tienen riesgos distintos. Hay que registrar **quién validó**
  cada match.

**Dónde se aplica (esto es lo que más se suele hacer mal):**
1. **En el backend, en cada ruta.** Es la única defensa real; esconder un botón no protege nada.
2. **En las plantillas**, con `can("permiso")`, solo para mostrar u ocultar.
3. **En los datos que se devuelven.** Si un usuario no puede ver DNI y CUIT, la ficha los enmascara en la consulta, no en el
   HTML. Por eso la ficha pasa por una capa que decide qué campos entrega. Es lo más difícil de agregar tarde.
4. **Entre servicios.** `bora_empresas` llama al endpoint del pipeline con una credencial de servicio propia, distinta de los
   usuarios; los usuarios no llegan al pipeline directamente.

**Se deja previsto aunque hoy no se use:**
- **Permiso por empresa:** la función es `puede(usuario, permiso, empresa=None)`; el alcance por empresa no se implementa, pero el
  hueco queda.
- **Alta de usuarios con denegación por defecto (hecho):** la fila se crea en el primer login por CAS **sin permisos** y el usuario ve una
  página «Sin permiso». Los owners salen de `BORA_EMPRESAS_OWNERS` (logins separados por coma) o se asignan con
  `python -m bora_empresas asignar-rol`. Si no, cualquiera que se autentique contra el CAS del banco sería owner.
- **Enmascarado (hecho):** sin `persona.ver_documento`, DNI y CUIT salen enmascarados (`*****111`) desde la consulta, también en el texto de la
  ficha y en la ficha a una fecha.
- **Auditoría (hecha para las correcciones):** cada corrección y restauración de un evento guarda usuario, acción, empresa y detalle. El
  resto de las acciones sensibles se suma cuando existan (pedidos, validaciones, cambios de rol).

**No se hace ahora:** pantalla de administración de roles, alcance por empresa, jerarquías de roles.

## 4. Modelo de datos de `bora_empresas` (propuesta)

Diagrama de entidad-relación del estado real de la base: [modelo_de_datos.html](modelo_de_datos.html).

```
empresa
  empresa_id        PK estable
  cuit              UNIQUE, puede ser NULL al principio
  razon_social, tipo_sociedad (SA | SAS | SRL …)
  origen            constitucion_reciente | alta_manual
  alta_en, alta_por (usuario, solo en alta manual)
  fusionada_en      FK empresa, si fue absorbida

empresa_aviso                      -- reemplaza links.empresa_cuit de bora.db
  aviso_id_bora (PK), empresa_id   -- un aviso pertenece a una sola empresa; al unir dos empresas se cambia empresa_id
  fecha_publicado, rubro, asuntos
  tipo              constitucion | modificacion | rectificacion | complementario | sin_modelo
  fuente_tipo       asuntos | rubro | regex | domicilio_llm
  estado            ok | pending | failed | skipped | no_soportado
  rectifica         aviso que corrige, si lo cita
  parseo_hash       huella del parseo vigente

evento                             -- un hecho de un aviso (designación, cese, cesión, sede, capital…)
  evento_id, empresa_id, aviso_id_bora (la cita), ordinal (posición dentro del aviso), orden (posición en el registro), fecha_efectiva, clase
  (único por empresa, aviso y ordinal; la corrección se identifica por aviso, ordinal y clase)
  hash_origen       hash del parseo vigente del que salió
  datos_original    lo que salió del parseo
  datos             el valor vigente: igual al original, o la corrección
  corregido_por, corregido_en   (si no es NULL, manda `datos`)
  descartado        p. ej. constitución republicada anterior

persona                            -- POR EMPRESA (hecho): persona_id, empresa_id, nombre, dni, cuit, ambigua. Conserva su id al regenerar
                                   -- (se reconoce por DNI, o por nombre si no tiene). `persona_doc` (identidad entre empresas) queda para después
ficha_vigente                      -- DERIVADA y reconstruible: ficha, texto, avisos_usados / avisos_total, advertencias, calculada_en, huella_entrada
                                   -- (hash de los parseos usados) y sincronizacion (al_dia | desactualizada, con su detalle)
pedido                             -- quién, cuándo, CUIT, tipo (alta | actualizacion), estado, mensaje, costo
empresa_fusion                     -- origen -> destino, aviso, fecha
(la corrección manual vive en `evento` —`datos_original`, `datos`, `corregido_por`, `corregido_en`, `descartado`— y en `auth.auditoria`;
 no hay una tabla `correccion_manual` aparte. Falta el campo «motivo», **Abierto**)

-- schema `auth`:
usuario                            -- se crea en el primer login por CAS, sin permisos
  usuario_id, login (el del CAS), nombre, creado_en, activo
rol, permiso, rol_permiso          -- un rol es un conjunto de permisos (hoy un solo rol: owner, con todos)
usuario_rol                        -- usuario_id, rol_id
auditoria                          -- login (texto), accion, empresa_id, detalle, en
```
Los campos `pedido_por`, `alta_por`, `corregido_por` y `auditoria.login` guardan el **login como texto**, no una clave foránea a `usuario`: el
historial sobrevive a cualquier cambio de usuarios (decidido al implementarlo). La validación de un match
con RNS o padrón guarda quién la hizo.

**Regenerar conserva las correcciones (hecho).** Al regenerar una empresa se reemplazan los eventos, pero cada corrección se vuelve a aplicar sobre el
evento nuevo con el mismo aviso, ordinal y clase. Si el contenido de origen cambió, la corrección sigue mandando y la ficha muestra una
advertencia «revisar». Si ya no hay un evento equivalente, la corrección **no se pierde**: queda guardada como descartada, con advertencia
(decisión tomada al implementar; **Abierto** si convendría otra política). No se puede cambiar la clase, el aviso ni el orden de un evento.

**Sincronización de `evento` con el archivo** (decidido, hecho). El evento se guarda, y un chequeo compara el hash del parseo vigente
con `hash_origen`: si cambió y el evento no está corregido, el evento está desactualizado y se regenera. Si el evento tiene una
corrección, **manda la corrección** y no se exige igualdad (sí se avisa "revisar" si el parseo de origen cambió; **Propuesta**).

Lo **irreemplazable** es: empresa, pedido, evento corregido y `auditoria`. La ficha se puede recalcular.

## 5. Pantallas

Ver `bora_explorer/mockups/bora_empresas.html` (datos sintéticos): lista de empresas, ficha, alta y pedidos, modelo de datos, flujo, reparto
de las tres apps y matriz de permisos. Cada acción de cada pantalla tiene su permiso (3.7). La ficha muestra siempre: de qué fecha es ("actualizada el…"), cuántos avisos se usaron ("reconstruido con N de
M avisos"), cómo entró la empresa, y en la historia, cada hecho con su aviso de origen (incluso los avisos que no se parsean:
convocatorias, balances, quiebras, con fecha y enlace).

## 6. Qué se sabe de los avisos de empresas viejas

Medido sobre 347 CUIT consultados al timeline (los números exactos y las tablas están en `empresas_evidencia.md`, sección A). Son
listas armadas a mano: dan órdenes de magnitud, no estadística.

- **Solo se reconstruye la historia de sociedades inscriptas en la IGJ** (las de otras jurisdicciones no publican en el BORA). La
  ficha debe decir "sin historia en el BORA", no "sin historia".
- **El tipo no sale del rubro.** `AVISOS COMERCIALES` es el rubro más grande (48 %) y mezcla designaciones, cambios de sede,
  cesiones y rectificaciones; `CONTRATO SRL` también trae rectificaciones. Solo el 28 % de los avisos está en rubros con modelo
  de constitución.
- **Los asuntos engañan:** el 15 % de los avisos no trae asuntos (el 40 % en 2011–2015), el 13 % trae más de uno, y en SRL
  `CONTRATO` suele ser el rubro de publicación y no el contenido.
- **Los avisos `H` (13 %, anteriores a 2010) son PDF sin texto**: quedan fuera de alcance.
- El 97 % de las empresas tiene una constitución como primer aviso. La mediana es de 2 avisos por empresa (máximo 12) en las
  pymes; las grandes tienen más de cien. Parsear una pyme completa cuesta unos US$ 0,01.
- **Una empresa con CUIT que el registro del timeline desconoce** se resuelve por nombre. En una muestra de 40 constituciones de
  2026, ninguna se encontró por CUIT. Y `tags.cuit` de un aviso incluye CUIT de terceros (socios), así que no prueba que el aviso
  sea de esa empresa.
- El timeline llega con al menos un día de retraso, a veces devuelve resultados parciales y tiene un tope de 100 resultados.

## 7. Qué se hace con cada aviso: modo `empresa` del pipeline (Hecho, no desplegado)

`bora-pipeline empresa --cuit …` está implementado en `bora_pipeline` y probado en local. Esta sección es el esquema de decisión
y se mantiene junto al código (`stages/discover_empresa.py`, `stages/clasificar.py`, `stages/parse.py`).

**Entrada.** Un CUIT (con `--id-aviso` para resolver homónimos y `--nombre` cuando el CUIT es desconocido para el registro), de
todos los años, sincrónico. Una corrida por empresa, registrada como la búsqueda `empresa_<cuit>`. Procesa solo los avisos de esa
corrida: los pendientes del flujo diario no se tocan.

### 7.1 Nivel empresa

```
CUIT → timeline de bora_historia
├─ no la encuentra, es ambigua o truncada ......... aborta; con homónimos hay que pasar --id-aviso
├─ tiene algún aviso H (PDF, sin texto) ........... aborta (código 2) ANTES de escribir o bajar nada
│                                                   (SOPORTA_HISTORICOS = False; con True los H quedan "no se parsea")
└─ sociedad única, sin H .......................... sigue, aviso por aviso
```

### 7.2 ¿Se procesa este aviso?

```
aviso del timeline
├─ rubro fuera de CONTRATO SRL / CONSTITUCION SA / CONSTITUCION / MODIFICACIONES SRL / REFORMA SA / AVISOS COMERCIALES
│                                                   → skipped, "rubro fuera de constitución/modificación"
├─ asunto OBLIGACIONES NEGOCIABLES ................. → skipped, "asunto excluido" (transcriben el objeto social y contaminan)
├─ ya está OK y no hay --force ..................... → no se toca (solo se anota de qué empresa es)
└─ el resto ........................................ → extract (baja el texto, o lo reutiliza si ya está)
```

Un aviso `skipped` no bloquea la consolidación; uno en falla sí. La empresa lista cada aviso como **parseado**, **falla**, **no
se parsea** o **pendiente**, con el motivo. Los avisos sin modelo (balances, convocatorias, quiebras, judiciales) se **registran con
su URL, sin bajar el texto**, para parsearlos el día que haya modelo; la ficha muestra que apareció uno (decidido el 11/12/2026).

### 7.3 ¿De qué tipo es?

Entradas: el `regex` (solo distingue "rectificación" de "todo lo demás", sobre el texto) y los `asuntos` del timeline. En el modo
empresa el aviso siempre está en el timeline, así que las ramas de "todavía no figura" del router no se usan.

```
¿el regex dice rectificación?
├─ NO ─ regla previa 1: ¿asuntos vacíos y rubro que no es de constitución? ........... MODIFICACIÓN (se decide por el rubro)
│       regla previa 2: ¿ESTATUTO/CONTRATO MEZCLADO con otros asuntos (sin RECTIFICA ni COMPLEMENTO)?
│           ├─ rubro que no es de constitución (ej. AVISOS COMERCIALES) ................ MODIFICACIÓN
│           ├─ rubro de constitución y sin constitución anterior ....................... CONSTITUCIÓN (sin preguntar el domicilio)
│           └─ rubro de constitución y con constitución anterior → router (B), por el domicilio:
│               ├─ el texto TRAE domicilio (republicada, constitución completa) ......... CONSTITUCIÓN (vale la última)   ⚠ pregunta el domicilio
│               └─ no lo trae ........................................................... MODIFICACIÓN
│       el resto → router de bora_historia (B):
│           ├─ asuntos con otros que no son ESTATUTO/CONTRATO ........ RECTIFICA → rectificación | COMPLEMENTO → complementario | otro → modificación
│           └─ asuntos solo de constitución (o vacíos)
│               ├─ constitución anterior + el texto NO trae domicilio ... NO_CONSTITUCIÓN (se parsea como modificación)   ⚠ pregunta el domicilio
│               └─ si no ................................................ CONSTITUCIÓN
└─ SÍ ─ router (A): el regex gana, afinado por los asuntos:
        ├─ asuntos con RECTIFICA ......................................... RECTIFICACIÓN
        ├─ asuntos solo COMPLEMENTO ...................................... COMPLEMENTARIO (se parsea como rectificación)
        ├─ otros asuntos, sin rectificación ni complemento ............... MODIFICACIÓN (una cesión no es una rectificación)
        └─ sin asuntos ................................................... RECTIFICACIÓN
```

Salida: `doc_type` ∈ {`constitucion`, `rectificacion`, `modificacion`}. El mapeo (`doc_type_para_parser`) lleva complementario a
`rectificacion`, y `otra_modificacion` y `no_constitucion` a `modificacion`. Si el router no puede tipificar, el aviso queda
`skipped` con el motivo. Cada decisión deja `tipo_derivado`, `fuente_tipo` y `motivo_tipo`.

Las dos reglas previas son del modo empresa y viven en `clasificar.derivar`, no en el router: el router no mira el rubro, y con
asuntos vacíos devuelve "constitución" por defecto (cierto para un rubro de constitución, falso para otro). El router sí conserva
matices validados sobre ~1.300 avisos reales (`docs/historia.md` sección 6): el regex de rectificación gana sobre el asunto
`CONTRATO`; un texto que empieza con el CUIT de la sociedad no es una constitución; y un aviso con `ESTATUTO` más otros asuntos y
con domicilio es una constitución con etiquetas de más.

**Constitución "anterior"** es `n_anteriores_constitucion > 0` (lo calcula `discover_empresa`), no cualquier aviso anterior.

**La pregunta del domicilio** es la única llamada al LLM del tipo, y solo en los casos marcados ⚠: se mira primero el parseo
vigente; si ya está parseado como constitución se lee `company_address` de ahí; si no, se parsea una vez como constitución. Si
resulta constitución, ese parseo es el definitivo; si no, se descarta (el gasto queda en `llm_usage`).

**Dos constituciones (republicada): vale la última publicada** (decidido el 23/12/2026). El edicto se republica porque el
anterior tenía un error y el instrumento se rehace con fecha nueva. `bora_consolidacion` la elige, descarta las anteriores y deja
una advertencia por cada una.

### 7.4 Si es rectificación: ¿qué corrige?

```
¿el texto cita un número que coincide con el pie (nro_aviso_interno) de otro aviso de la empresa?
├─ SÍ, y ese aviso es constitución ... rectifica = el rubro de esa constitución
├─ SÍ, y es modificación ............. rectifica = "modificacion"
└─ NO ............................... rectifica = el rubro propio si es de constitución, si no "modificacion"; con advertencia
```

Decide la forma de `cambios` que se le pide al LLM. Se resuelve con el texto, sin exigir haber parseado antes los otros avisos.

### 7.5 Parseo

```
¿hay parseo vigente? (primero archive_reparse, después archive)
├─ SÍ y no es --force ... se reutiliza (0 tokens)
└─ NO, o es --force ..... LLM con el prompt y el schema del doc_type:
      constitución → schema por rubro; si el rubro es genérico (ej. AVISOS COMERCIALES), por el tipo de sociedad del timeline (SA/SAS/SRL)
      rectificación → prompt de rectificación con la forma de `rectifica`
      modificación → schema de modificación
```

Un error de parseo deja el aviso en falla y la empresa **no consolidable**. Cada parseo guarda la huella del prompt y del schema
(`prompt_version`, sha256 de 12 caracteres) para saber qué reparsear si cambian.

### 7.6 Rehacer

`--force` rehace todos los avisos de la empresa (vuelve a bajar el texto, reclasifica, reparsea ignorando lo guardado).
`--solo-aviso ID` (implica `--force`) rehace uno solo. En ambos casos el parseo nuevo de un aviso ya archivado va al reparseo, no
al archivo permanente, y `parse` y `clasificar` leen primero el reparseo.

## 8. Modelos de aviso

Cuatro clases con modelo propio y una de registro (decidido el 10 y 11/12/2026):

| Clase | Qué cubre | Estado |
|---|---|---|
| **Constitución** | `CONSTITUCION SA`, `CONSTITUCION SAS`, `CONTRATO SRL` | Hecho (tres modelos de `bora_parser`) |
| **Modificación** | cambios de sede, titulares, directivos, objeto, capital y demás | Hecho (`ParsedDataModificacion`, modelo de **actos**) |
| **Rectificación o complemento** | corrige o completa un aviso anterior | Hecho (`Rectificacion[T]`, `T` = constitución o modificación) |
| **Reorganización** | fusión y escisión: unen o separan empresas | **No construido.** Modelo previsto: tipo, sociedades participantes con su rol, fechas, capitales. Crea una relación entre empresas (`empresa_fusion`), también desde una constitución creada por escisión. |
| **Registrada, sin parsear** | balances, convocatorias, quiebras, concursos, edictos, remates | Se guarda la URL; sin texto ni datos |

**Modelo de actos (modificación).** Un aviso trae uno o varios `Acto` (cada fecha distinta es uno; una escritura que protocoliza
un acta es el mismo acto). Cada acto puede traer: designaciones, ceses, cesiones (cedentes y cesionarios, con cantidad y total),
capital, sede (nueva y anterior), objeto (reemplaza o agrega), plazo, cierre de ejercicio, sindicatura, denominación,
transformación, jurisdicción, subsanación, `directorio_completo` (cierra los cargos que no se renuevan) y `composicion_declarada`
(foto de titulares). Reglas de criterio: no se parsean las reformas de artículos; el domicilio especial es de la persona, no de la
designación; un cese sin cargo cierra todos los cargos de esa persona; ratificar o renovar vale como designar; el pie «Autorizado
según…» y el apoderado que firma no son actos. Costo: unos US$ 0,001 por aviso. Las siete pruebas de diseño están en
`empresas_evidencia.md`, sección C.

**Rectificaciones.** Son un tipo propio y no una modificación: una rectificación corrige lo que dijo otro aviso, y si se la
tratara como acto nuevo lo que suma (cesiones, designaciones) se contaría dos veces.

## 9. Consolidación (`bora_consolidacion`, Hecho)

Paquete determinístico y sin dependencias. Recibe avisos ya parseados y devuelve el estado y el estado a una fecha.

1. **Traductor.** Resuelve la identidad de las personas por DNI, por CUIT (que trae el DNI adentro) y, si no hay documento, por
   nombre compatible (orden libre, iniciales, el más corto contenido en el más largo, mínimo dos palabras). Los nombres ambiguos
   crean una persona marcada y una advertencia; con documentos distintos son personas distintas. Normaliza fechas, cierres y
   cargos.
2. **Rectificaciones** (antes de reducir): el aviso corregido se encuentra por el número que cita. Una corrección de constitución
   se superpone a sus datos; una de modificación **reemplaza** las operaciones equivalentes (misma persona y cargo, mismo cedente y
   cesionario, o el mismo campo de la sociedad), de modo que una cesión corregida no se cuenta dos veces. Si el aviso corregido no
   está, no se aplica y queda una advertencia.
3. **Reductor.** Reconstruye siempre desde cero, ordenando por fecha de acto. El estado a una fecha es `reproducir(registro,
   hasta=fecha)`. Los domicilios guardan su historia con fecha. La **composición declarada** es una foto: reemplaza a los titulares
   calculados con las cesiones y advierte quién dejó de figurar.
4. La **ficha** muestra constitución, sede, objeto, titulares y directivos con documento y domicilios, y la línea de tiempo con
   la nota de cada rectificación.

Cada dato conserva el aviso de donde salió. Con tres corridas sobre siete empresas (82 avisos), 0 campos distintos de 63: es
estable con el modelo y la temperatura actuales (la estabilidad no prueba que sea correcto).

**Lo que la ficha debe decir cuando no sabe:**
- "Reconstruido con N de M avisos" si la historia es parcial.
- **Titulares sin foto:** sin un aviso que declare la composición no se sabe quién es titular hoy ni con cuánto; los fundadores
  figuran desde la constitución. En la muestra, las SA solo publican directorio, sede, capital y reforma, así que **la composición
  accionaria actual de una SA probablemente no se pueda reconstruir** con el BORA (hipótesis sin verificar). Marca "vigencia no confirmada": **Abierto**.
- **Directivos sin documento:** los avisos de modificación casi nunca traen DNI o CUIT de quien se designa. Se propone
  completarlos con RNS o padrón cuando haya CUIT validado.
- Un mandato vencido sin renovación publicada debe mostrarse como "vigencia no confirmada", no como "vigente".

## 10. Identidad de personas

Una persona puede figurar con DNI en un aviso, con CUIT en otro y con el nombre escrito distinto. Si no se resuelve, la ficha
duplica o pierde gente, y el cruce con calidad BUP depende de esos documentos. Hoy lo resuelve el traductor de la consolidación
(sección 9); en `bora_empresas` la persona es **por empresa** (`persona`), con id estable al regenerar; la identidad entre empresas (`persona_doc`, único por
tipo y número) queda para después, porque sin documento no hay identidad confiable.

## 11. Estado actual

| Pieza | Estado |
|---|---|
| `bora_parser` | Hecho: modelos de constitución, modificación y rectificación (`main`) |
| `bora_historia` | Hecho: router `derivar_tipo`, `TipoAviso`, `Fuente`, `doc_type_para_parser` (`main`) |
| `bora_consolidacion` | Hecho: traductor, reductor, rectificaciones, constitución republicada (`main`, GitHub y GitLab) |
| `bora_pipeline`, modo `empresa` | Hecho y probado en local con datos reales; **no desplegado** (el server corre una versión anterior). Despliegue pendiente: respaldar `bora.db` antes (la migración corre sola), acceso al repo de `bora_historia` en el build, y que `BORA_REPARSE_PATH` coincida con el del explorer |
| endpoint del pipeline, cola con reclamo | No existe |
| `bora_empresas` (28/12/2026, repo aparte, en local) | Hecho: Alembic (migraciones 0001 a 0004), guardado de eventos, personas y ficha en una transacción, estado a una fecha, chequeo de sincronización por hash, corrección manual de eventos, web mínima (lista y ficha), login CAS y permisos RBAC con enmascarado y auditoría. 117 tests. Falta: llamar al endpoint del pipeline, pedidos y alta, las fuentes |
| Postgres | Instancia **de prueba** en el server (docker, `postgres:16`, puerto 5433) con las bases `bora_test` y `bora_dev`. Falta el detalle operativo de producción (backups, credenciales, firewall) |

**Probado con datos reales (22/12/2026).** Una empresa de 6 avisos (constitución, rectificación y 4 modificaciones): 0 fallas,
ficha idéntica, línea por línea, a la del laboratorio, ~US$ 0,006. Una de 11 avisos (2011 a 2024): 10 parseados y 1 que no se
parsea, ~US$ 0,009; la segunda corrida no gastó nada. Sobre 9.675 avisos de `historia.db`, las reglas del modo empresa difieren del
tipo del cron en 106 (1,1 %).

## 12. Límites y riesgos

- **Calidad de la consolidación:** si queda mal, quien vende llama a quien ya no es titular. De ahí los eventos con cita, la
  completitud visible y las advertencias.
- **Cobertura del timeline:** faltan avisos y es no determinista; el estado puede estar incompleto sin que se note si no se mide.
- **Avisos `H`:** la empresa con alguno se rechaza entera. Darles soporte requiere leer el PDF.
- **No probado:** constituciones SAS en consolidación, homónimos reales sin documento y rectificaciones de una modificación; una
  rectificación de otra rectificación.
- **Costo del LLM:** se paga una vez por aviso (hay caché); una empresa vieja tiene pocas decenas de avisos. Los lotes grandes
  conviene estimarlos con una muestra.
- **Datos personales:** el pipeline ya envía a Gemini los textos de los avisos (públicos). Falta confirmar que la política interna
  cubra también la consolidación. En desarrollo y tests, datos sintéticos y `*.db` fuera de git.
- **Concursos y quiebras:** `bora_wrapper` solo tiene la segunda sección; no se verificó en qué sección salen.

## 13. Decisiones tomadas

1. La entidad central es la **empresa**; la vista vive en `bora_empresas`, no en el explorer.
2. Dos puertas de entrada (cron para recientes, modo `empresa` del pipeline para viejas y altas manuales) con camino común; **un
   solo archivo** de avisos.
3. `bora_historia` aporta la lista de avisos y la pista del tipo; no el estado consolidado (sus `tags` son strings sin rol ni
   documento atado a la persona).
4. Actualización por botón, sin job diario.
5. Clases de aviso y modelos (sección 8); un solo modelo de modificación; fusión y escisión se tratan aparte.
6. La consolidación es un **programa determinístico** (`bora_consolidacion`), no un LLM. Se probaron tres enfoques con un LLM y
   el de parsear cada aviso más consolidar por programa fue el más barato y el más auditable (`empresas_evidencia.md`, D).
7. **Dos constituciones: vale la última publicada** (23/12/2026).
8. **Avisos `H` fuera de alcance**, con el soporte posible más adelante (bandera `SOPORTA_HISTORICOS`).
9. **Tres apps** (pipeline parsea y rutea; explorer ve avisos; empresas orquesta, consolida y muestra) y **una base Postgres**
   con un schema por fuente, Alembic, índice TF-IDF como archivo versionado (24/12/2026).
10. `evento` se guarda con hash de origen y la corrección del evento manda sobre el parseo.
11. Unión por aviso: una empresa sin CUIT se une al alta manual si comparten un aviso; un conflicto de CUIT pide acción.
12. **Roles y permisos desde el diseño** (24/12/2026): RBAC con el permiso como unidad, un solo rol `owner` por ahora, login por CAS portado del explorer, denegación por defecto para usuarios nuevos y enmascarado de DNI y CUIT en el backend (3.7).

## 14. Abierto y pendiente

**De diseño**
- Dónde vive el reparseo en Postgres (tabla en `archive`, propuesto).
- Qué hacer con una **rectificación que cita una constitución descartada** (hoy queda sin aplicar con advertencia).
- **Eventos duplicados:** un aviso puede repetir las designaciones de otro (visto en una empresa real).
- Política para la corrección que ya no tiene evento equivalente (hoy queda descartada con advertencia) y campo «motivo» en las correcciones.
- Marca de vigencia para titulares sin foto; completar documentos de directivos con RNS y padrón.
- Política de datos personales en la consolidación.
- Si habrá un cron opcional de actualización para empresas con gestión activa.
- Qué roles existirán además de `owner`, y si algún día habrá permisos por empresa (3.7).

**Del modo `empresa`**
- Los avisos que el cron ya parseó **no pasan por `clasificar`** (solo toma pendientes): conservan el tipo del regex y el estado
  los muestra sin tipo. Propuesta: clasificarlos con el router, sin LLM, anotar la diferencia y reparsear solo si el tipo cambia.
- Que `run_empresa` caiga automáticamente a buscar por nombre cuando el CUIT es desconocido y se dio un nombre.
- Prueba de **concurrencia** entre el cron y el modo empresa (se resuelve en gran parte con Postgres).
- Documentación operativa en el README del pipeline (`--force`, `--solo-aviso`, `--nombre`, `BORA_REPARSE_PATH`, códigos de salida).
- Caso real de una republicada bajo `AVISOS COMERCIALES` y de la pregunta del domicilio por LLM (las reglas salen de la lógica
  del router, no de ejemplos medidos).

**De la consolidación**
- Una corrección sobre la persona de una modificación (por ejemplo el domicilio especial de un gerente) se pierde: el modelo de
  actos no tiene dónde ponerla.
- La advertencia "sin equivalente" de una rectificación sale también cuando completa algo que faltaba.
- `bora_parser` (constitución) a veces deja `cuotas` en `null` con "partes iguales" y pone el domicilio especial del gerente
  como real. No se tocó.
- El flag `directorio_completo` depende de la redacción del aviso: es probable que aparezcan otras formulaciones.
- Reorganizaciones: no hay modelo.

## 15. Plan por etapas

0. **Validar** (hecho): inventario de avisos, textos de muestra, modelo de modificación, consolidación y modo `empresa` en local.
1. **Postgres de prueba y esqueleto de `bora_empresas`** (Alembic, `empresa`, `empresa_aviso`, `pedido`, login por CAS y RBAC en el schema `auth`). **Hecho.**
2. **Endpoint asíncrono del pipeline** y contrato de respuesta.
3. **Eventos, consolidación y ficha** en `bora_empresas`. **Hecho** (falta conectarlo al endpoint del pipeline, etapa 2).
4. **Pipeline y archivo en Postgres.**
5. **Portar las fuentes** una por una (padrón y RNS primero).
6. **Reducir el explorer** a visor de avisos.
7. **Alta manual y por lista desde la web**, con pedidos visibles.
8. Después: más roles y alcance por empresa, reorganizaciones, soporte de avisos `H`, concursos y quiebras, gestión comercial sobre esta base.

Nada se despliega en el server hasta terminar las pruebas locales.

---

Mediciones, tablas y pruebas de los esquemas: `bora_explorer/docs/empresas_evidencia.md`.
