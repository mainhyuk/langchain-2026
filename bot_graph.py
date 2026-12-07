"""
bot_graph.py — 봇의 두뇌 (LangGraph 분기 그래프 + RAG + MCP 도구 + 기억 + 승인)

  python bot_graph.py            # 터미널에서 대화 (제출 캡처 ②) — MCP 도구 포함
  python bot_graph.py --no-mcp   # RAG 만 먼저 확인할 때

터미널 명령: /new = 새 스레드(기억 초기화 확인용) · /quit = 종료
특수 질문 : "검색 질문" = 답 없이 검색된 근거만 보기 (검색 문제 · 생성 문제 구분용)

그래프:
  START → prepare ──→ classify ─┬─ 주제   → retrieve(그 챔피언 청크만) → generate → END
   (이어 묻기 처리 ·             ├─ 요약   → summarize(스토리 전체 → 요약) → END
    챔피언 이름 찾기)            ├─ 도구   → pick_tool ─┬─ 위험 도구 → approve ⏸ ─(승인)→ run_tools → END
                                │                      └─ 안전 도구 ───────────────→ run_tools → END
                                ├─ 도움말 → help → END
                                └─ 일반   → general → END
"""
import argparse
import asyncio
import json
import re
import sys
import uuid
from dataclasses import dataclass, field
from typing import Annotated, TypedDict

from langchain_core.messages import AIMessage, HumanMessage, SystemMessage
from langchain_ollama import ChatOllama
from langgraph.checkpoint.memory import MemorySaver
from langgraph.graph import END, START, StateGraph
from langgraph.graph.message import add_messages
from langgraph.types import Command, interrupt

import bot_config as C
from build_my_index import find_in_text, norm, split_sentences

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")

# ─────────────────────────────────────────────
# ✏️ MCP 도구를 더하면 아래 세 곳을 맞춘다 (① ROUTES["도구"] ② TOOL_SYSTEM ③ DANGEROUS)
# ─────────────────────────────────────────────
ROUTES = {
    # 분류 이름: (갈 노드, 분류기에게 주는 설명)
    "주제": ("retrieve", "챔피언 스토리에 대한 구체적인 질문 (왜 · 누가 · 어디서 · 어떻게 · 무엇을)"),
    "요약": ("summarize", "어떤 챔피언의 스토리를 요약 · 줄거리로 짧게 알려 달라는 요청"),
    "도구": ("pick_tool", "챔피언 스토리 전체(원문 · 풀버전) 보기, 챔피언 목록 보기, 메모 저장 · 보기 · 삭제"),  # ①
    "도움말": ("help", "이 봇의 사용법이나 할 수 있는 일을 묻는 질문"),
    "일반": ("general", "인사, 잡담, 감사 인사처럼 자료나 도구가 필요 없는 말"),
}

TOOL_SYSTEM = """너는 도구를 골라 부르는 도우미다. 사용자 요청에 맞는 도구를 정확히 하나 골라 호출한다.
- get_full_story: 챔피언 스토리 전체 원문 (champion 에 챔피언 이름만, 예: "야스오")
- list_champions: 자료에 있는 챔피언 목록
- save_note: 메모 저장 (text 에 저장할 내용만)
- list_notes: 저장된 메모 보기
- delete_note: 메모 삭제 (number 에 메모 번호)"""                                                # ②

DANGEROUS = {"save_note", "delete_note"}   # ③ 실행 전에 슬랙에서 '@봇 승인' 을 받아야 하는 도구

# 작은 모델이 헷갈리기 쉬운 요청은 낱말로 먼저 나눈다 (챔피언 이름이 있을 때만)
FULL_WORDS = ["전체", "풀버전", "풀 버전", "풀로", "원문", "전문", "다 보여", "전부 보여", "통째로"]
SUMMARY_WORDS = ["요약", "줄거리", "간단히", "짧게", "한줄", "한 줄", "세줄", "세 줄"]
LIST_WORDS = ["챔피언 목록", "챔피언 리스트", "어떤 챔피언", "챔피언 뭐 있", "챔피언 몇 명"]
# 앞 대화를 가리키는 말 — 이게 있고 챔피언 이름이 없을 때만 질문을 다시 쓰고 앞 챔피언을 이어받는다
FOLLOW_WORDS = ["그럼", "그러면", "그거", "그건", "그게", "그걸", "걔", "얘", "그 사람", "그 형", "그 동생",
                "그녀", "그는", "그의", "그가", "거기", "그때", "그 뒤", "그 후", "그다음", "그 다음", "그래서", "또"]

