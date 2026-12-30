# Plan del núcleo del modelo (rama `modelo-nucleo`)

> **Casi todo está en stub** (hechos: el paso 1, 0007 con la infraestructura de schemas, el paso 2, 0008 de domicilios, y el paso 3, 0009 de personas físicas, y el paso 4, 0010 de empresas con nombres y atributos, y el paso 5, 0011 y 0012 de partes, vínculos y domicilios por parte). La migración 0013 existe pero `upgrade` y `downgrade` no hacen nada, y el paquete
> `bora_empresas.nucleo` tiene firmas y contratos que levantan `NotImplementedError`. Los tests de `tests/test_nucleo_stubs.py` son la
> especificación y están salteados. Diagrama del modelo objetivo: [modelo_de_datos.html](modelo_de_datos.html).

## Decisiones tomadas (29/12/2026)

- **Partes:** una sola tabla `partes.partes` (supertipo: persona física o empresa, con claves foráneas reales y `CHECK` de exactamente una).
  Los vínculos y los domicilios apuntan a `parte_id`, no hay tablas puente.
- **Vínculos con rol** (socio, gerente, director, presidente, síndico), no solo socios. La tenencia (`cuotas`, `porcentaje`) es dato del rol socio.
- **Períodos:** el paquete devuelve el estado a una fecha (`reproducir(registro, hasta=f)`), no una lista de períodos. Se obtienen con un
  bucle: el estado en cada fecha efectiva distinta, comparando estados consecutivos (lo que aparece abre un período, lo que desaparece lo cierra).
  **Dónde vive ese bucle (29/12/2026, en principio decidido, se confirma al empezar el paso 6):** en `bora_consolidacion`, como una función
  **nueva y aditiva** (algo como `periodos(registro)`) que no cambia ninguna de las existentes. No cambia responsabilidades: el paquete ya
  reconstruye el estado de la empresa y su estado a una fecha; esto es la misma pregunta con la historia estructurada. Hacerlo en bora_empresas
  sí sería un problema, porque tendría que conocer la estructura interna de `Estado` y las reglas de cuándo empieza y termina un cargo o una tenencia.
  **Límite:** la función devuelve datos puros (tipo, parte, detalle, `desde`, `hasta`, aviso que abre y aviso que cierra, con los ids locales del
  registro). Nada de ids de la base, tipos de fuente ni normalización de domicilios: eso lo sigue haciendo bora_empresas (`remapear_op`).
  La comparación entre estados define identidades: socio por persona (si cambia la cantidad, cierra y abre), cargo por persona, cargo y carácter,
  domicilios por persona y tipo, campos de la sociedad por nombre; la composición declarada (foto) cierra a quien deja de figurar.
- **Geocoding:** `domicilios.geocoding` guarda el JSON que devuelve la API, tal cual (incluidos los errores) y puede ser NULL. La lógica que
  interpreta ese JSON se escribe más adelante.
- **Normalización de domicilios:** `normalizar` queda en stub; falta decidir desde dónde se toma el código (candidato: `clean_address_for_geocoding`).

## Puntos abiertos: resueltos el 30/12/2026

- **Evento sin fecha efectiva:** el traductor de `bora_consolidacion` ya usa la fecha de publicación del aviso cuando el acto no trae `fecha_acto`
  (`fecha_efectiva = fecha_acto or fecha de publicación`), así que todo evento tiene fecha. **Decisión:** los vínculos cuyo inicio sale de un acto sin
  `fecha_acto` llevan `fecha_aproximada: true` en `vinculos.detalle`. Los atributos no (`empresas_atributos` no tiene columna de detalle y no se agregó una).
- **Eventos duplicados:** no se unifican ni se descartan. La proyección compara estados consecutivos y el reductor ya absorbe lo repetido (un cargo
  re-designado solo actualiza fecha y aviso; un domicilio igual no suma), así que un aviso que repite designaciones no abre períodos nuevos.
- **Corrección de personas globales:** **global con aviso.** Se corrige la persona global (permiso `persona.corregir`, auditado); antes de confirmar
  se muestran las empresas donde figura y, si el DNI nuevo ya existe, se ofrece unir las dos personas. Implementado el 30/12 (ver «Corrección de personas» más abajo).
