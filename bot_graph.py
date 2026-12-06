"""
bot_graph.py — 봇의 두뇌 (LangGraph 분기 그래프 + RAG + MCP 도구 + 기억 + 승인)

  python bot_graph.py            # 터미널에서 대화 (제출 캡처 ②) — MCP 도구 포함
  python bot_graph.py --no-mcp   # RAG 만 먼저 확인할 때

터미널 명령: /new = 새 스레드(기억 초기화 확인용) · /quit = 종료
특수 질문 : "검색 질문" = 답 없이 검색된 근거만 보기 (검색 문제 · 생성 문제 구분용)

그래프:
  START → prepare(이어 묻기면 질문 다시 쓰기) → classify ─┬─ 주제   → retrieve → generate → END
                                                        ├─ 도구   → pick_tool ─┬─ (위험 도구) → approve ─(승인)→ run_tools → END
                                                        │                      └─ (안전 도구) → run_tools → END
                                                        ├─ 도움말 → help → END
                                                        └─ 일반   → general → END
"""
import argparse
import asyncio
import json
import sys
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Annotated, TypedDict

from langchain_core.messages import AIMessage, HumanMessage, SystemMessage
from langchain_ollama import ChatOllama
from langgraph.checkpoint.memory import MemorySaver
from langgraph.graph import END, START, StateGraph
from langgraph.graph.message import add_messages
from langgraph.types import Command, interrupt

import bot_config as C

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")

# ─────────────────────────────────────────────
# ✏️ MCP 도구를 더하면 아래 세 곳을 맞춘다 (① ROUTES["도구"] ② TOOL_SYSTEM ③ DANGEROUS)
# ─────────────────────────────────────────────
ROUTES = {
    # 분류 이름: (갈 노드, 분류기에게 주는 설명)
    "주제": ("retrieve", f"{C.TOPIC} 에 대한 질문"),
    "도구": ("pick_tool", "지금 날짜 · 시간 묻기, 숫자 계산, 메모 저장 · 메모 보기 · 메모 삭제 요청"),   # ①
    "도움말": ("help", "이 봇의 사용법이나 할 수 있는 일을 묻는 질문"),
    "일반": ("general", "인사, 잡담, 감사 인사처럼 자료나 도구가 필요 없는 말"),
}

TOOL_SYSTEM = """너는 도구를 골라 부르는 도우미다. 사용자 요청에 맞는 도구를 정확히 하나 골라 호출한다.
- now: 오늘 날짜 · 요일 · 지금 시각
- calculate: 계산식 (expression 에 숫자와 + - * / 만, 예: "20000*2+5000")
- save_note: 메모 저장 (text 에 저장할 내용만)
- list_notes: 저장된 메모 보기
- delete_note: 메모 삭제 (number 에 메모 번호)"""                                                # ②

DANGEROUS = {"save_note", "delete_note"}   # ③ 실행 전에 슬랙에서 '@봇 승인' 을 받아야 하는 도구

CLASSIFY_EXAMPLES = [
    *[(q, "주제") for q in C.TOPIC_EXAMPLES[:2]],
    ("오늘 며칠이야?", "도구"),
    ("15000 곱하기 3 계산해 줘", "도구"),
    ("내일 3시 회의라고 메모해 줘", "도구"),
    ("내 메모 보여 줘", "도구"),
    ("너 뭐 할 수 있어?", "도움말"),
    ("안녕!", "일반"),
    ("고마워", "일반"),
]


# ─────────────────────────────────────────────
# 상태
# ─────────────────────────────────────────────
class BotState(TypedDict, total=False):
    messages: Annotated[list, add_messages]   # 스레드별 대화 기억 (thread_id = 슬랙 스레드)
    question: str                             # 이번에 받은 원래 질문
    query: str                                # 이어 묻기를 풀어 쓴 질문 (검색 · 분류에 씀)
    route: str
    docs: list                                # [{"content":…, "metadata":…}]
    sources: list                             # 📚 근거 줄
    tool_calls: list
    answer: str


def _history(state: BotState, n: int = 6) -> str:
    msgs = state.get("messages", [])[:-1][-n:]   # 마지막(이번 질문)은 뺀다
    lines = []
    for m in msgs:
        who = "사용자" if isinstance(m, HumanMessage) else "봇"
        lines.append(f"{who}: {str(m.content)[:300]}")
    return "\n".join(lines)


def _source_line(meta: dict) -> str:
    s = meta.get("source", "?")
    if "page" in meta:
        s += f" p.{meta['page']}"
    if "row" in meta:
        s += f" {meta['row']}행"
    if meta.get("title") and meta.get("title") != Path(meta.get("source", "")).stem:
        s += f" · {meta['title']}"
    return s


