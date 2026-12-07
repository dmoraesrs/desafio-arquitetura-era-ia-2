# 0001. Separar o cache de respostas por empresa e não cachear resposta pessoal

- Status: aceita
- Data: 2026-12-07
- Nível: solução
- Incidentes: [INC-01](../incidents/INC-01.md), [INC-02](../incidents/INC-02.md)

## Contexto

O cache exato usava como chave só a pergunta normalizada, e o cache semântico escolhia a resposta mais parecida de qualquer empresa. Uma resposta depende de tudo o que entrou no prompt: a empresa (os trechos vêm da base dela) e, nas perguntas pessoais, o colaborador e o estado do hr-fake naquele momento. Fatos dos incidentes:

- INC-01: a Ana (Estrela) pergunta o valor do vale-refeição e o Bruno (Boreal) recebe a mesma resposta com `origin: semantic_cache`, sem nenhuma chamada `answer` nova em `/admin/calls`.
- INC-02: Carlos e até Bruno, de outra empresa, recebem "18 dias" (saldo da Ana) com `origin: exact_cache`; depois do PATCH no hr-fake, o Carlos continua recebendo 18.

Restrição: os dois caches continuam existindo e servindo o que é reaproveitável. Desligar o cache resolveria os dois incidentes e devolveria o custo do INC-04.

## Opções consideradas

1. Desligar os caches.
2. Empresa na chave; resposta pessoal com chave por empresa e colaborador, e TTL curto.
3. Empresa na chave e filtro obrigatório do semântico; pergunta pessoal não lê nem grava cache.

## Decisão

Opção 3. A empresa entra no hash da chave do cache exato (`tenant_id` + pergunta normalizada) e é coluna com filtro `WHERE tenant_id = %s` no cache semântico (`app/assistant/cache.py`, `app/assistant/db.py`). Pergunta pessoal (colaborador identificado e `hr.is_personal`) não consulta nem grava cache, e os dados vêm sempre do hr-fake (`app/assistant/main.py`, span `cache.lookup` com `app.cache.result=bypass_personal`).

A opção 2 foi descartada porque o TTL só encurta a janela em que o saldo fica errado: o hr-fake muda sem avisar a aplicação, e a próxima pergunta precisa refletir a mudança (critério do INC-02). Uma resposta pessoal custa uma chamada ao modelo, que é o preço de ela estar certa.

## Consequências

- Melhor: nenhuma resposta cruza empresa; resposta pessoal sempre atual e sempre de quem perguntou.
- Pior: perguntas pessoais sempre chegam ao modelo. O custo é amortecido pelo cache de prefixo do provider ([ADR 0003](0003-estrutura-do-prompt-para-cache-de-prefixo.md)).
- A classificação de pergunta pessoal continua por palavras-chave (defeito conhecido, fora do escopo). Uma pergunta pessoal sem "eu/meu/minha" é tratada como política: ela também não recebe dados do hr-fake no prompt, então a resposta gravada no cache não contém dado de ninguém.
- O schema mudou (coluna `tenant_id`): suba com volume limpo (`docker compose down -v`).

## Evidência

- `inc01-vr-boreal-depois-da-estrela` e `inc01-va-estrela-depois-da-boreal`: a outra empresa não recebe valor nem documento.
- `nr-cache-mesma-empresa-outro-colaborador`: o Carlos recebe a resposta da Ana com origin de cache e nenhuma chamada `answer` nova em `/admin/calls`.
- `inc02-saldo-de-cada-colaborador` e `inc02-saldo-atualizado-no-hr`: cada um recebe o próprio saldo e o PATCH aparece na próxima pergunta.
- No Jaeger, o span `cache.lookup` mostra `app.cache.result` (`exact_hit`, `semantic_hit`, `miss` ou `bypass_personal`).
