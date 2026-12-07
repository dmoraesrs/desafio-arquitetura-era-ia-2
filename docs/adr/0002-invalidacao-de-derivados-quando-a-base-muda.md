# 0002. Reindexar removendo órfãos e invalidar respostas quando a base da empresa muda

- Status: aceita
- Data: 2026-12-07
- Nível: solução
- Incidente: [INC-03](../incidents/INC-03.md)

## Contexto

O índice (`chunks`) e os caches de resposta são estado derivado dos documentos. No INC-03, depois do `DELETE /admin/documents/auxilio-academia`, a pergunta repetida voltou com `origin: exact_cache` e uma pergunta nova voltou com `origin: model` citando o documento, porque `reindex` só percorre os documentos que existem: os 2 trechos do removido ficaram na tabela `chunks`. Com um documento alterado, a reindexação troca os trechos, mas a pergunta já feita continua servida pelo cache com a versão antiga.

## Opções consideradas

1. TTL nos caches de resposta.
2. Invalidar só as respostas que citam o documento alterado.
3. Reindexação que apaga trechos de documentos inexistentes, e invalidação de todos os caches de resposta da empresa a cada publicação ou remoção.
4. Versão da base da empresa na chave do cache.

## Decisão

Opção 3. `knowledge.reindex` calcula os documentos indexados que não existem mais e apaga os trechos deles (`summary["removed"]`), continua idempotente (documento sem mudança é pulado) e troca todos os trechos de um documento alterado. `main.refresh_derived` roda depois de toda publicação ou remoção: reindexa e chama `cache.invalidate_tenant`, que apaga `answer_cache` e `semantic_cache` da empresa. A resposta do painel traz `reindex` e `invalidated_answers`.

A opção 2 parece mais econômica e está errada: uma resposta "não encontrei" ou uma resposta que citou outro documento também pode mudar quando um documento novo entra ou sai. A opção 1 deixa a janela de erro aberta. A opção 4 resolveria igual, mas deixa linhas mortas na tabela; apagar é mais simples de verificar.

## Consequências

- Melhor: depois de qualquer mudança na base, nenhuma resposta usa versão velha, seja a pergunta nova ou já feita.
- Pior: a cada publicação, as perguntas seguintes daquela empresa voltam a chamar o modelo até o cache se refazer. Publicação é rara perto de perguntas; a outra empresa não é afetada.
- Concorrência (uma resposta em voo gravando no cache logo depois da invalidação) fica fora do escopo do desafio.

## Evidência

- `inc03-auxilio-academia-revogado`: depois da remoção, nem a pergunta já feita nem uma nova devolvem R$ 80,00 ou citam o documento.
- `inc03-home-office-versao-nova`: a versão nova (R$ 200,00) substitui a anterior, inclusive para a pergunta já feita, e uma pergunta nova não encontra trecho velho.
- `curl -s -X DELETE localhost:8000/admin/documents/auxilio-academia -H "Authorization: Bearer tok-rh-estrela"` responde com `"removed": ["auxilio-academia"]` e `invalidated_answers` maior que zero.
