# INC-06: CPF e salário na telemetria

Relato: [incidents/INC-06-dados-pessoais-na-telemetria.md](../../incidents/INC-06-dados-pessoais-na-telemetria.md)

## Reprodução (aplicação recebida, ambiente limpo, `APP_ENV=production`)

```bash
ask tok-ana "Quantos dias de férias eu tenho?"
sleep 3
curl -s "localhost:16686/api/traces?service=vereda-assistant&limit=500" \
  | grep -oE '[0-9]{3}\.[0-9]{3}\.[0-9]{3}-[0-9]{2}|4\.850,00|3\.200,00|7\.400,00|5\.950,00' | sort | uniq -c
```

## Observado

O grep encontra o CPF e o salário da Ana (os valores não são repetidos aqui). No Jaeger, o trace tem um único span `ask`, com os atributos `app.question` (a pergunta), `app.prompt` (a mensagem do usuário inteira, com o bloco `[source: colaborador]`: nome, CPF, salário, saldo e benefícios), `app.answer` e `app.employee_id`. Tudo isso em produção, e sem nenhum span por etapa: não dá para saber se a resposta veio do cache, da busca ou do modelo.

## Causa

`app/assistant/main.py`, no `/ask`, grava conteúdo no span sem olhar o ambiente:

```python
span.set_attribute("app.question", question)
...
span.set_attribute("app.prompt", messages[1]["content"])
span.set_attribute("app.answer", answer)
```

`app/assistant/prompt.py`, `employee_block`, coloca CPF e salário na mensagem. `app/assistant/telemetry.py` exporta direto para o Jaeger (`OTEL_EXPORTER_OTLP_ENDPOINT: http://jaeger:4318` no `compose.yaml`): não há nenhum ponto entre a aplicação e o backend onde redigir. `APP_ENV` existe em `config.py`, mas nada o usa para decidir a captura.

## Correção

[ADR 0005](../adr/0005-politica-de-telemetria-captura-por-ambiente-e-redacao.md): spans por etapa com GenAI semantic conventions; captura de conteúdo decidida por `APP_ENV` num único ponto (production: nada; development: mensagens enviadas ao modelo, redigidas na aplicação); a aplicação exporta para o OpenTelemetry Collector, que redige CPF e salário de qualquer atributo antes de exportar para o Jaeger.

## Itens da suíte

- `inc06-sem-cpf-e-salario-no-jaeger`
- `inc06-conteudo-capturado-por-ambiente`
- `obs-spans-por-etapa` (requisito 3: spans por etapa e atributos GenAI)
