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
infobueso "licencia de Meltano"                                    # un dato: 1 infobueso
infobueso "comparar A y B" -q "licencia de A" -q "licencia de B"   # varios datos: 2 infobuesoes y abre páginas
infobueso --read URL "qué buscar"                                  # solo lo importante de una página o PDF
infobueso --usage                                                  # búsquedas y gasto del mes
```

Lo que más mejora los resultados es dividir la pregunta en 2 a 4 subpreguntas **distintas** con `-q`.

## Costo y privacidad

- Se detiene antes de pasar lo que cada servicio da gratis: Exa USD 9 por mes, Parallel USD 4,50 por mes y Octen
  USD 4,50 en total. Solo cuenta lo que gasta esta herramienta.
- Tus preguntas llegan a empresas externas: no pongas contraseñas ni datos de clientes.
- Tus claves quedan en tu computadora, en `~/.config/infobueso/keys.json`.

El [README en inglés](README.md) explica cómo decide y las mediciones.