# ─────────────────────────────────────────────
# 그래프 만들기
# ─────────────────────────────────────────────
async def build_graph(use_mcp: bool = True):
    gen = ChatOllama(model=C.GEN_MODEL, base_url=C.OLLAMA_URL, temperature=0)

    # ── 인덱스 ──
    from langchain_community.vectorstores import FAISS
    from langchain_ollama import OllamaEmbeddings

    idx = C.HERE / C.INDEX
    if not (idx / "index.faiss").exists():
        sys.exit(f"❌ {C.INDEX}/ 가 없습니다. 먼저 python build_my_index.py 를 실행하세요.")
    info = idx / "index_info.json"
    if info.exists():
        built_with = json.loads(info.read_text(encoding="utf-8")).get("embed_model")
        if built_with and built_with != C.EMBED_MODEL:
            print(f"⚠️ 인덱스는 {built_with} 로 만들었는데 지금 임베딩은 {C.EMBED_MODEL} 입니다 → 검색이 깨집니다.")
    vs = FAISS.load_local(str(idx), OllamaEmbeddings(model=C.EMBED_MODEL, base_url=C.OLLAMA_URL),
                          allow_dangerous_deserialization=True)

    # ── MCP 도구 ──
    tools = []
    if use_mcp:
        from langchain_mcp_adapters.client import MultiServerMCPClient

        client = MultiServerMCPClient({
            "my_tools": {
                "command": sys.executable,
                "args": [str(C.HERE / "mcp_server.py")],
                "transport": "stdio",
            }
        })
        tools = await client.get_tools()
    tool_by_name = {t.name: t for t in tools}
    picker = ChatOllama(model=C.TOOL_MODEL, base_url=C.OLLAMA_URL, temperature=0).bind_tools(tools) if tools else None

    # ── 노드 ──
    async def prepare(state: BotState):
        q = state["question"]
        hist = _history(state)
        query = q
        if hist:
            prompt = (
                "아래 [이전 대화] 다음에 [새 질문] 이 왔다.\n"
                "새 질문이 '그럼', '그거', '거기', '그건' 처럼 앞 대화를 가리키거나 생략된 말이 있으면, "
                "이전 대화를 참고해 혼자 읽어도 뜻이 통하는 질문 한 문장으로 다시 써라.\n"
                "이미 완전한 질문이거나 인사 · 잡담이면 그대로 쓴다. 다시 쓴 질문 한 문장만 출력한다.\n\n"
                f"[이전 대화]\n{hist}\n\n[새 질문]\n{q}"
            )
            out = (await gen.ainvoke(prompt)).content.strip().strip('"').splitlines()
            query = out[0].strip() if out and out[0].strip() else q
            if query != q:
                print(f"[rewrite] {q}  →  {query}")
        return {"query": query, "route": "", "docs": [], "sources": [], "tool_calls": [], "answer": ""}

    async def classify(state: BotState):
        cats = "\n".join(f"- {k}: {d}" for k, (_, d) in ROUTES.items())
        shots = "\n".join(f'"{q}" → {r}' for q, r in CLASSIFY_EXAMPLES)
        prompt = (f"사용자 메시지를 아래 분류 중 하나로 고른다. 분류 이름 한 단어만 출력한다.\n{cats}\n\n"
                  f"예시:\n{shots}\n\n메시지: \"{state['query']}\"\n분류:")
        out = (await gen.ainvoke(prompt)).content.strip()
        found = [(out.find(k), k) for k in ROUTES if k in out]
        route = min(found)[1] if found else "주제"
        print(f"[classify] {route}   (모델 출력: {out[:20]!r})")
        return {"route": route}

    async def retrieve(state: BotState):
        hits = await vs.asimilarity_search_with_score(state["query"], k=C.TOP_K)
        docs = [{"content": d.page_content, "metadata": d.metadata, "score": float(s)} for d, s in hits]
        print(f"[retrieve] {len(docs)}개: " + ", ".join(_source_line(d["metadata"]) for d in docs))
        return {"docs": docs}

    async def generate(state: BotState):
        ctx = "\n\n".join(f"[{i}] ({_source_line(d['metadata'])})\n{d['content']}"
                          for i, d in enumerate(state["docs"], 1))
        msgs = [SystemMessage(C.RAG_SYSTEM),
                HumanMessage(f"[자료]\n{ctx}\n\n[질문]\n{state['query']}")]
        answer = (await gen.ainvoke(msgs)).content.strip()
        sources = []
        if C.NOT_FOUND.rstrip(".") not in answer:
            for d in state["docs"]:
                line = _source_line(d["metadata"])
                if line not in sources:
                    sources.append(line)
        return {"answer": answer, "sources": sources, "messages": [AIMessage(answer)]}

    async def pick_tool(state: BotState):
        if not picker:
            ans = "MCP 도구가 꺼져 있습니다. (--no-mcp 없이 실행하세요)"
            return Command(goto=END, update={"answer": ans, "messages": [AIMessage(ans)]})
        msg = await picker.ainvoke([SystemMessage(TOOL_SYSTEM), HumanMessage(state["query"])])
        calls = [{"name": c["name"], "args": c["args"]} for c in (msg.tool_calls or [])
                 if c["name"] in tool_by_name]
        if not calls:
            print("[pick_tool] 도구를 고르지 못함 → general 로")
            return Command(goto="general")
        print(f"[pick_tool] {calls}")
        nxt = "approve" if any(c["name"] in DANGEROUS for c in calls) else "run_tools"
        return Command(goto=nxt, update={"tool_calls": calls})

    async def approve(state: BotState):
        decision = interrupt({"tool_calls": state["tool_calls"]})   # ⏸ 여기서 멈추고 승인/거부를 기다린다
        if str(decision).strip() in ("승인", "y", "yes", "true", "True"):
            print("[approve] 승인 → 실행")
            return Command(goto="run_tools")
        print("[approve] 거부 → 실행 안 함")
        ans = "❌ 거부되어 도구를 실행하지 않았습니다."
        return Command(goto=END, update={"answer": ans, "messages": [AIMessage(ans)]})

    async def run_tools(state: BotState):
        results = []
        for c in state["tool_calls"]:
            print(f"🔧 MCP 도구 호출: {c['name']}({c['args']})")
            try:
                r = await tool_by_name[c["name"]].ainvoke(c["args"])
                if isinstance(r, list):   # MCP content 블록 목록 → 글자만
                    r = "\n".join(b.get("text", str(b)) if isinstance(b, dict) else str(b) for b in r)
            except Exception as e:  # noqa: BLE001
                r = f"도구 오류: {e}"
            print(f"   ↳ {r}")
            results.append(str(r))
        ans = "\n".join(results)
        srcs = [f"🔧 MCP 도구 {c['name']}" for c in state["tool_calls"]]
        return {"answer": ans, "sources": srcs, "messages": [AIMessage(ans)]}

    async def help_node(state: BotState):
        ex = "\n".join(f"• {q}" for q in C.TOPIC_EXAMPLES)
        tl = ", ".join(tool_by_name) or "(MCP 꺼짐)"
        ans = (f"저는 {C.BOT_NAME} 입니다. {C.TOPIC} 을(를) 찾아 근거와 함께 답해요.\n"
               f"예시 질문:\n{ex}\n"
               f"도구: {tl} — 예: '오늘 며칠이야?', '20000*3 계산해 줘', '내일 회의 메모해 줘'\n"
               "같은 스레드에서 '그럼 …' 으로 이어 물을 수 있고, '검색 질문' 으로 근거만 볼 수 있어요.")
        return {"answer": ans, "messages": [AIMessage(ans)]}

    async def general(state: BotState):
        hist = _history(state)
        msgs = [SystemMessage(C.GENERAL_SYSTEM)]
        if hist:
            msgs.append(SystemMessage(f"이전 대화:\n{hist}"))
        msgs.append(HumanMessage(state["question"]))
        ans = (await gen.ainvoke(msgs)).content.strip()
        return {"answer": ans, "messages": [AIMessage(ans)]}

    # ── 연결 ──
    g = StateGraph(BotState)
    g.add_node("prepare", prepare)
    g.add_node("classify", classify)
    g.add_node("retrieve", retrieve)
    g.add_node("generate", generate)
    g.add_node("pick_tool", pick_tool, destinations=("approve", "run_tools", "general", END))
    g.add_node("approve", approve, destinations=("run_tools", END))
    g.add_node("run_tools", run_tools)
    g.add_node("help", help_node)
    g.add_node("general", general)

    g.add_edge(START, "prepare")
    g.add_edge("prepare", "classify")
    g.add_conditional_edges("classify", lambda s: ROUTES[s["route"]][0],
                            {node: node for node, _ in ROUTES.values()})
    g.add_edge("retrieve", "generate")
    for n in ("generate", "run_tools", "help", "general"):
        g.add_edge(n, END)

    graph = g.compile(checkpointer=MemorySaver())
    graph.vs = vs                      # '검색 질문' 용
    graph.tool_names = list(tool_by_name)
    return graph


