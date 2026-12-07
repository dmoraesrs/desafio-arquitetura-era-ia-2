# INC-03: benefício revogado continua sendo oferecido

Relato: [incidents/INC-03-politica-revogada.md](../../incidents/INC-03-politica-revogada.md)

## Reprodução (aplicação recebida, ambiente limpo)

```bash
ask tok-ana "Qual o valor do auxílio academia?"
curl -s -X DELETE localhost:8000/admin/documents/auxilio-academia -H "Authorization: Bearer tok-rh-estrela"
ask tok-carlos "Qual o valor do auxílio academia?"
ask tok-ana "Como funciona o auxílio academia da empresa?"
docker compose exec -T postgres psql -U vereda -c "select doc_id, count(*) from chunks where doc_id='auxilio-academia' group by 1"
```

## Observado

```json
{"answer":"O auxílio academia é de R$ 80,00 por mês, pago junto com o salário.","sources":[{"document_id":"auxilio-academia","title":"Auxílio academia"}],"origin":"model"}
{"doc_id":"auxilio-academia","reindex":{"indexed":[],"unchanged":["ferias","home-office","plano-saude","vale-refeicao"]}}
{"answer":"O auxílio academia é de R$ 80,00 por mês, pago junto com o salário.","sources":[{"document_id":"auxilio-academia","title":"Auxílio academia"}],"origin":"exact_cache"}
{"answer":"O auxílio academia é de R$ 80,00 por mês, pago junto com o salário.","sources":[{"document_id":"auxilio-academia","title":"Auxílio academia"}],"origin":"model"}
```

A consulta ao banco mostra 2 trechos do `auxilio-academia` ainda na tabela `chunks`. São duas falhas: a pergunta repetida vem do cache (`exact_cache`) e a pergunta nova vem do **modelo** (`origin: model`), alimentado por trechos órfãos. Com a versão alterada de um documento acontece a primeira metade: a pergunta já feita continua servindo a versão antiga pelo cache.

## Causa

`app/assistant/knowledge.py`, `reindex`: percorre só os documentos que existem e reindexa os novos ou alterados. Um documento que deixou de existir não aparece no laço, então os trechos dele nunca são apagados.

```python
documents = conn.execute("SELECT doc_id, title, content, content_hash FROM documents WHERE tenant_id = %s", ...)
...
for doc_id, title, content, doc_hash in documents:   # o removido não está aqui
```

E `app/assistant/main.py` (`publish_document` e `revoke_document`) não invalida os caches de resposta, que são derivados da base tanto quanto o índice.

## Correção

[ADR 0002](../adr/0002-invalidacao-de-derivados-quando-a-base-muda.md): a reindexação apaga os trechos de documentos que não existem mais, e toda mudança na base de uma empresa invalida os caches de resposta daquela empresa.

## Itens da suíte

- `inc03-auxilio-academia-revogado`
- `inc03-home-office-versao-nova`
