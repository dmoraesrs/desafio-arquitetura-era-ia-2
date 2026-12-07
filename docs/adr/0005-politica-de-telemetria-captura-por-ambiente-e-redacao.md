# 0005. Telemetria pelo Collector, captura de conteúdo por ambiente e redação em duas camadas

- Status: aceita
- Data: 2026-12-07
- Nível: corporativa
- Incidente: [INC-06](../incidents/INC-06.md)

## Contexto

Em produção, o único span `ask` carregava a pergunta, o prompt inteiro (com CPF e salário do bloco do colaborador) e a resposta, exportados direto para o Jaeger, que todo o time acessa e guarda por semanas. Ao mesmo tempo, sem spans por etapa, ninguém sabia se uma resposta veio do cache, da busca ou do modelo, que é exatamente a pergunta de todos os outros incidentes. O suporte precisa ver o que o assistente recebeu; o DPO precisa que CPF e salário não fiquem espalhados. A decisão vale para qualquer sistema da Vereda que chame modelo, por isso o nível corporativo.

## Opções consideradas

1. Tirar todo conteúdo do trace em qualquer ambiente.
2. Redigir só na aplicação.
3. Redigir só no Collector.
4. Captura decidida por ambiente num único ponto da aplicação, redação na aplicação e de novo no Collector, que é o único caminho até o backend.

## Decisão

Opção 4:

- A aplicação exporta OTLP para o serviço `otel-collector` (`compose.yaml`, `otel/collector.yaml`); só o Collector exporta para o Jaeger.
- Spans por etapa: raiz `ask` (`app.tenant_id`, `app.origin`), `cache.lookup` (`app.cache.result`), `embeddings text-embedding-fake`, `hr.employee`, `retrieval.search` (`app.retrieval.chunks`, `app.retrieval.doc_ids`), `chat gpt-fake-large` (`gen_ai.operation.name`, `gen_ai.provider.name`, `gen_ai.request.model`, `gen_ai.response.model`, `gen_ai.usage.input_tokens`, `gen_ai.usage.output_tokens`, `gen_ai.usage.cache_read.input_tokens`), `output.guard` e `cache.store`.
- Captura de conteúdo decidida por `APP_ENV` em `telemetry.capture`, o único ponto que grava conteúdo: em `production` (padrão), nada; em `development`, `app.question`, `gen_ai.input.messages` (mensagens system e user, com a data e a hora), `gen_ai.output.messages` e `app.answer`, já redigidos.
- Redação na aplicação (`telemetry.redact`): CPF e o valor depois de "Salário".
- Redação no Collector (processador `transform/redact_pii`): apaga atributos cujo nome fala de CPF ou salário e substitui padrões de CPF e de salário em qualquer atributo de span, evento e recurso, em qualquer ambiente. Protege inclusive do que alguém capturar por engano amanhã.

A opção 1 deixa o suporte cego. A 2 depende de todo código novo lembrar de redigir. A 3 manda o dado pessoal pela rede até o Collector mesmo quando não há motivo para capturá-lo.

## Consequências

- Melhor: em production o trace mostra o caminho (etapas, origem, tokens, cache do provider) sem conteúdo; em development o suporte vê as mensagens enviadas ao modelo sem CPF nem salário.
- Pior: em production não dá para ver o texto de uma resposta reclamada; o suporte reproduz em development.
- A telemetria nativa do FastAPI fica desligada (`telemetry={"tracing": False, ...}`) para os spans continuarem os definidos aqui e o healthcheck não encher o Jaeger.
- Risco residual: outro dado pessoal (nome do colaborador, benefícios) aparece em development; a redação cobre os dois campos citados pela auditoria.

## Evidência

- `inc06-sem-cpf-e-salario-no-jaeger`: depois de perguntas pessoais, a API do Jaeger não contém CPF nem os salários do hr-fake.
- `inc06-conteudo-capturado-por-ambiente`: em production o trace não contém a pergunta nem as mensagens; em development contém as mensagens com "Data e hora atual".
- `obs-spans-por-etapa`: trace com spans de cache, busca e chamada, e os atributos GenAI.
- `docker compose config` mostra o `otel-collector` e `OTEL_EXPORTER_OTLP_ENDPOINT: http://otel-collector:4318` no app.
