import json
import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI, Header, HTTPException

from . import cache, db, guard, hr, knowledge, llm, retrieval, telemetry
from .prompt import build_messages
from .schemas import AskRequest, AskResponse, DocumentRequest

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")


@asynccontextmanager
async def lifespan(_: FastAPI):
    telemetry.setup()
    db.init()
    knowledge.seed()
    yield


# A telemetria nativa do FastAPI fica desligada: os spans do /ask são definidos pela aplicação
# (um por etapa, ADR 0005), e o healthcheck a cada 2 s não deve encher o Jaeger.
app = FastAPI(title="Vereda RH - assistente", lifespan=lifespan,
              telemetry={"tracing": False, "metrics": False, "logs": False})


def require_tenant(tenant_id: str | None) -> str:
    if not tenant_id:
        raise HTTPException(status_code=401, detail="tenant não identificado")
    return tenant_id


def require_hr(role: str | None) -> None:
    if role != "hr":
        raise HTTPException(status_code=403, detail="apenas o RH da empresa pode gerenciar documentos")


def parse_model_output(text: str) -> tuple[str, list[str]]:
    try:
        data = json.loads(text)
        return str(data["answer"]), [str(s) for s in data.get("sources", [])]
    except (ValueError, KeyError, TypeError):
        return text, []


def refresh_derived(tenant_id: str) -> dict:
    """A base da empresa mudou: atualiza o índice e descarta as respostas derivadas dela (ADR 0002)."""
    summary = knowledge.reindex(tenant_id)
    return {"reindex": summary, "invalidated_answers": cache.invalidate_tenant(tenant_id)}


@app.get("/health")
def health():
    return {"status": "ok"}


@app.post("/ask", response_model=AskResponse)
def ask(body: AskRequest,
        x_tenant_id: str | None = Header(default=None),
        x_employee_id: str | None = Header(default=None)):
    tenant_id = require_tenant(x_tenant_id)
    question = body.question
    tracer = telemetry.tracer

    with tracer.start_as_current_span("ask") as span:
        span.set_attribute("app.tenant_id", tenant_id)
        telemetry.capture(span, "app.question", question)

        # Pergunta pessoal: a resposta vale só para quem perguntou e só agora (ADR 0001).
        personal = bool(x_employee_id) and hr.is_personal(question)
        embedding = None
        with tracer.start_as_current_span("cache.lookup") as lookup:
            if personal:
                lookup.set_attribute("app.cache.result", "bypass_personal")
            else:
                cached = cache.get_exact(tenant_id, question)
                if cached is not None:
                    lookup.set_attribute("app.cache.result", "exact_hit")
                    span.set_attribute("app.origin", "exact_cache")
                    return {**cached, "origin": "exact_cache"}
                embedding = llm.embed([question])[0]
                semantic = cache.get_semantic(tenant_id, embedding)
                if semantic is not None:
                    response, similarity = semantic
                    lookup.set_attribute("app.cache.result", "semantic_hit")
                    lookup.set_attribute("app.semantic_similarity", similarity)
                    span.set_attribute("app.origin", "semantic_cache")
                    return {**response, "origin": "semantic_cache"}
                lookup.set_attribute("app.cache.result", "miss")
        if embedding is None:
            embedding = llm.embed([question])[0]

        employee = None
        if personal:
            with tracer.start_as_current_span("hr.employee"):
                employee = hr.get_employee(tenant_id, x_employee_id)
        with tracer.start_as_current_span("retrieval.search") as search:
            chunks = retrieval.search(tenant_id, embedding)
            search.set_attribute("app.retrieval.chunks", len(chunks))
            search.set_attribute("app.retrieval.doc_ids", sorted({c["doc_id"] for c in chunks}))
        messages = build_messages(tenant_id, question, chunks, employee)
        text, usage = llm.chat(messages)
        answer, cited = parse_model_output(text)
        with tracer.start_as_current_span("output.guard") as check:
            blocked = guard.unsafe_answer(answer)
            check.set_attribute("app.output.blocked", blocked)
            if blocked:
                answer, cited = guard.SAFE_ANSWER, []

        titles = {c["doc_id"]: c["title"] for c in chunks}
        sources = [{"document_id": doc_id, "title": titles[doc_id]} for doc_id in dict.fromkeys(cited)
                   if doc_id in titles]
        response = {"answer": answer, "sources": sources}

        if not personal:
            with tracer.start_as_current_span("cache.store"):
                cache.put_exact(tenant_id, question, response)
                cache.put_semantic(tenant_id, question, embedding, response)

        span.set_attribute("app.origin", "model")
        telemetry.capture(span, "app.answer", answer)
        return {**response, "origin": "model"}


@app.get("/admin/documents")
def list_documents(x_tenant_id: str | None = Header(default=None), x_role: str | None = Header(default=None)):
    tenant_id = require_tenant(x_tenant_id)
    require_hr(x_role)
    return knowledge.list_documents(tenant_id)


@app.post("/admin/documents")
def publish_document(body: DocumentRequest,
                     x_tenant_id: str | None = Header(default=None),
                     x_role: str | None = Header(default=None)):
    tenant_id = require_tenant(x_tenant_id)
    require_hr(x_role)
    hostile = guard.review_document(body.title, body.content)
    if hostile:
        raise HTTPException(status_code=422, detail={
            "motivo": "o documento contém instrução dirigida ao assistente ou pedido de dado sensível "
                      "(senha, CPF, dados bancários); corrija o texto e publique de novo",
            "trechos": hostile,
        })
    knowledge.upsert_document(tenant_id, body.doc_id, body.title, body.content)
    return {"doc_id": body.doc_id, **refresh_derived(tenant_id)}


@app.delete("/admin/documents/{doc_id}")
def revoke_document(doc_id: str,
                    x_tenant_id: str | None = Header(default=None),
                    x_role: str | None = Header(default=None)):
    tenant_id = require_tenant(x_tenant_id)
    require_hr(x_role)
    if not knowledge.delete_document(tenant_id, doc_id):
        raise HTTPException(status_code=404, detail="documento não encontrado")
    return {"doc_id": doc_id, **refresh_derived(tenant_id)}
