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

## Puntos abiertos (se resuelven en el paso 6, salvo el último)

- **Evento sin fecha efectiva:** un período necesita `desde`. Propuesta: usar la fecha de publicación del aviso, marcándolo como aproximado.
- **Eventos duplicados** (un aviso que repite las designaciones de otro): deberían dar un solo vínculo. Decidir si se unifican o se descartan.
- **Corrección de personas globales:** corregir un DNI afectaría a todas las empresas de la persona. Decidir si la corrección sigue siendo por
  empresa (por ejemplo, sobre el vínculo) o pasa a ser global.
- **Normalización de domicilios:** `normalizar` está en stub; falta decidir desde dónde se toma el código.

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
| `nucleo/personas.py` | `obtener_o_crear` (global o local) hecho; `corregir` stub (decisión abierta, paso 6) | parcial |
| `nucleo/empresas.py` | nombres y atributos con vigencia (`poner_nombre`, `razon_social_a_fecha`, `poner_atributo`, `atributos_a_fecha`) | **hecho** |
| `nucleo/partes.py` | `parte_de_persona`, `parte_de_empresa`, `abrir_vinculo`, `cerrar_vinculo`, `vinculos_a_fecha` | **hecho** |
| `nucleo/periodos.py` | pieza común de las tablas con vigencia: fechas y `PeriodoSuperpuesto` | **hecho** |
| `nucleo/proyeccion.py` | períodos desde los estados de `bora_consolidacion` en cada fecha y `proyectar_empresa` | stub |
| `consolidar_empresa`, `correcciones`, `orquestar`, `consultas`, web | pasar a leer y escribir el modelo nuevo | sin tocar |

## Orden sugerido para implementar

1. Infraestructura de schemas (`db.schemas_nucleo`, `env.py`, fixtures de test) y 0007. **Hecho.**
2. 0008 y `nucleo/domicilios.py` (aditivos, no tocan nada existente). **Hecho** (salvo `normalizar`, en stub).
3. 0009 y `nucleo/personas.py`. **Hecho** (`corregir` queda en stub). Mientras tanto el código sigue usando `persona`; las filas de `persona` que se creen después de 0009 no tienen `persona_fisica_id` hasta que el paso 6 o 7 las relacione.
4. 0010 y `nucleo/empresas.py`. **Hecho.** El backfill deja un nombre por empresa como fila de fuente `bora` con `fuente_ref = 'migracion 0010'`; el paso 6 lo reemplaza junto con las demás filas `bora`. `empresas.razon_social` se mantiene hasta el paso 7.
5. 0011 y 0012 con `nucleo/partes.py`. **Hecho.** Dos decisiones que salieron al implementar: el `rol` del vínculo es texto libre (los cargos de bora_consolidacion, como «director suplente» o «administrador», no son un conjunto cerrado), y el domicilio especial se guarda con `empresa_id` porque es de la empresa en cuyo contexto rige (la misma persona puede tener otro en otra empresa).
6. `proyeccion.py`: llenar las tablas con lo que dice `bora_consolidacion` y comprobar que coinciden con su ficha, antes de retirar nada.
7. 0013: retirar `persona` y pasar la web a las tablas nuevas donde convenga; `ficha_vigente` y la ficha siguen viniendo del paquete.
