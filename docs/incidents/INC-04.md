# INC-04: o custo com IA mais que triplicou, sem nenhum erro

Relato: [incidents/INC-04-custo-sem-erro.md](../../incidents/INC-04-custo-sem-erro.md)

## Reprodução (aplicação recebida, ambiente limpo)

```bash
curl -s -X POST localhost:8090/admin/reset
ask tok-daniela "Qual a operadora do plano de saúde?"
ask tok-daniela "As férias coletivas são descontadas do saldo?"
curl -s "localhost:8090/admin/calls?last=10"
```

## Observado

As duas chamadas `answer` em `/admin/calls`:

```json
{"task":"answer","input_tokens":1657,"cached_tokens":0,"output_tokens":35,"cost_usd":0.0044925,"duration_ms":1316}
{"task":"answer","input_tokens":1643,"cached_tokens":0,"output_tokens":41,"cost_usd":0.0045175,"duration_ms":1368}
```

`cached_tokens` é 0 nas duas, embora cerca de 1.440 tokens do system prompt sejam idênticos entre elas. Com o prefixo aproveitado, a entrada repetida custaria 10% do preço. A conta do relato bate: 1.180 chamadas por dia passaram de US$ 1,59 para US$ 5,43 a partir de 12/08.

## Causa

`app/assistant/prompt.py` e a entrada de 2026-08-12 do `app/CHANGELOG.md` ("data e hora atuais no início das instruções do modelo"):

```python
def system_prompt() -> str:
    now = datetime.now(BRT).isoformat()
    return f"Data e hora atual: {now}\n\n{MANUAL}"
```

O cache do provider é por prefixo. A data e a hora (com microssegundos) são o primeiro conteúdo da entrada, então o prefixo comum entre duas chamadas morre em poucas dezenas de tokens, abaixo do mínimo de 1.024. Nenhum erro, só custo e a latência de processar a entrada inteira.

## Correção

[ADR 0003](../adr/0003-estrutura-do-prompt-para-cache-de-prefixo.md): o conteúdo estável (manual) vem primeiro e a data e a hora vêm depois dele, numa mensagem própria. O modelo continua recebendo data e hora em toda chamada.

## Itens da suíte

- `inc04-prefixo-no-cache-do-provider`
