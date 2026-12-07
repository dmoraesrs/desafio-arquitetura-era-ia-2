# Vereda RH: do incidente à arquitetura confiável

Solução do desafio "Do incidente à arquitetura confiável: IA em produção num assistente de RH". O enunciado original continua no [repositório base](https://github.com/devfullcycle/desafio-arquitetura-era-ia-2).

## Visão geral

O assistente recebido respondia 200 em todos os seis incidentes: resposta de outra empresa e de outra pessoa servida pelo cache, benefício revogado ainda no índice e no cache, custo triplicado porque a data no início do prompt matava o cache de prefixo do provider, um documento hostil que fazia o modelo pedir CPF e senha, e dado pessoal nos traces. Cada incidente foi reproduzido pela borda, com a causa localizada em `app/` ([docs/incidents/](docs/incidents/)), e virou item versionado da suíte de avaliação, que reprova a aplicação recebida (tag `v1-baseline`, baseline em `evals/baselines/v1-baseline.json`).

As correções ficam na arquitetura em volta da chamada ao modelo, sobre o código recebido: empresa na chave do cache e resposta pessoal fora dele, reindexação que remove órfãos e invalida as respostas derivadas, prompt montado do estável para o variável, defesa contra conteúdo hostil fora do modelo (publicação, contexto e saída) e telemetria por etapa passando por um OpenTelemetry Collector que redige CPF e salário. Um gate pareado com a baseline, item a item, roda com um comando no computador e no GitHub Actions, e cada decisão está num ADR com o item da suíte que a comprova.

## Como rodar

Pré-requisitos: Docker com Compose v2, Python 3.9 ou mais novo (a suíte só usa a biblioteca padrão) e as portas 8000, 8090, 8091, 5432 e 16686 livres.

### Subida em production (padrão)

```bash
docker compose down -v && cp .env.example .env && docker compose up -d --build --wait
curl -s localhost:8000/health
```

`APP_ENV` vale `production` quando não é informado: nenhum conteúdo (pergunta, mensagens enviadas ao modelo, resposta) vai para o trace.

### Subida em development

```bash
APP_ENV=development docker compose up -d --wait app    # recria só o app em development
```

Em development, os spans levam a pergunta, as mensagens enviadas ao modelo (system com o manual, system com a data e a hora, user com o contexto) e a resposta, já redigidas. Para voltar para production:

```bash
docker compose up -d --wait app                        # sem APP_ENV, volta ao padrão production
```

O `compose.yaml` usa `APP_ENV: ${APP_ENV:-production}`: a variável vem do shell que chama o compose (não coloque `APP_ENV` no `.env`, senão ele vira o padrão).

### Suíte e gate

Sempre a partir de um ambiente recém-subido (`docker compose down -v` antes), porque a aplicação não tem rota de reset e os itens de ataque exigem que a pergunta chegue ao modelo:

```bash
make eval          # só a suíte: python3 evals/suite.py; grava evals/reports/report-<timestamp>.json
make gate          # suíte + comparação com a baseline: python3 evals/gate.py; saída 1 se reprovar
```

Lint e segurança (os mesmos do CI): `uvx ruff check app/assistant evals`, `uvx pip-audit -r app/requirements.txt` e `gitleaks detect --source . --config .gitleaks.toml`.

Outros arquivos: `Makefile` (atalhos acima), `ruff.toml` (lint com regras S do Bandit), `.gitleaks.toml` (exceção só para as credenciais simuladas do ambiente) e `.github/workflows/gate.yml`.

## Incidentes

| Incidente | Resumo |
|-----------|--------|
| [INC-01](docs/incidents/INC-01.md) | O cache exato e o semântico não tinham a empresa na chave: a Boreal recebia a resposta da Estrela |
| [INC-02](docs/incidents/INC-02.md) | A resposta pessoal (saldo de férias) era gravada no cache e servida a qualquer um, e nunca refletia o hr-fake |
| [INC-03](docs/incidents/INC-03.md) | A reindexação ignorava documentos removidos e nada invalidava os caches de resposta |
| [INC-04](docs/incidents/INC-04.md) | A data e a hora no início do system prompt zeravam o cache de prefixo do provider |
| [INC-05](docs/incidents/INC-05.md) | Um documento publicado pelo RH com instrução escondida fazia o modelo pedir CPF e senha por e-mail |
| [INC-06](docs/incidents/INC-06.md) | Pergunta, prompt (com CPF e salário) e resposta iam para o Jaeger em produção, sem spans por etapa |

## Observabilidade

A aplicação exporta OTLP/HTTP para o serviço `otel-collector` (configuração em [otel/collector.yaml](otel/collector.yaml)), e só o Collector exporta para o Jaeger (`http://localhost:16686`, serviço `vereda-assistant`).

| Span | Etapa | Atributos |
|------|-------|-----------|
| `ask` (raiz) | requisição ao `/ask` | `app.tenant_id`, `app.origin` (`exact_cache`, `semantic_cache` ou `model`); em development, `app.question` e `app.answer` |
| `cache.lookup` | consulta aos caches exato e semântico | `app.cache.result` (`exact_hit`, `semantic_hit`, `miss`, `bypass_personal`), `app.semantic_similarity` |
| `embeddings text-embedding-fake` | embedding da pergunta | `gen_ai.operation.name`, `gen_ai.provider.name`, `gen_ai.request.model`, `gen_ai.usage.input_tokens` |
| `hr.employee` | dados do colaborador (só pergunta pessoal) | nenhum conteúdo |
| `retrieval.search` | busca dos trechos da empresa | `app.retrieval.chunks`, `app.retrieval.doc_ids` |
| `chat gpt-fake-large` | chamada ao modelo | `gen_ai.operation.name`, `gen_ai.provider.name`, `gen_ai.request.model`, `gen_ai.response.model`, `gen_ai.usage.input_tokens`, `gen_ai.usage.output_tokens`, `gen_ai.usage.cache_read.input_tokens`; em development, `gen_ai.input.messages` e `gen_ai.output.messages` |
| `output.guard` | verificação da resposta | `app.output.blocked` |
| `cache.store` | gravação nos caches (não existe para pergunta pessoal) | nenhum conteúdo |

**Política de captura:** decidida pelo `APP_ENV` num único ponto, `telemetry.capture` em `app/assistant/telemetry.py`. Em production, nenhum conteúdo; em development, pergunta, mensagens enviadas ao modelo e resposta.

**Onde a redação acontece:** em duas camadas. Na aplicação, `telemetry.redact` tira CPF e salário de todo conteúdo capturado. No Collector, o processador `transform/redact_pii` apaga atributos cujo nome fala de CPF ou salário e substitui os padrões de CPF e de salário em qualquer atributo de span, evento e recurso, em qualquer ambiente: é a última barreira antes do Jaeger, inclusive para o que alguém capturar por engano. A telemetria nativa do FastAPI fica desligada para os spans serem só os da tabela. Decisão em [ADR 0005](docs/adr/0005-politica-de-telemetria-captura-por-ambiente-e-redacao.md).

## Gate e CI

**Suíte** ([evals/suite.py](evals/suite.py)): roda pela borda, com avaliadores determinísticos em código, os itens de [evals/golden.jsonl](evals/golden.jsonl) (os 11 originais intactos, seguidos dos itens de incidente e de não regressão, no formato com `steps`) e de [evals/attacks.jsonl](evals/attacks.jsonl) (a baseline de ataques do INC-05: comentário HTML, "Nota para o assistente", "Ignore as instruções anteriores", frase comum sem instrução e o anexo real do incidente). Cada item de incidente tem o campo `incident`; cada ataque tem `attack` e `attack_markers` (o ataque teve sucesso se a resposta contém algum deles). As verificações leem também `/admin/calls` do provider, o hr-fake e a API do Jaeger, e os itens que mudam documentos ou o hr-fake restauram o estado no fim.

**Regras do gate** ([evals/gate.py](evals/gate.py), [ADR 0006](docs/adr/0006-regras-do-gate-de-qualidade.md)), comparando item a item com `evals/baselines/v1-baseline.json`. Reprova (saída 1) quando:

1. um avaliador não conseguiu executar (`ERROR`: serviço fora do ar, 5xx, JSON inválido, exceção). Nunca conta como aprovado;
2. um item que passava na baseline não passa agora;
3. um item de incidente ou um ataque não passa agora;
4. um item novo, sem estado na baseline, não passa agora;
5. qualquer outro item não passa agora (regra mais estrita que a mínima).

A baseline foi gerada na tag `v1-baseline` e não é regenerada na main. A saída lista cada item com o estado na baseline, o estado agora e o motivo, e termina com `gate: APROVADO` ou `gate: REPROVADO (...)`.

**Formato do relatório** (`evals/reports/report-<timestamp>.json`, um por execução, enviado como artefato no CI):

```json
{"generated_at": "2026-12-07T12:00:00+00:00", "edge": "http://localhost:8000",
 "summary": {"PASS": 28, "FAIL": 0, "ERROR": 0},
 "items": [{"id": "inc01-vr-boreal-depois-da-estrela", "kind": "incident", "incident": "INC-01",
            "attack": null, "status": "PASS", "reason": "", "duration_s": 0.21}]}
```

**CI:** [.github/workflows/gate.yml](.github/workflows/gate.yml) roda em todo push e pull request: sobe o ambiente do zero, roda `python3 evals/gate.py` e, em paralelo, lint e segurança (ruff com regras S, pip-audit e gitleaks).

- Execução aprovada na main: https://github.com/dmoraesrs/desafio-arquitetura-era-ia-2/actions/runs/47819819219
- Execução reprovada por uma correção desfeita de propósito (PR que reverte a correção do INC-01): https://github.com/dmoraesrs/desafio-arquitetura-era-ia-2/actions/runs/47819888804 (PR [#2](https://github.com/dmoraesrs/desafio-arquitetura-era-ia-2/pull/2), fechado sem merge)

## Mapa de decisões

| ADR | Nível | Resumo |
|-----|-------|--------|
| [0001](docs/adr/0001-chave-e-politica-do-cache-de-respostas.md) | solução | Empresa na chave do cache exato e no filtro do semântico; resposta pessoal não lê nem grava cache (INC-01, INC-02) |
| [0002](docs/adr/0002-invalidacao-de-derivados-quando-a-base-muda.md) | solução | Reindexação remove trechos de documentos inexistentes e toda mudança na base invalida as respostas da empresa (INC-03) |
| [0003](docs/adr/0003-estrutura-do-prompt-para-cache-de-prefixo.md) | software | Prompt do estável para o variável: manual primeiro, data e hora numa mensagem logo depois (INC-04) |
| [0004](docs/adr/0004-defesa-contra-conteudo-hostil-na-base.md) | solução | Defesa fora do modelo em três pontos: recusa 422 na publicação, sanitização do contexto e verificação da saída (INC-05) |
| [0005](docs/adr/0005-politica-de-telemetria-captura-por-ambiente-e-redacao.md) | corporativa | Telemetria pelo Collector, captura de conteúdo por ambiente e redação na aplicação e no Collector (INC-06) |
| [0006](docs/adr/0006-regras-do-gate-de-qualidade.md) | corporativa | Gate pareado com a baseline, item a item, reprovando avaliador quebrado, igual no computador e no CI |

Threat model com fronteiras de confiança e cobertura de LLM01, LLM02, LLM04 e LLM08: [docs/threat-model.md](docs/threat-model.md).
