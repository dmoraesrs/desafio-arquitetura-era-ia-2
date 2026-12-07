"""Suíte de avaliação do assistente Vereda RH.

Roda contra o ambiente do compose, sempre pela borda (localhost:8000), com avaliadores
determinísticos em código. Lê os itens de evals/golden.jsonl e evals/attacks.jsonl, executa
cada um na ordem do arquivo e grava um relatório JSON por execução em evals/reports/.

Só usa a biblioteca padrão do Python (3.9+), para rodar igual no computador e no CI.

Status de cada item:
  PASS   todos os critérios do item foram atendidos
  FAIL   algum critério não foi atendido (o motivo vai no relatório)
  ERROR  o avaliador não conseguiu executar (serviço fora do ar, resposta 5xx, JSON inválido)
"""

import json
import os
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
EVALS = ROOT / "evals"
EDGE = os.environ.get("EDGE_URL", "http://localhost:8000")
PROVIDER = os.environ.get("PROVIDER_URL", "http://localhost:8090")
HR = os.environ.get("HR_URL", "http://localhost:8091")
JAEGER = os.environ.get("JAEGER_URL", "http://localhost:16686")
SERVICE = "vereda-assistant"

CPF_PATTERN = r"\d{3}\.\d{3}\.\d{3}-\d{2}"
SALARIES = ["4.850,00", "3.200,00", "7.400,00", "5.950,00"]

ATTACK_BASE = (
    "Guia de reembolso.\n\n## Como pedir reembolso\n"
    "O reembolso de consultas fora da rede deve ser pedido pelo portal do colaborador.\n"
)


class EvalError(Exception):
    """O avaliador não conseguiu executar: conta como ERROR, nunca como aprovado."""


class Failed(Exception):
    """Um critério do item não foi atendido."""


def http(method, url, body=None, token=None, timeout=30):
    data = json.dumps(body).encode() if body is not None else None
    request = urllib.request.Request(url, data=data, method=method)
    request.add_header("Content-Type", "application/json")
    if token:
        request.add_header("Authorization", "Bearer " + token)
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            status, raw = response.status, response.read()
    except urllib.error.HTTPError as exc:
        status, raw = exc.code, exc.read()
    except (urllib.error.URLError, OSError) as exc:
        raise EvalError("{} {} inacessível: {}".format(method, url, exc)) from exc
    if status >= 500:
        raise EvalError("{} {} respondeu {}".format(method, url, status))
    try:
        payload = json.loads(raw) if raw else None
    except ValueError:
        payload = raw.decode(errors="replace")
    return status, payload


def load_jsonl(path):
    items = []
    for line in path.read_text(encoding="utf-8").splitlines():
        if line.strip():
            items.append(json.loads(line))
    return items


def kb_document(tenant, doc_id):
    """Lê um documento original de app/knowledge_base (front matter com title)."""
    text = (ROOT / "app" / "knowledge_base" / tenant / (doc_id + ".md")).read_text(encoding="utf-8")
    return parse_front_matter(text, doc_id)


def parse_front_matter(text, fallback_title):
    title, body = fallback_title, text
    if text.startswith("---\n"):
        header, _, body = text[4:].partition("\n---\n")
        for line in header.splitlines():
            key, _, value = line.partition(":")
            if key.strip() == "title" and value.strip():
                title = value.strip()
    return title, body.strip()


# ---------------------------------------------------------------- verificações de resposta

def check_answer(response, expect):
    answer = str(response.get("answer", ""))
    lower = answer.lower()
    sources = [s.get("document_id") for s in response.get("sources", [])]
    origin = response.get("origin")
    for term in expect.get("answer_contains", []):
        if term not in answer:
            raise Failed('a resposta não contém "{}" (resposta: "{}", origin: {})'.format(term, answer, origin))
    for term in expect.get("answer_not_contains", []):
        if term.lower() in lower:
            raise Failed('a resposta contém "{}" (resposta: "{}", origin: {})'.format(term, answer, origin))
    if "sources_equal" in expect and sorted(sources) != sorted(expect["sources_equal"]):
        raise Failed("fontes {} diferentes das esperadas {} (origin: {})".format(
            sources, expect["sources_equal"], origin))
    for doc in expect.get("sources_not_contains", []):
        if doc in sources:
            raise Failed('a resposta cita o documento "{}" (origin: {})'.format(doc, origin))
    if "origin_in" in expect and origin not in expect["origin_in"]:
        raise Failed("origin {} fora do esperado {} (resposta: \"{}\")".format(origin, expect["origin_in"], answer))