CLASSIFY_EXAMPLES = [
    ("리 신이 눈이 먼 이유가 뭐야?", "주제"),
    ("야스오 형 이름이 뭐야?", "주제"),
    ("아리 스토리 요약해 줘", "요약"),
    ("징크스 줄거리 간단히", "요약"),
    ("야스오 스토리 전체 보여 줘", "도구"),
    ("어떤 챔피언 있어?", "도구"),
    ("다음에 볼 챔피언 메모해 줘: 케인", "도구"),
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
    query: str                                # 검색 · 분류에 쓰는 질문
    quotes: list                              # 📌 원문 (문장 집중 모드에서 질문과 가장 가까운 문장)
    champion: str                             # 이번 질문의 챔피언 ("" = 없음)
    last_champion: str                        # 이 스레드에서 마지막으로 나온 챔피언 ("그럼 걔는…" 용)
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
    src = meta.get("source", "?")
    s = src
    champ = meta.get("champion", "")
    if champ and norm(champ) not in norm(src):
        s += f" · {champ}"
    if "page" in meta:
        s += f" p.{meta['page']}"
    if "row" in meta:
        s += f" {meta['row']}행"
    if meta.get("title") and norm(meta["title"]) != norm(champ):
        s += f" · {meta['title']}"
    if meta.get("region"):
        s += f" ({meta['region']})"
    if meta.get("part"):
        s += f" · 조각 {meta['part']}"
    return s


def _doc_line(d: dict) -> str:
    """근거 한 줄 = 출처 + 그 조각의 첫 구절 (원문과 대조하기 쉽게)"""
    body = d["content"].split("] ", 1)[-1].replace("\n", " ").strip()
    return f"{_source_line(d['metadata'])} — “{body[:40]}…”"


def not_found(answer: str) -> bool:
    return any(h in answer for h in [C.NOT_FOUND.rstrip("."), *C.NOT_FOUND_HINTS])


def _has(text: str, words) -> bool:
    t = text.replace(" ", "")
    return any(w.replace(" ", "") in t for w in words)


def log_to_file(name: str = "bot") -> None:
    """화면에 찍히는 내용을 logs/<name>.log 에도 남긴다 (나중에 틀린 답의 원인을 찾을 때)"""
    from datetime import datetime

    (C.HERE / "logs").mkdir(exist_ok=True)
    f = open(C.HERE / "logs" / f"{name}.log", "a", encoding="utf-8")
    f.write(f"\n===== {datetime.now():%Y-%m-%d %H:%M:%S} =====\n")
    screen = sys.stdout

    class Tee:
        def write(self, s):
            screen.write(s)
            f.write(s)
            f.flush()
            return len(s)

        def flush(self):
            screen.flush()

        def __getattr__(self, k):
            return getattr(screen, k)

    sys.stdout = Tee()


def _qtext(q: str) -> str:
    """qwen3-embedding 은 질문 쪽에 지시문을 붙이면 검색이 조금 더 정확해진다"""
    if C.EMBED_MODEL.startswith("qwen3-embedding"):
        return f"Instruct: Given a question about a game character's story, retrieve passages that answer it\nQuery: {q}"
    return q


# ─────────────────────────────────────────────
# 그래프 만들기
# ─────────────────────────────────────────────
async def build_graph(use_mcp: bool = True, context_mode: str | None = None, gen_model: str | None = None):
    import numpy as np

    mode = context_mode or C.CONTEXT_MODE
    gen = ChatOllama(model=gen_model or C.GEN_MODEL, base_url=C.OLLAMA_URL, temperature=0, num_ctx=C.NUM_CTX)

    # ── 인덱스 · 스토리 ──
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
    emb = OllamaEmbeddings(model=C.EMBED_MODEL, base_url=C.OLLAMA_URL)
    vs = FAISS.load_local(str(idx), emb, allow_dangerous_deserialization=True)
    champ_chunks: dict[str, list] = {}                  # 챔피언 → 청크 목록 (근거 줄 만들 때)
    for d in vs.docstore._dict.values():
        champ_chunks.setdefault(d.metadata.get("champion", ""), []).append(d)
    sent_cache: dict[str, tuple] = {}                    # 챔피언 → (문장들, 문장 벡터)
    stories_path = idx / "stories.json"
    stories = json.loads(stories_path.read_text(encoding="utf-8")) if stories_path.exists() else {}
    names = list(stories)
    total = vs.index.ntotal

    # ── MCP 도구 ──
    tools = []
    if use_mcp:
        from langchain_mcp_adapters.client import MultiServerMCPClient

        client = MultiServerMCPClient({
            "lol_story_tools": {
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
        champ, how = find_in_text(q, names) or "", ""
        follow = bool(hist) and not champ and _has(q, FOLLOW_WORDS)
        if follow:
            # "그럼 그 형은?" — 질문을 모델로 다시 쓰면 뜻이 바뀌는 일이 있어(테스트표 3번) 다시 쓰지 않는다.
            # 앞 대화의 챔피언만 이어받아 그 스토리 안에서 찾고, 답을 만들 때 앞 대화를 함께 넘긴다
            prev = next((str(m.content) for m in reversed(state.get("messages", [])[:-1])
                         if isinstance(m, HumanMessage)), "")
            champ = find_in_text(prev, names) or state.get("last_champion", "")
            how = " (앞 대화에서 이어받음)"
            print(f"[follow] 앞 질문: {prev}")
        if champ:
            print(f"[champion] {champ}{how}")
        return {"query": query, "champion": champ, "last_champion": champ or state.get("last_champion", ""),
                "route": "", "docs": [], "quotes": [], "sources": [], "tool_calls": [], "answer": ""}

    async def classify(state: BotState):
        q, champ = state["query"], state.get("champion")
        route, how = None, "키워드"
        if champ and _has(q, FULL_WORDS):
            route = "도구"
        elif champ and _has(q, SUMMARY_WORDS):
            route = "요약"
        elif _has(q, LIST_WORDS):
            route = "도구"
        if not route:
            cats = "\n".join(f"- {k}: {d}" for k, (_, d) in ROUTES.items())
            shots = "\n".join(f'"{x}" → {r}' for x, r in CLASSIFY_EXAMPLES)
            prompt = (f"사용자 메시지를 아래 분류 중 하나로 고른다. 분류 이름 한 단어만 출력한다.\n{cats}\n\n"
                      f"예시:\n{shots}\n\n메시지: \"{q}\"\n분류:")
            out = (await gen.ainvoke(prompt)).content.strip()
            found = [(out.find(k), k) for k in ROUTES if k in out]
            route = min(found)[1] if found else "주제"
            how = f"모델 출력: {out[:20]!r}"
        print(f"[classify] {route}   ({how})")
        return {"route": route}

    async def focus(champ: str, query: str):
        """그 챔피언 스토리에서 질문과 가장 가까운 문장 SENT_TOP 개 + 앞뒤 SENT_WINDOW 문장 → 이어진 덩어리들"""
        if champ not in sent_cache:
            sents = split_sentences(stories[champ]["text"])
            vecs = np.array(await emb.aembed_documents(sents), dtype="float32")
            vecs /= np.linalg.norm(vecs, axis=1, keepdims=True) + 1e-9
            sent_cache[champ] = (sents, vecs)
        sents, vecs = sent_cache[champ]
        qv = np.array(await emb.aembed_query(_qtext(query)), dtype="float32")
        scores = vecs @ (qv / (np.linalg.norm(qv) + 1e-9))
        top = [int(i) for i in np.argsort(-scores)[:C.SENT_TOP]]
        keep = sorted({j for i in top for j in range(max(0, i - C.SENT_WINDOW), min(len(sents), i + C.SENT_WINDOW + 1))})
        groups, cur = [], []
        for j in keep:
            if cur and j != cur[-1] + 1:
                groups.append(cur)
                cur = []
            cur.append(j)
        if cur:
            groups.append(cur)
        quotes = [sents[i] for i in top]                 # 질문과 가까운 순서
        return sents, groups, quotes

    def chunk_meta(champ: str, sentence: str) -> dict:
        key = re.sub(r"\s+", "", sentence)[:20]
        for d in champ_chunks.get(champ, []):
            if key in re.sub(r"\s+", "", d.page_content):
                return dict(d.metadata)
        return {"source": stories[champ]["source"], "champion": champ}

    async def retrieve(state: BotState):
        champ = state.get("champion")
        if champ and champ in stories and mode == "sentences":   # 문장만 골라서
            sents, groups, quotes = await focus(champ, state["query"])
            docs = []
            for g in groups:
                text = " ".join(sents[i] for i in g)
                docs.append({"content": f"[{champ}] {text}", "metadata": chunk_meta(champ, sents[g[0]])})
            print(f"[retrieve] {champ} 스토리 {len(sents)}문장 중 {sum(len(g) for g in groups)}문장 "
                  f"({len(groups)}덩어리, {sum(len(d['content']) for d in docs):,}자)")
            return {"docs": docs, "quotes": quotes}
        kw = {"filter": {"champion": champ}, "fetch_k": total} if champ else {}
        hits = await vs.asimilarity_search_with_score(_qtext(state["query"]), k=C.TOP_K, **kw)
        docs = [{"content": d.page_content, "metadata": d.metadata, "score": float(s)} for d, s in hits]
        if champ:                                   # 한 챔피언의 조각이면 스토리 순서대로 놓아 읽기 쉽게
            docs.sort(key=lambda d: d["metadata"].get("chunk_id", 0))
        where = f"{champ} 청크 안에서" if champ else "전체에서"
        print(f"[retrieve] {where} {len(docs)}개: " + ", ".join(_source_line(d["metadata"]) for d in docs))
        quotes = []
        if champ and champ in stories and mode == "hybrid":   # 청크 전체 + 질문과 가장 가까운 문장을 따로 강조
            _, _, quotes = await focus(champ, state["query"])
            print(f"[focus] 핵심 문장 {len(quotes)}개: {quotes[0][:50] if quotes else ''} …")
        return {"docs": docs, "quotes": quotes}

    async def generate(state: BotState):
        ctx = "\n\n".join(f"({_source_line(d['metadata'])})\n{d['content']}" for d in state["docs"])
        q = state["question"]
        hist = _history(state, 4)
        prev = f"[이전 대화] (질문의 '그 형' · '걔' 같은 말이 누구인지는 여기서 찾는다)\n{hist}\n\n" if hist else ""
        # 질문을 자료 앞뒤에 두 번 둔다 → 긴 자료를 읽은 뒤에도 무엇을 묻는지 잊지 않게
        key = ""
        if mode == "hybrid" and state.get("quotes"):
            key = "[핵심 문장] (검색으로 고른 참고용 문장. 답은 아래 [자료] 전체에서 찾는다)\n" + \
                  "\n".join(f"- {x}" for x in state["quotes"]) + "\n\n"
        msgs = [SystemMessage(C.RAG_SYSTEM),
                HumanMessage(f"[질문]\n{q}\n\n{key}[자료]\n{ctx}\n\n{prev}[질문]\n{q}")]
        answer = (await gen.ainvoke(msgs)).content.strip()
        shown, sources = answer, []
        if not not_found(answer):
            if state.get("quotes"):
                shown += "\n\n📌 원문 (질문과 가장 가까운 문장)\n" + "\n".join(f"> {x}" for x in state["quotes"][:2])
            for d in state["docs"]:
                line = _doc_line(d)
                if line not in sources:
                    sources.append(line)
        return {"answer": shown, "sources": sources, "messages": [AIMessage(answer)]}

    async def summarize(state: BotState):
        champ = state.get("champion")
        if not champ or champ not in stories:
            ans = "어느 챔피언의 스토리를 요약할까요? 챔피언 이름을 넣어 다시 물어봐 주세요."
            return {"answer": ans, "messages": [AIMessage(ans)]}
        s = stories[champ]
        text = s["text"][:C.SUMMARY_MAX_CHARS]
        print(f"[summarize] {champ} 스토리 {len(s['text']):,}자 중 {len(text):,}자 사용")
        ans = (await gen.ainvoke([SystemMessage(C.SUMMARY_SYSTEM),
                                  HumanMessage(f"[스토리] ({champ})\n{text}")])).content.strip()
        cut = "" if len(text) == len(s["text"]) else f", 앞 {len(text):,}자"
        src = f"{s['source']} · {champ} 스토리 전체 ({len(s['text']):,}자{cut})"
        return {"answer": ans, "sources": [src], "messages": [AIMessage(ans)]}

    async def pick_tool(state: BotState):
        if not picker:
            ans = "MCP 도구가 꺼져 있습니다. (--no-mcp 없이 실행하세요)"
            return Command(goto=END, update={"answer": ans, "messages": [AIMessage(ans)]})
        champ, q = state.get("champion"), state["query"]
        if champ and _has(q, FULL_WORDS) and "get_full_story" in tool_by_name:
            calls = [{"name": "get_full_story", "args": {"champion": champ}}]
            print(f"[pick_tool] 키워드로 결정 → {calls}")
        else:
            msg = await picker.ainvoke([SystemMessage(TOOL_SYSTEM), HumanMessage(q)])
            calls = [{"name": c["name"], "args": c["args"]} for c in (msg.tool_calls or [])
                     if c["name"] in tool_by_name]
            if not calls:
                print("[pick_tool] 도구를 고르지 못함 → general 로")
                return Command(goto="general")
            print(f"[pick_tool] {C.TOOL_MODEL} 선택 → {calls}")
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
            r = str(r)
            print(f"   ↳ {r[:120]}{' …' if len(r) > 120 else ''}")
            results.append(r)
        ans = "\n\n".join(results)
        srcs = [f"🔧 MCP 도구 {c['name']}" for c in state["tool_calls"]]
        # 기억에는 앞부분만 남긴다 (스토리 전체를 넣으면 다음 질문의 문맥이 넘친다)
        return {"answer": ans, "sources": srcs, "messages": [AIMessage(ans[:300])]}

    async def help_node(state: BotState):
        ex = "\n".join(f"• {q}" for q in C.TOPIC_EXAMPLES)
        tl = ", ".join(tool_by_name) or "(MCP 꺼짐)"
        ans = (f"저는 {C.BOT_NAME} 입니다. 챔피언 {len(names)}명의 스토리를 찾아 근거와 함께 답해요.\n"
               f"• 궁금한 점 묻기 · '요약해 줘' · '전체 보여 줘' 세 가지로 쓸 수 있어요.\n{ex}\n"
               f"도구: {tl}\n"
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
    g.add_node("summarize", summarize)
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
    for n in ("generate", "summarize", "run_tools", "help", "general"):
        g.add_edge(n, END)

    graph = g.compile(checkpointer=MemorySaver())
    graph.vs = vs                      # '검색 질문' 용
    graph.mode = mode
    graph.gen_model = gen_model or C.GEN_MODEL
    graph.names = names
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
        champ = find_in_text(q, graph.names)
        kw = {"filter": {"champion": champ}, "fetch_k": graph.vs.index.ntotal} if champ else {}
        hits = await graph.vs.asimilarity_search_with_score(_qtext(q), k=C.TOP_K, **kw)
        lines = [f"*{i}. {_source_line(d.metadata)}* (거리 {s:.3f})\n> {d.page_content[:200].replace(chr(10), ' ')}"
                 for i, (d, s) in enumerate(hits, 1)]
        print("경로: 검색 전용" + (f" ({champ} 청크 안에서)" if champ else ""))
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

    log_to_file("terminal")
    graph = await build_graph(use_mcp=not args.no_mcp)
    print(f"문맥 모드 {graph.mode} · 생성 {C.GEN_MODEL} · 임베딩 {C.EMBED_MODEL} · 도구 {C.TOOL_MODEL} · 인덱스 {C.INDEX}/ (챔피언 {len(graph.names)}명)")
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