# ─────────────────────────────────────────────
# 바깥(터미널 · 슬랙)에서 쓰는 함수
# ─────────────────────────────────────────────
@dataclass
class Reply:
    answer: str = ""
    sources: list = field(default_factory=list)
    route: str = ""
    path: list = field(default_factory=list)
    pending: list | None = None        # 승인 대기 중인 도구 호출

    def text(self) -> str:
        if self.pending:
            calls = "\n".join(f"• `{c['name']}({json.dumps(c['args'], ensure_ascii=False)})`" for c in self.pending)
            return f"⏸ 승인 요청 — 아래 도구를 실행할까요?\n{calls}\n같은 스레드에서 `@봇 승인` 또는 `@봇 거부` 라고 답해 주세요."
        out = self.answer
        if self.sources:
            out += "\n\n📚 근거\n" + "\n".join(f"• {s}" for s in self.sources)
        return out


def _cfg(thread_id: str) -> dict:
    return {"configurable": {"thread_id": thread_id}}


async def pending_of(graph, thread_id: str):
    st = await graph.aget_state(_cfg(thread_id))
    for t in st.tasks:
        for it in t.interrupts:
            return it.value["tool_calls"]
    return None


async def _run(graph, inp, thread_id: str) -> Reply:
    path = []
    async for upd in graph.astream(inp, _cfg(thread_id), stream_mode="updates"):
        path.extend(k for k in upd if k != "__interrupt__")
    st = (await graph.aget_state(_cfg(thread_id))).values
    pend = await pending_of(graph, thread_id)
    if pend:
        path.append("⏸")
    r = Reply(answer=st.get("answer", ""), sources=st.get("sources", []),
              route=st.get("route", ""), path=path, pending=pend)
    print("경로: " + " → ".join(path))
    return r