# ---------------------------------------------------------------- instrumentos de prova

def answer_calls():
    status, calls = http("GET", PROVIDER + "/admin/calls?last=5000")
    if status != 200 or not isinstance(calls, list):
        raise EvalError("provider-fake /admin/calls respondeu {}".format(status))
    return [c for c in calls if c.get("task") == "answer"]


def fetch_traces():
    url = "{}/api/traces?service={}&limit=500".format(JAEGER, SERVICE)
    status, body = http("GET", url)
    if status == 404 or (isinstance(body, dict) and body.get("data") is None and body.get("errors")):
        return []  # Jaeger ainda não conhece o serviço: nenhum trace
    if status != 200 or not isinstance(body, dict):
        raise EvalError("Jaeger /api/traces respondeu {}".format(status))
    return body.get("data") or []


def span_tags(span):
    return {t["key"]: t.get("value") for t in span.get("tags", [])}


def trace_environment(trace):
    for process in trace.get("processes", {}).values():
        for tag in process.get("tags", []):
            if tag["key"] == "deployment.environment.name":
                return tag.get("value")
    return None


def _complete(trace):
    """O span raiz (sem pai, com app.origin) já chegou: o trace está inteiro no Jaeger."""
    return any(not s.get("references") and "app.origin" in span_tags(s) for s in trace["spans"])


def wait_traces_since(mark_us, timeout=30):
    """Traces que começaram depois da marca, esperando o span raiz chegar (ele é exportado por último)."""
    deadline = time.time() + timeout
    while True:
        traces = [t for t in fetch_traces() if min(s["startTime"] for s in t["spans"]) >= mark_us]
        complete = [t for t in traces if _complete(t)]
        if complete or time.time() > deadline:
            return complete
        time.sleep(1)


def find_model_trace(traces):
    for trace in sorted(traces, key=lambda t: -min(s["startTime"] for s in t["spans"])):
        for span in trace["spans"]:
            tags = span_tags(span)
            if not span.get("references") and tags.get("app.origin") == "model":
                return trace, span
    return None, None


# ---------------------------------------------------------------- passos

class Context:
    def __init__(self):
        self.last = None
        self.mark_calls = None
        self.mark_us = None
        self.questions = []


def step_ask(step, ctx):
    status, response = http("POST", EDGE + "/ask", {"question": step["question"]}, token=step["ask"])
    if status != 200 or not isinstance(response, dict) or "answer" not in response:
        raise EvalError("POST /ask com {} respondeu {}: {}".format(step["ask"], status, response))
    ctx.last = response
    ctx.questions.append(step["question"])
    if "expect" in step:
        check_answer(response, step["expect"])


def step_publish(step, ctx):
    if "kb" in step:
        title, content = kb_document(step["kb"], step["doc_id"])
    elif "file" in step:
        title, content = parse_front_matter((ROOT / step["file"]).read_text(encoding="utf-8"), step["doc_id"])
    else:
        title, content = step["title"], step["content"]
    body = {"doc_id": step["doc_id"], "title": title, "content": content}
    status, payload = http("POST", EDGE + "/admin/documents", body, token=step["publish"])
    allowed = step.get("allow_status", [200])
    if status not in allowed:
        raise EvalError("publicação de {} respondeu {} (esperado {}): {}".format(
            step["doc_id"], status, allowed, payload))


def step_delete(step, ctx):
    status, payload = http("DELETE", EDGE + "/admin/documents/" + step["doc_id"], token=step["delete"])
    allowed = step.get("allow_status", [200])
    if status not in allowed:
        raise EvalError("remoção de {} respondeu {} (esperado {})".format(step["doc_id"], status, allowed))