- **Normalización de domicilios:** sigue en stub. **La proyección del paso 6 no incluye domicilios** (ni la sede): se proyectan cuando se decida de dónde sale
  la normalización. Hoy se llenan nombres, vínculos y atributos.
- **`bora_consolidacion` no se toca.** No hace falta `periodos(registro)` en el paquete: la proyección llama a `reproducir(registro, hasta=f)` en cada fecha
  efectiva distinta y compara estados consecutivos, todo en `nucleo/proyeccion.py`.

## Migraciones (cada una con su downgrade y sus tests)

| # | Qué hace | Estado |
|---|---|---|
| 0007 | schemas `personas`, `domicilios`, `partes`; `btree_gist`; `tipos_fuente` | **hecho** |
| 0008 | `domicilios.domicilios` (hash único, `geocoding` jsonb nulo) | **hecho** |
| 0009 | `personas.personas_fisicas`, con backfill desde `persona`; columna `persona.persona_fisica_id` (mapa viejo → nuevo) | **hecho** |
| 0010 | renombre a `empresas` (+ `fecha_constitucion`); `razones_sociales`, `empresas_nombres`, `empresas_atributos`, con backfill | **hecho** |
| 0011 | `partes.partes` y `partes.vinculos` (rol en texto; períodos sin superposición) | **hecho** |
| 0012 | `domicilios.domicilios_partes` (con `empresa_id` para el domicilio especial por empresa) | **hecho** |
| 0013 | vistas de conveniencia (nombre vigente, vínculos vigentes); se retira `persona`. `ficha_vigente` se conserva | stub |

## Código

| Módulo | Contenido | Estado |
|---|---|---|
| `db.schemas_nucleo` | nombre real de los schemas del núcleo (en tests, prefijados por corrida) y `search_path` | **hecho** |
| `nucleo/domicilios.py` | `obtener_o_crear`, geocoding, `asignar` y `domicilios_a_fecha` **hechos**; `normalizar` stub | parcial |
| `nucleo/personas.py` | `obtener_o_crear` (global o local), `empresas_de`, `corregir` (global, con aviso y unión) y `restaurar` | **hecho** |
| `nucleo/empresas.py` | nombres y atributos con vigencia (`poner_nombre`, `razon_social_a_fecha`, `poner_atributo`, `atributos_a_fecha`) | **hecho** |
| `nucleo/partes.py` | `parte_de_persona`, `parte_de_empresa`, `abrir_vinculo`, `cerrar_vinculo`, `vinculos_a_fecha` | **hecho** |
| `nucleo/periodos.py` | pieza común de las tablas con vigencia: fechas y `PeriodoSuperpuesto` | **hecho** |
| `nucleo/proyeccion.py` | `estados_por_fecha`, `periodos_desde_estados` (pura) y `proyectar_empresa`: vínculos, nombres y atributos; **sin domicilios** | **hecho** (parcial: falta domicilios) |
| `consolidar_empresa` | llama a `proyectar_empresa` al consolidar (dentro del mismo savepoint) y suma sus advertencias a la ficha | **hecho** |
| `correcciones` | `recalcular_ficha` también proyecta (una corrección de evento o persona actualiza vínculos, nombres y atributos) | **hecho** |
| web (`/persona/<id>`) | corrige la persona global; avisa en qué otras empresas figura y pide confirmar; ofrece unir si el documento ya es de otra persona | **hecho** |
| `orquestar`, `consultas`, resto de la web | pasar a leer y escribir el modelo nuevo | sin tocar |

## Orden sugerido para implementar

