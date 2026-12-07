# 0003. Montar o prompt do mais estável para o mais variável

- Status: aceita
- Data: 2026-12-07
- Nível: software
- Incidente: [INC-04](../incidents/INC-04.md)

## Contexto

O provider cobra a 10% a entrada que repete um prefixo de pelo menos 1.024 tokens de uma chamada dos últimos 5 minutos. O manual do system prompt tem cerca de 1.440 tokens e é igual em toda chamada, mas desde 12/08 (`app/CHANGELOG.md`) a data e a hora, com microssegundos, eram a primeira linha. Medido em `/admin/calls`: duas chamadas `answer` seguidas com `cached_tokens: 0` e cerca de 1.650 tokens de entrada cada. Conta do relato: US$ 1,59 por dia antes de 12/08 e US$ 5,43 depois, com o mesmo volume. A feature de 12/08 precisa continuar: o modelo recebe data e hora em toda chamada.

## Opções consideradas

1. Arredondar a data para o dia ou a hora (o prefixo ainda quebra na virada, e perde a hora atual).
2. Data e hora no fim da mensagem do usuário.
3. Manual estável primeiro, data e hora numa segunda mensagem `system` logo depois, e pergunta e contexto na mensagem do usuário.

## Decisão

Opção 3 (`app/assistant/prompt.py`): `build_messages` devolve `[system: MANUAL, system: "Data e hora atual: ...", user: TASK/QUESTION/CONTEXT]`. O prefixo serializado é o manual inteiro, idêntico em toda chamada. A data continua precisa (com hora) e fica separada do contexto, sem se misturar com os trechos dos documentos. A opção 2 também aproveitaria o prefixo, mas colocaria uma instrução nossa no meio do canal que tratamos como dado.

Conta: prefixo comum de cerca de 1.440 tokens, arredondado para baixo em blocos de 128, dá 1.408 tokens cobrados a US$ 0,25 por milhão em vez de US$ 2,50.

## Consequências

- Melhor: `cached_tokens` de 1.408 a partir da segunda chamada em 5 minutos; menos custo e menos latência (o provider cobra 0,4 ms por token não cacheado).
- Regra para quem mexer no prompt: nada variável antes do manual. Uma mudança no manual zera o cache por até 5 minutos, o que é esperado.

## Evidência

- `inc04-prefixo-no-cache-do-provider`: depois de `POST /admin/reset` no provider, toda chamada `answer` depois da primeira tem `cached_tokens >= 1024`.
- Em development, o atributo `gen_ai.input.messages` do span `chat gpt-fake-large` mostra a mensagem `Data e hora atual: ...` logo depois do manual.
- O span `chat gpt-fake-large` traz `gen_ai.usage.cache_read.input_tokens` em toda chamada.