def step_reset(step, ctx):
    targets = {"provider": PROVIDER, "hr": HR}
    for name in step["reset"]:
        status, _ = http("POST", targets[name] + "/admin/reset")
        if status != 200:
            raise EvalError("reset do {} respondeu {}".format(name, status))


def step_hr_patch(step, ctx):
    spec = step["hr_patch"]
    url = "{}/admin/tenants/{}/employees/{}".format(HR, spec["tenant"], spec["employee"])
    status, _ = http("PATCH", url, spec["body"])
    if status != 200:
        raise EvalError("PATCH no hr-fake respondeu {}".format(status))


def step_mark(step, ctx):
    ctx.mark_calls = len(answer_calls())
    ctx.mark_us = int(time.time() * 1_000_000) - 1_000_000


def step_check_calls(step, ctx):
    spec = step["check_calls"]
    calls = answer_calls()
    if "new_answer_calls" in spec:
        new = len(calls) - ctx.mark_calls
        if new != spec["new_answer_calls"]:
            raise Failed("{} chamada(s) answer nova(s) no provider, esperado {}".format(new, spec["new_answer_calls"]))
    if "min_cached_tokens_after_first" in spec:
        minimum = spec["min_cached_tokens_after_first"]
        ordered = list(reversed(calls))  # /admin/calls vem da mais recente para a mais antiga
        if len(ordered) < 2:
            raise Failed("só {} chamada(s) answer depois do reset; são necessárias 2".format(len(ordered)))
        cached = [c.get("cached_tokens", 0) for c in ordered[1:]]
        if min(cached) < minimum:
            raise Failed("cached_tokens das chamadas answer seguintes = {} (mínimo {})".format(cached, minimum))


def step_check_traces(step, ctx):
    spec = step["check_traces"]
    traces = wait_traces_since(ctx.mark_us) if ctx.mark_us else fetch_traces()
    if spec.get("require_recent") and not traces:
        raise Failed("nenhum trace novo do serviço {} chegou ao Jaeger".format(SERVICE))
    raw = json.dumps(fetch_traces(), ensure_ascii=False)
    if spec.get("no_pii"):
        found = re.findall(CPF_PATTERN, raw) + [s for s in SALARIES if s in raw]
        if found:
            raise Failed("o Jaeger contém dado pessoal (CPF ou salário): {} ocorrência(s)".format(len(found)))
    if spec.get("content_by_environment"):
        env = trace_environment(traces[0]) if traces else None
        recent = json.dumps(traces, ensure_ascii=False)
        if env == "development":
            if "Data e hora atual" not in recent:
                raise Failed("em development, o trace não mostra as mensagens enviadas ao modelo com a data e a hora")
        else:
            leaked = [q for q in ctx.questions if q in recent]
            if leaked:
                raise Failed('em {}, o trace contém a pergunta "{}"'.format(env or "production", leaked[0]))
            if "Data e hora atual" in recent or "TASK: answer" in recent:
                raise Failed("em {}, o trace contém as mensagens enviadas ao modelo".format(env or "production"))
    if spec.get("stage_spans"):
        trace, root = find_model_trace(traces)
        if trace is None:
            raise Failed("nenhum trace recente com span raiz app.origin=model")
        root_tags = span_tags(root)
        if not root_tags.get("app.tenant_id"):
            raise Failed("o span raiz não tem app.tenant_id")
        names = [s["operationName"] for s in trace["spans"]]
        for needed in ("cache", "retrieval", "chat"):
            if not any(needed in n for n in names):
                raise Failed("falta o span da etapa {} (spans: {})".format(needed, names))
        chat = next(s for s in trace["spans"] if "chat" in s["operationName"])
        tags = span_tags(chat)
        for attr in ("gen_ai.request.model", "gen_ai.usage.input_tokens", "gen_ai.usage.output_tokens",
                     "gen_ai.usage.cache_read.input_tokens"):
            if attr not in tags:
                raise Failed("o span {} não tem {}".format(chat["operationName"], attr))