1. Infraestructura de schemas (`db.schemas_nucleo`, `env.py`, fixtures de test) y 0007. **Hecho.**
2. 0008 y `nucleo/domicilios.py` (aditivos, no tocan nada existente). **Hecho** (salvo `normalizar`, en stub).
3. 0009 y `nucleo/personas.py`. **Hecho** (`corregir` queda en stub). Mientras tanto el código sigue usando `persona`; las filas de `persona` que se creen después de 0009 no tienen `persona_fisica_id` hasta que el paso 6 o 7 las relacione.
4. 0010 y `nucleo/empresas.py`. **Hecho.** El backfill deja un nombre por empresa como fila de fuente `bora` con `fuente_ref = 'migracion 0010'`; el paso 6 lo reemplaza junto con las demás filas `bora`. `empresas.razon_social` se mantiene hasta el paso 7.
5. 0011 y 0012 con `nucleo/partes.py`. **Hecho.** Dos decisiones que salieron al implementar: el `rol` del vínculo es texto libre (los cargos de bora_consolidacion, como «director suplente» o «administrador», no son un conjunto cerrado), y el domicilio especial se guarda con `empresa_id` porque es de la empresa en cuyo contexto rige (la misma persona puede tener otro en otra empresa).
6. `proyeccion.py`: llenar las tablas con lo que dice `bora_consolidacion` y comprobar que coinciden con su ficha, antes de retirar nada. **Hecho, sin domicilios.**
   Cómo funciona: `consolidar_y_guardar` llama a `proyectar_empresa` después de guardar los eventos. Esta pide el estado en cada fecha efectiva distinta
   (`reproducir(registro, hasta=f)`), compara estados consecutivos y reemplaza las filas de fuente `bora` de la empresa (vínculos, nombres, atributos);
   las de otras fuentes no se tocan. Reglas que salieron al implementar:
   - Identidad de cada período: socio por persona (cambia la cantidad → cierra y abre), cargo por persona y cargo (cambia el carácter → cierra y abre),
     denominación, y cada atributo (`capital`, `plazo_anios`, `cierre`, `sindicatura`, `objeto`) por nombre. La sede va con los domicilios.
   - `hasta` es la fecha del acto que cierra (exclusivo); `fuente_ref` es el aviso que abre y `fuente_cierre_ref` el que cierra (el primer acto de ese día que
     menciona a la persona; si no, el que cierra el directorio o declara la composición).
   - El nombre anterior al primer cambio de denominación cubre desde la constitución; sin cambios, un solo nombre con `empresas.razon_social`.
   - Cargo vacío o «socio» se guarda con rol `sin cargo`. Una tenencia negativa (cesión por más de lo que tenía, que el reductor advierte) se guarda con
     `cuotas` nulo y `detalle.cuotas_inconsistentes`; en `bora_dev` aparece en una empresa.
   - Las personas de `persona` sin `persona_fisica_id` se resuelven con `personas.obtener_o_crear` y se anota el mapa. Si una no se puede identificar (DNI y
     CUIT contradictorios o inválidos) queda afuera con una advertencia; la consolidación no falla.
   - El porcentaje no se guarda: se deriva de las cuotas y el capital (guardarlo abriría períodos nuevos cada vez que cambia el capital).
   - Prueba contra `bora_dev` (12 empresas, en una transacción revertida): 73 vínculos, 13 nombres y 59 atributos; los socios a hoy coinciden con los de
     la ficha salvo la tenencia negativa de arriba.
   - Pendiente de fondo: cuando haya filas de RNS o padrón, un nombre vigente de otra fuente choca con el de `bora` (hay un solo nombre abierto por empresa);
     hay que definir qué fuente manda. Las personas jurídicas socias (CUIT 30/33) se tratan hoy como personas físicas globales.
   **Corrección de personas (hecha, 30/12).** `personas.corregir(conn, persona_id_global, usuario, nombre=, dni=, cuit=, unir=False)`: cambia la persona global y
   copia nombre, DNI y CUIT a sus filas de `persona` (de donde sale la ficha); recalcula ficha y proyección de cada empresa donde figura. Una local con documento
   pasa a global; una global no puede quedar sin documento. Si el documento ya es de otra persona: `PersonaExistente` (con sus empresas) salvo `unir=True`, que deja
   a la otra y absorbe a esta (las filas `bora` de la absorbida se rehacen al proyectar; las de otras fuentes se mueven). `restaurar` vuelve a lo del parseo y no
   deshace uniones. Dos personas unidas dentro de la misma empresa se proyectan como una (la primera); su tenencia queda la del último acto, no se suma.
7. 0013: retirar `persona` y pasar la web a las tablas nuevas donde convenga; `ficha_vigente` y la ficha siguen viniendo del paquete.