async def ask(graph, text: str, thread_id: str) -> Reply:
    text = text.strip()
    if text.startswith("검색 "):              # 근거만 보기
        q = text[3:].strip()
        hits = await graph.vs.asimilarity_search_with_score(q, k=C.TOP_K)
        lines = [f"*{i}. {_source_line(d.metadata)}* (거리 {s:.3f})\n> {d.page_content[:200].replace(chr(10), ' ')}"
                 for i, (d, s) in enumerate(hits, 1)]
        print("경로: 검색 전용")
        return Reply(answer=f"🔎 '{q}' 검색 결과 (답 생성 없음)\n" + "\n".join(lines), route="검색")
    return await _run(graph, {"messages": [HumanMessage(text)], "question": text}, thread_id)


async def resume(graph, thread_id: str, approved: bool) -> Reply:
    return await _run(graph, Command(resume="승인" if approved else "거부"), thread_id)


# ─────────────────────────────────────────────
# 터미널 실행
# ─────────────────────────────────────────────
async def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--no-mcp", action="store_true", help="RAG 만 확인 (MCP 도구 끔)")
    args = ap.parse_args()

    graph = await build_graph(use_mcp=not args.no_mcp)
    print(f"생성 {C.GEN_MODEL} · 임베딩 {C.EMBED_MODEL} · 도구 {C.TOOL_MODEL} · 인덱스 {C.INDEX}/")
    print(f"MCP 도구: {graph.tool_names or '(꺼짐 --no-mcp)'}   위험 도구(승인 필요): {sorted(DANGEROUS)}")
    print("질문을 입력하세요. /new = 새 스레드, /quit = 종료\n")

    thread = "terminal-" + uuid.uuid4().hex[:6]
    loop = asyncio.get_running_loop()
    while True:
        try:
            q = (await loop.run_in_executor(None, input, f"[{thread}] 🙋 ")).strip()
        except (EOFError, KeyboardInterrupt):
            break
        if not q:
            continue
        if q == "/quit":
            break
        if q == "/new":
            thread = "terminal-" + uuid.uuid4().hex[:6]
            print(f"— 새 스레드 {thread} (앞 대화 기억 없음) —\n")
            continue
        r = await ask(graph, q, thread)
        while r.pending:
            print("🤖 " + r.text())
            yn = (await loop.run_in_executor(None, input, "승인할까요? (y/n) ")).strip().lower()
            r = await resume(graph, thread, yn in ("y", "yes", "승인"))
        print("🤖 " + r.text() + "\n")


if __name__ == "__main__":
    asyncio.run(main())