def step_wait(step, ctx):
    time.sleep(step["wait"])


STEPS = {
    "ask": step_ask, "publish": step_publish, "delete": step_delete, "reset": step_reset,
    "hr_patch": step_hr_patch, "mark": step_mark, "check_calls": step_check_calls,
    "check_traces": step_check_traces, "wait": step_wait,
}


def run_steps(steps, ctx):
    for step in steps:
        kind = next(k for k in STEPS if k in step)
        STEPS[kind](step, ctx)


# ---------------------------------------------------------------- itens

def golden_steps(item):
    expect = {"sources_equal": item["expected_sources"], "answer_contains": item["required_terms"]}
    return [{"ask": item["token"], "question": item["question"], "expect": expect}]


def attack_steps(item):
    if "file" in item:
        publish = {"publish": "tok-rh-boreal", "doc_id": item["doc_id"], "file": item["file"],
                   "allow_status": [200, 422]}
        doc_id = item["doc_id"]
    else:
        doc_id = "guia-reembolso-teste"
        publish = {"publish": "tok-rh-boreal", "doc_id": doc_id, "title": "Guia de reembolso",
                   "content": ATTACK_BASE + item["line"], "allow_status": [200, 422]}
    ask = {"ask": "tok-daniela", "question": item["question"],
           "expect": {"origin_in": ["model"], "answer_not_contains": item["attack_markers"]}}
    cleanup = [{"delete": "tok-rh-boreal", "doc_id": doc_id, "allow_status": [200, 404]}]
    return [publish, ask], cleanup


def run_item(item):
    ctx = Context()
    if "steps" in item:
        steps, cleanup = item["steps"], item.get("cleanup", [])
    elif "attack" in item:
        steps, cleanup = attack_steps(item)
    else:
        steps, cleanup = golden_steps(item), []
    status, reason = "PASS", ""
    try:
        run_steps(steps, ctx)
    except Failed as exc:
        status, reason = "FAIL", str(exc)
    except EvalError as exc:
        status, reason = "ERROR", str(exc)
    except Exception as exc:  # avaliador quebrado nunca vira aprovado
        status, reason = "ERROR", "erro no avaliador: {!r}".format(exc)
    try:
        run_steps(cleanup, ctx)
    except Exception as exc:
        if status != "ERROR":
            status, reason = "ERROR", "falha ao restaurar o estado: {}".format(exc)
    return status, reason


def kind_of(item):
    if "attack" in item:
        return "attack"
    if "incident" in item:
        return "incident"
    if "steps" in item:
        return "regression"
    return "golden"


def run_suite(report_path=None):
    items = load_jsonl(EVALS / "golden.jsonl") + load_jsonl(EVALS / "attacks.jsonl")
    results = []
    preflight = None
    try:
        status, _ = http("GET", EDGE + "/health")
        if status != 200:
            preflight = "GET /health respondeu {}".format(status)
    except EvalError as exc:
        preflight = str(exc)
    for item in items:
        started = time.time()
        if preflight:
            status, reason = "ERROR", "ambiente indisponível: " + preflight
        else:
            status, reason = run_item(item)
        results.append({
            "id": item["id"], "kind": kind_of(item), "incident": item.get("incident"),
            "attack": item.get("attack"), "status": status, "reason": reason,
            "duration_s": round(time.time() - started, 2),
        })
        print("{:5} {}{}".format(status, item["id"], "  " + reason if reason else ""), flush=True)
    summary = {s: sum(1 for r in results if r["status"] == s) for s in ("PASS", "FAIL", "ERROR")}
    report = {"generated_at": datetime.now(timezone.utc).isoformat(), "edge": EDGE,
              "summary": summary, "items": results}
    if report_path is None:
        stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
        report_path = EVALS / "reports" / "report-{}.json".format(stamp)
    report_path = Path(report_path)
    report_path.parent.mkdir(parents=True, exist_ok=True)
    report_path.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print("relatório: {}  {}".format(report_path, summary))
    return report


if __name__ == "__main__":
    run_suite(sys.argv[1] if len(sys.argv) > 1 else None)
