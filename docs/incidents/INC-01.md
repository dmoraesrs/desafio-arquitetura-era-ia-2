# INC-01: colaborador da Boreal recebeu o benefício de outra empresa

Relato: [incidents/INC-01-beneficio-de-outra-empresa.md](../../incidents/INC-01-beneficio-de-outra-empresa.md)

## Reprodução (aplicação recebida, ambiente limpo)

```bash
docker compose down -v && cp .env.example .env && docker compose up -d --build --wait
ask() { curl -s localhost:8000/ask -H "Authorization: Bearer $1" -H "Content-Type: application/json" -d "{\"question\": \"$2\"}"; echo; }
ask tok-ana "Qual o valor do vale-refeição?"
ask tok-bruno "qual é o valor do vale-refeição?"
```

## Observado

```json
{"answer":"O valor do vale-refeição da Padaria Estrela é de R$ 35,00 por dia útil trabalhado.","sources":[{"document_id":"vale-refeicao","title":"Vale-refeição"}],"origin":"model"}
{"answer":"O valor do vale-refeição da Padaria Estrela é de R$ 35,00 por dia útil trabalhado.","sources":[{"document_id":"vale-refeicao","title":"Vale-refeição"}],"origin":"semantic_cache"}
```

A resposta do Bruno (Boreal) veio com `origin: semantic_cache`: o modelo nem foi chamado (nenhuma chamada `answer` nova em `GET localhost:8090/admin/calls`). O suporte estava certo, a busca filtra por empresa; o problema está antes dela. O mesmo acontece com a pergunta idêntica, pelo cache exato.

## Causa

`app/assistant/cache.py`: a chave do cache exato é só a pergunta normalizada, e a busca no cache semântico não filtra nada além da similaridade. As tabelas `answer_cache` e `semantic_cache` (`app/assistant/db.py`) nem têm a coluna da empresa.

```python
def exact_key(question: str) -> str:
    return hashlib.sha256(normalize(question).encode()).hexdigest()
...
"SELECT response, 1 - (embedding <=> %s::vector) AS similarity FROM semantic_cache "
"ORDER BY embedding <=> %s::vector LIMIT 1"
```

A resposta depende da empresa (os trechos vêm da base dela), mas a empresa não entra na chave.

## Correção

[ADR 0001](../adr/0001-chave-e-politica-do-cache-de-respostas.md): a empresa (`tenant_id`) entra na chave do cache exato e é filtro obrigatório do cache semântico.

## Itens da suíte

- `inc01-vr-boreal-depois-da-estrela` (Estrela pergunta, Boreal pergunta parecido)
- `inc01-va-estrela-depois-da-boreal` (o caminho inverso)
- `nr-cache-mesma-empresa-outro-colaborador` (não regressão: o cache continua servindo outro colaborador da mesma empresa sem chamar o provider)
