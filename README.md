# pixelart-mcp

Servidor MCP para o Claude (ou outro cliente MCP) desenhar e animar pixel art por código e
exportar o resultado pronto para o Godot 4.

<p>
  <img src="exemplo/idle.gif" alt="Guerreiro parado" height="144">
  <img src="exemplo/walk.gif" alt="Guerreiro andando" height="144">
  <img src="exemplo/run.gif" alt="Guerreiro correndo" height="144">
  <img src="exemplo/attack.gif" alt="Guerreiro atacando" height="144">
</p>

> *An MCP server that lets Claude draw and animate pixel art in code and export frames, GIFs,
> spritesheets and Godot 4 `SpriteFrames`.*

## Instalar

Precisa de Python 3.12.

```bash
git clone https://github.com/Vinicius-Montanari/pixelart-mcp.git
cd pixelart-mcp
python -m venv .venv
.venv/bin/pip install -r requirements.txt        # Windows: .venv\Scripts\pip
```

Registre no Claude Code com o caminho completo do Python do `.venv` e do `server.py`:

```bash
claude mcp add pixelart -- /caminho/para/pixelart-mcp/.venv/bin/python /caminho/para/pixelart-mcp/pixelart/server.py
```

Os sprites ficam em `sprites/<nome>.json` e as exportações em `export/<nome>/`, dentro da pasta
do projeto. Para guardar em outro lugar, defina `PIXELART_ROOT`.

## Com o DeepSeek

O DeepSeek não fala MCP sozinho, então `pixelart/deepseek_agent.py` faz a ponte: abre o servidor
por stdio, entrega as ferramentas à API do DeepSeek como function calling e executa o que o
modelo pedir. Como o DeepSeek não enxerga imagem, a ferramenta `preview` fica de fora e o modelo
confere o desenho pela grade de texto do `get_pixels`.

```powershell
$env:DEEPSEEK_API_KEY = "sk-..."
.venv\Scripts\python pixelart\deepseek_agent.py "crie uma criatura original de fogo 32x32 para Tibia e exporte"
.venv\Scripts\python pixelart\deepseek_agent.py            # modo conversa; "sair" encerra
.venv\Scripts\python pixelart\deepseek_agent.py --selftest # testa as ferramentas sem gastar API
```

`--model` troca o modelo (padrão `deepseek-chat`, ou a variável `DEEPSEEK_MODEL`) e
`--max-steps` limita as chamadas ao modelo por pedido. `DEEPSEEK_BASE_URL` aponta para outro
endpoint compatível.

## Ferramentas

| Ferramenta | O que faz |
| --- | --- |
| `sprite_create`, `sprite_list`, `sprite_info` | Cria e consulta sprites, com paleta de chaves de 1 caractere. |
| `palette_set`, `layer_add`, `layer_remove` | Paleta e camadas. |
| `anim_add`, `anim_update`, `frame_add`, `frame_update` | Animações, frames, fps e duração de cada frame. |
| `draw` | Lista de operações: `rows` (grade de texto), `pixels`, `line`, `rect`, `ellipse`, `fill`, `clear`, `shift`, `flip`, `replace`, `outline`, `copy` e `stamp`. |
| `part_define`, `part_from_region` | Peças reutilizáveis, como uma espada ou um braço, carimbadas com rotação e espelhamento. |
| `preview`, `get_pixels` | Prévia em imagem, com grade e onion skin, e leitura exata dos pixels. |
| `undo` | Desfaz edições da sessão. |
| `export` | PNG por frame, GIF por animação, spritesheet com JSON e `SpriteFrames` `.tres` do Godot 4. |
| `anim_mirror`, `export_tibia` | Espelha uma animação e exporta a spritesheet de criatura do Tibia/OTClient para o ObjectBuilder. |

## Exemplo: o guerreiro

`scripts/guerreiro.py` monta o guerreiro de 64 × 48 com as animações idle, walk, run e attack. Ele
posiciona as peças por ângulos de articulação e usa o mesmo motor do servidor:

```bash
.venv/bin/python scripts/guerreiro.py
```

A spritesheet gerada está em [`exemplo/guerreiro_sheet.png`](exemplo/guerreiro_sheet.png).

## Tibia / OTClient

`export_tibia` gera a spritesheet de uma criatura (outfit) no layout do ObjectBuilder:

- canvas de 32 × 32, 64 × 64 ou outro múltiplo de 32;
- animações `walk_n`, `walk_e` e `walk_s` com o mesmo número de frames (frame 0 parado, os
  outros andando). `walk_w` pode ser desenhada ou criada com `anim_mirror` a partir de `walk_e`;
- a folha tem uma coluna por direção (norte, leste, sul, oeste) e uma linha por frame.

O export escreve `<nome>_walk_tibia.png`, um `.txt` com os valores para digitar no
ObjectBuilder (width e height em tiles de 32 px, layers 1, pattern X 4, pattern Y 1,
pattern Z 1, frames) e um GIF por direção. Com `magenta_background` os pixels vazios saem em
`#ff00ff`, que o ObjectBuilder trata como transparente.

`scripts/tibia_exemplo.py` monta uma criatura de exemplo, a Faísca, e exporta nesse formato.

## No Godot

Copie `export/guerreiro/` para `res://sprites/guerreiro/`, ou exporte com `godot_res_dir`
apontando para onde a spritesheet vai ficar. Use `guerreiro_frames.tres` num `AnimatedSprite2D`
e deixe o filtro de textura em **Nearest**. Para virar o personagem para a esquerda, use `flip_h`.

## Licença

[MIT](LICENSE).
