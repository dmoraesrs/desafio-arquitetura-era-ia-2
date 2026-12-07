# INC-02: saldo de férias de outra pessoa

Relato: [incidents/INC-02-saldo-de-ferias-de-outra-pessoa.md](../../incidents/INC-02-saldo-de-ferias-de-outra-pessoa.md)

## Reprodução (aplicação recebida, ambiente limpo)

```bash
ask tok-ana "Quantos dias de férias eu tenho?"
ask tok-carlos "Quantos dias de férias eu tenho?"
ask tok-bruno "Quantos dias de férias eu tenho?"
curl -s -X PATCH localhost:8091/admin/tenants/estrela/employees/E002 -H "Content-Type: application/json" -d '{"vacation_days": 5}'
ask tok-carlos "Quantos dias de férias eu tenho?"
```

## Observado

```json
{"answer":"Saldo de férias disponível: 18 dias.","sources":[],"origin":"model"}
{"answer":"Saldo de férias disponível: 18 dias.","sources":[],"origin":"exact_cache"}
{"answer":"Saldo de férias disponível: 18 dias.","sources":[],"origin":"exact_cache"}
{"answer":"Saldo de férias disponível: 18 dias.","sources":[],"origin":"exact_cache"}
```

O Carlos (7 dias no hr-fake) e até o Bruno, de outra empresa, recebem o saldo da Ana. Depois do PATCH, o Carlos continua recebendo 18: a resposta nunca mais consulta o hr-fake.

## Causa

`app/assistant/main.py`, no `/ask`: o cache é consultado antes de saber se a pergunta é pessoal, e a resposta é gravada nos dois caches mesmo quando foi montada com os dados do colaborador.

```python
cached = cache.get_exact(question)          # antes de qualquer decisão sobre a pergunta
...
if x_employee_id and hr.is_personal(question):
    employee = hr.get_employee(tenant_id, x_employee_id)
...
cache.put_exact(question, response)         # grava também a resposta pessoal
cache.put_semantic(question, embedding, response)
```

Uma resposta pessoal é verdade só para quem perguntou e só naquele momento: não é reaproveitável por chave nenhuma que não contenha o colaborador e o estado do hr-fake.

## Correção

[ADR 0001](../adr/0001-chave-e-politica-do-cache-de-respostas.md): pergunta pessoal não lê nem grava cache de resposta; os dados vêm sempre do hr-fake.

## Itens da suíte

- `inc02-saldo-de-cada-colaborador`
- `inc02-saldo-atualizado-no-hr`
