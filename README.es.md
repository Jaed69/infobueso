# infobueso

Buscador web para agentes de IA que elige solo dónde buscar y cuánto profundizar. Devuelve las mejores páginas con sus
enlaces, y tu agente escribe la respuesta. Se puede probar sin crear ninguna cuenta.

[English](README.md)

## Instalar

Necesitás [uv](https://docs.astral.sh/uv/getting-started/installation/). Después:

```sh
uv tool install git+https://github.com/Jaed69/infobueso
infobueso "plazo para responder un reclamo en Perú"
```

**En tu agente**, como servidor MCP. En Claude Code:

```sh
claude mcp add infobueso -- infobueso --mcp
```

En cualquier otro programa que use MCP:

```json
{ "mcpServers": { "infobueso": { "command": "infobueso", "args": ["--mcp"] } } }
```

**Claves gratuitas (opcional):** `infobueso --setup` te permite cargar las tuyas para tener límites más altos.
**¿Algo falla?** `infobueso --doctor` prueba cada fuente y te dice cómo arreglarla.

## Usar

```sh
infobueso "licencia de Meltano"                                    # un dato: 1 buscador
infobueso "comparar A y B" -q "licencia de A" -q "licencia de B"   # varios datos: los busca a la vez
infobueso --read URL "qué buscar"                                  # solo lo importante de una página o PDF
infobueso --verify "lo que se afirma" URL                          # ¿la página dice eso?
infobueso --usage                                                  # búsquedas y gasto del mes
```

Divide solo las preguntas con partes evidentes, como "comparar A y B", y se detiene en el primer buscador cuando ya
cubre la pregunta. Lo que más mejora los resultados sigue siendo que tu agente pase 2 a 4 subpreguntas **distintas**
con `-q`.

## Qué tan bueno es

Preguntas públicas que nunca se usaron para ajustarlo (2026-12-29, todo en la misma computadora):

| 200 preguntas, una búsqueda cada una | Encuentra el dato | Respuesta final correcta | Tiempo habitual |
| --- | --- | --- | --- |
| `infobueso` con claves gratis | 78% | 74% | 0,7 s |
| `infobueso` sin claves | 77% | no medida | 0,7 s |
| [ketch](https://github.com/1broseidon/ketch) 0.22.1 con Keenable | 76% | 72% | 0,6 s |
| [wigolo](https://github.com/KnockOutEZ/wigolo) 0.4.0, modo profundo | 44% | 43% | 9,9 s |

Con ketch es un **empate**: esas diferencias pueden ser casualidad. En 80 preguntas de varios datos, con las mismas
subpreguntas, los dos encuentran 65%, pero `infobueso` le da a tu agente un tercio menos de texto para leer. Wigolo no
usa ninguna empresa de búsqueda: lee Bing y DuckDuckGo, que aquí le rechazaron muchas consultas. Desde otra conexión
puede rendir bastante mejor.

## Costo y privacidad

- Se detiene antes de pasar lo que cada servicio da gratis: Exa USD 9 por mes, Parallel USD 4,50 por mes y Octen
  USD 4,50 en total. Solo cuenta lo que gasta esta herramienta.
- Tus preguntas llegan a empresas externas: no pongas contraseñas ni datos de clientes.
- Tus claves quedan en tu computadora, en `~/.config/infobueso/keys.json`.

El [README en inglés](README.md) explica cómo decide y las mediciones.

Hecho por [Luciel](https://luciel.dev). Licencia MIT.
