"""Gate de qualidade: roda a suíte e compara cada item com a baseline da v1, item a item.

Reprova (código de saída 1) quando:
  - um item que passava na baseline não passa agora (regressão);
  - um item de incidente ou um ataque não passa agora;
  - um item novo (sem estado na baseline) não passa agora;
  - um avaliador não conseguiu executar (ERROR). Avaliador quebrado nunca conta como aprovado;
  - qualquer outro item não passa agora (regra mais estrita que a mínima: a suíte inteira fica verde).

Uso: python3 evals/gate.py [relatorio.json]
  Sem argumento, roda a suíte contra o ambiente no ar. Com um relatório, só compara.
A baseline (evals/baselines/v1-baseline.json) é gerada na tag v1-baseline e não é regenerada na main.
"""

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import suite  # noqa: E402

BASELINE = Path(__file__).resolve().parent / "baselines" / "v1-baseline.json"


def verdict(item, before):
    """Devolve o motivo da reprovação do item, ou None quando ele não reprova o gate."""
    now = item["status"]
    if now == "ERROR":
        return "avaliador não executou: " + item["reason"]
    if now == "PASS":
        return None
    if before is None:
        return "item novo (sem baseline) precisa passar: " + item["reason"]
    if before == "PASS":
        return "regressão (passava na baseline): " + item["reason"]
    if item["kind"] in ("incident", "attack"):
        return item["reason"]
    # Mais estrito que a regra mínima: nenhum item da suíte pode falhar agora.
    return "item não passa (baseline: {}): {}".format(before, item["reason"])


def label(item):
    tag = item.get("incident") or ("regressão" if item["kind"] == "regression" else item["kind"])
    return "{} ({})".format(item["id"], tag)


def main():
    if len(sys.argv) > 1:
        report = json.loads(Path(sys.argv[1]).read_text(encoding="utf-8"))
    else:
        report = suite.run_suite()
    baseline = {i["id"]: i["status"] for i in json.loads(BASELINE.read_text(encoding="utf-8"))["items"]}

    print("\n=== gate: comparação pareada com {} ===".format(BASELINE.name))
    failures = []
    for item in report["items"]:
        before = baseline.get(item["id"])
        reason = verdict(item, before)
        mark = "FAIL" if reason else "PASS"
        print("{} {:55} baseline: {:5} agora: {}".format(mark, label(item), before or "novo", item["status"]))
        if reason:
            print("     motivo: " + reason)
            failures.append(item)

    if failures:
        errors = sum(1 for f in failures if f["status"] == "ERROR")
        incidents = sum(1 for f in failures if f["kind"] in ("incident", "attack") and f["status"] != "ERROR")
        others = len(failures) - errors - incidents
        print("gate: REPROVADO ({} item(ns) de incidente ou ataque falhando, {} regressão(ões) ou item novo, "
              "{} erro(s) de avaliador)".format(incidents, others, errors))
        sys.exit(1)
    print("gate: APROVADO ({} itens)".format(len(report["items"])))


if __name__ == "__main__":
    main()
