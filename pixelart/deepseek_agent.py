"""Agente de linha de comando: o DeepSeek desenha pixel art pelas ferramentas do servidor MCP.

O DeepSeek não fala MCP sozinho. Este script abre o servidor pixelart por stdio, entrega as
ferramentas à API do DeepSeek como function calling e executa as chamadas que o modelo pedir.
O DeepSeek não enxerga imagem, então a ferramenta preview fica de fora e o modelo confere o
desenho com get_pixels, que devolve a grade em texto.

Uso:
    set DEEPSEEK_API_KEY=sk-...            (PowerShell: $env:DEEPSEEK_API_KEY = "sk-...")
    python pixelart/deepseek_agent.py "desenhe uma criatura de fogo 32x32 para Tibia e exporte"
    python pixelart/deepseek_agent.py                   # modo conversa
    python pixelart/deepseek_agent.py --selftest        # testa o MCP sem chamar a API
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import sys
import urllib.error
import urllib.request
from pathlib import Path

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

SERVER = Path(__file__).resolve().with_name("server.py")
API_URL = os.environ.get("DEEPSEEK_BASE_URL", "https://api.deepseek.com") + "/chat/completions"
HIDDEN_TOOLS = {"preview"}  # devolve imagem; o DeepSeek não consegue ver

EXTRA_PROMPT = """
Você não enxerga imagens. Para conferir o que desenhou, use get_pixels (grade de texto com
réguas; '.' é transparente) e leia linha por linha antes de seguir. Desenhe com poucas chamadas
de draw, cada uma com várias ops; a op 'rows' desenha uma grade inteira de uma vez e costuma
ser a forma mais segura. Crie apenas criaturas e personagens originais: se pedirem um
personagem de franquia (pokémon, Digimon, Nintendo etc.), explique que não pode copiá-lo e
ofereça uma criatura original com outro nome e visual próprio.
Para Tibia/OTClient: canvas 32x32 (ou 64x64), animações walk_n, walk_e e walk_s com o mesmo
número de frames (frame 0 parado, os outros andando), walk_w com anim_mirror a partir de walk_e,
e termine com export_tibia. Ao final, diga ao usuário os arquivos gerados e os valores para
digitar no ObjectBuilder.
"""


def tool_schema(tool) -> dict:
    return {"type": "function", "function": {
        "name": tool.name,
        "description": (tool.description or "")[:1024],
        "parameters": tool.input_schema or {"type": "object", "properties": {}},
    }}


def result_text(result) -> str:
    parts = []
    for c in getattr(result, "content", None) or []:
        if getattr(c, "type", "") == "text":
            parts.append(c.text)
        else:
            parts.append(f"[{getattr(c, 'type', 'conteúdo')} omitido: use get_pixels]")
    text = "\n".join(parts) or json.dumps(getattr(result, "structured_content", None), ensure_ascii=False)
    if getattr(result, "is_error", False):
        text = "ERRO: " + text
    return text


def deepseek(messages: list[dict], tools: list[dict], model: str, key: str) -> dict:
    body = json.dumps({"model": model, "messages": messages, "tools": tools,
                       "temperature": 0.3}).encode()
    req = urllib.request.Request(API_URL, body, {"Content-Type": "application/json",
                                                 "Authorization": f"Bearer {key}"})
    try:
        with urllib.request.urlopen(req, timeout=300) as resp:
            return json.loads(resp.read())["choices"][0]["message"]
    except urllib.error.HTTPError as exc:
        raise SystemExit(f"DeepSeek respondeu {exc.code}: {exc.read().decode(errors='replace')}")


async def run_turn(session: ClientSession, messages: list[dict], tools: list[dict],
                   model: str, key: str, max_steps: int) -> None:
    for _ in range(max_steps):
        msg = deepseek(messages, tools, model, key)
        calls = msg.get("tool_calls") or []
        keep = {"role": "assistant", "content": msg.get("content") or ""}
        if calls:
            keep["tool_calls"] = calls
        messages.append(keep)
        if msg.get("content"):
            print(f"\nDeepSeek: {msg['content']}")
        if not calls:
            return
        for call in calls:
            name = call["function"]["name"]
            try:
                args = json.loads(call["function"].get("arguments") or "{}")
            except json.JSONDecodeError as exc:
                out = f"ERRO: argumentos não são JSON válido ({exc})"
            else:
                print(f"  -> {name}({', '.join(args)})")
                out = result_text(await session.call_tool(name, args))
            messages.append({"role": "tool", "tool_call_id": call["id"], "content": out[:20000]})
    print(f"\n(parei após {max_steps} passos; peça para continuar se precisar)")


async def selftest(session: ClientSession, tools: list[dict]) -> None:
    print(f"{len(tools)} ferramentas para o DeepSeek:", ", ".join(t["function"]["name"] for t in tools))
    steps = [
        ("sprite_create", {"name": "selftest", "width": 32, "height": 32, "overwrite": True,
                           "palette": {"k": "#222034", "g": "#6abe30"}}),
        ("anim_add", {"name": "selftest", "anim": "walk_s", "frames": 2}),
        ("draw", {"name": "selftest", "anim": "walk_s", "frame": 0, "layer": "main",
                  "ops": [{"op": "ellipse", "x": 8, "y": 10, "w": 16, "h": 18, "color": "g"},
                          {"op": "outline", "color": "k"},
                          {"op": "copy", "src": {"anim": "walk_s", "frame": 0, "layer": "main"},
                           "region": [0, 0, 32, 32], "to": [0, 0], "frame": 1}]}),
        ("anim_add", {"name": "selftest", "anim": "walk_n", "copy_from_anim": "walk_s", "frames": 2}),
        ("anim_add", {"name": "selftest", "anim": "walk_e", "copy_from_anim": "walk_s", "frames": 2}),
        ("anim_mirror", {"name": "selftest", "src_anim": "walk_e", "dst_anim": "walk_w"}),
        ("get_pixels", {"name": "selftest", "anim": "walk_s", "frame": 0, "y": 8, "h": 4}),
        ("export_tibia", {"name": "selftest"}),
    ]
    for name, args in steps:
        print(f"\n-> {name}\n{result_text(await session.call_tool(name, args))[:600]}")


async def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("prompt", nargs="*", help="pedido; vazio abre o modo conversa")
    ap.add_argument("--model", default=os.environ.get("DEEPSEEK_MODEL", "deepseek-chat"))
    ap.add_argument("--max-steps", type=int, default=60, help="limite de chamadas ao modelo por pedido")
    ap.add_argument("--selftest", action="store_true", help="testa as ferramentas sem chamar a API")
    opts = ap.parse_args()

    key = os.environ.get("DEEPSEEK_API_KEY", "")
    if not key and not opts.selftest:
        raise SystemExit("Defina DEEPSEEK_API_KEY com a sua chave da API do DeepSeek.")

    params = StdioServerParameters(command=sys.executable, args=[str(SERVER)], env=dict(os.environ))
    async with stdio_client(params) as (read, write), ClientSession(read, write) as session:
        init = await session.initialize()
        tools = [tool_schema(t) for t in (await session.list_tools()).tools if t.name not in HIDDEN_TOOLS]
        if opts.selftest:
            await selftest(session, tools)
            return
        messages = [{"role": "system", "content": (init.instructions or "") + "\n" + EXTRA_PROMPT}]
        pedido = " ".join(opts.prompt)
        while True:
            if not pedido:
                try:
                    pedido = input("\nVocê: ").strip()
                except EOFError:
                    return
                if pedido.lower() in {"sair", "exit", "quit"}:
                    return
                if not pedido:
                    continue
            messages.append({"role": "user", "content": pedido})
            await run_turn(session, messages, tools, opts.model, key, opts.max_steps)
            if opts.prompt:
                return
            pedido = ""


if __name__ == "__main__":
    asyncio.run(main())
