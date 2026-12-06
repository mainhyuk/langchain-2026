# ✏️ (봇 이름) — 내 자료로 답하는 슬랙 RAG 봇

> 최신인공지능(2026) 미니 프로젝트 · 슬랙 + RAG + MCP 도구

## 1. 목적

✏️ 누구의 어떤 불편을 해결하는가 (2~3문장)
예) ○○ 자료는 PDF 여러 개에 흩어져 있어 필요한 규정을 찾기 번거롭다. 이 봇은 슬랙에서 질문하면 자료를 검색해 근거(파일 · 쪽)와 함께 답한다.

## 2. 기능

슬랙 채널에서 `@봇` 으로 부르면 **같은 스레드**에 답하고, 답 아래에 **📚 근거**(파일 · 쪽/행 · 제목)를 붙인다.

| 이렇게 물으면 | 이렇게 온다 |
|---|---|
| ✏️ (내 자료 질문 예시 1) | 자료 기반 답 + 📚 근거 |
| ✏️ (내 자료 질문 예시 2) | 자료 기반 답 + 📚 근거 |
| 그럼 ○○는? (같은 스레드) | 앞 질문을 이어받아 답 (스레드별 기억) |
| 오늘 며칠이야? / 20000*3 계산해 줘 | MCP 도구(now · calculate) 결과 |
| 내일 3시 회의 메모해 줘 | ⏸ 승인 요청 → `@봇 승인` 이면 저장, `@봇 거부` 면 실행 안 함 |
| 안녕 / 고마워 | 검색 없이 짧게 답 (📚 근거 없음) |
| 검색 ○○ | 답 없이 검색된 청크만 (검색 문제 · 생성 문제 구분용) |
| 도움말 | 사용법 |

## 3. 사용 모델과 선택 근거

| 역할 | 모델 | 크기(대략) |
|---|---|---|
| 답 생성 · 질문 분류 · 이어 묻기 풀어 쓰기 | `gemma3:4b` | 3.3 GB |
| 임베딩 | `qwen3-embedding:0.6b` | 0.6 GB |
| MCP 도구 고르기 (tool calling) | `llama3.2:3b` | 2.0 GB |
| **합계** | | **약 5.9 GB < 8 GB** (실습실 PC) |

- gemma3:4b 는 도구 호출(tool calling)을 지원하지 않아서, 도구 고르기만 llama3.2:3b 에 맡겼다.
- ✏️ 4주차 비교표 근거 (한국어 답 품질 · 속도 등)
- 확인: 봇 실행 중 `ollama ps` ✏️ (실측 값)

## 4. 사용 스택

- **슬랙**: slack-bolt (Socket Mode, 비동기) — `app_mention` → `thread_ts` 로 같은 스레드에 답
- **RAG**: LangChain 로더(직접 작성) → `RecursiveCharacterTextSplitter` → `OllamaEmbeddings` → FAISS (`index_my/`)
- **MCP**: FastMCP stdio 서버(`mcp_server.py`) ↔ `langchain-mcp-adapters` 로 불러와 llama3.2:3b 에 `bind_tools`
- **LangGraph 그래프** (`bot_graph.py`) + `MemorySaver`(thread_id = 슬랙 스레드) + `interrupt`(승인)

```
START → prepare ─→ classify ─┬─ 주제   → retrieve → generate ──────────────→ END   (📚 근거)
        (이어 묻기면           ├─ 도구   → pick_tool ─┬─ 위험 도구 → approve ⏸ ─(승인)→ run_tools → END
         질문 풀어 쓰기)       │                      └─ 안전 도구 ─────────────→ run_tools → END
                              ├─ 도움말 → help → END
                              └─ 일반   → general → END                      (검색 안 함)
```

| 노드 | 하는 일 |
|---|---|
| prepare | 같은 스레드에 앞 대화가 있으면 "그럼 …" 을 혼자 읽히는 질문으로 다시 쓴다 (`[rewrite]` 로그) |
| classify | 주제 · 도구 · 도움말 · 일반 중 하나로 분류 (`[classify]` 로그) — 필요할 때만 검색 |
| retrieve / generate | 상위 4개 청크 검색 → 자료 안에서만 답, 없으면 "자료에서 찾지 못했습니다." |
| pick_tool | llama3.2:3b 가 MCP 도구와 인자를 고른다. 못 고르면 general 로 |
| approve | `DANGEROUS`(save_note · delete_note) 이면 `interrupt` 로 멈추고 승인을 기다린다 |
| run_tools | MCP 도구 실행 (`🔧 MCP 도구 호출:` 로그) |

**추가한 MCP 도구** (`mcp_server.py`): `now`(날짜 · 시간), `calculate`(계산), `save_note` · `list_notes` · `delete_note`(메모, notes.json)

## 5. 실행 방법

```powershell
# 1) 설치 — 가상환경 · 패키지 · Ollama 모델 3개 · .env · my_data/ 를 한 번에
powershell -ExecutionPolicy Bypass -File setup.ps1
venv\Scripts\Activate.ps1          # Git Bash: source venv/Scripts/activate

# 2) .env 에 SLACK_BOT_TOKEN(xoxb-…) · SLACK_APP_TOKEN(xapp-…) 을 채우고
#    RAG 자료는 아래 «자료 출처» 에서 받아 my_data/ 에 넣는다 (GitHub 에는 없음)

# 3) 실행
python build_my_index.py --show    # 청크 · metadata 확인 (저장 안 함)
python build_my_index.py           # my_data/ → index_my/
python bot_graph.py                # 터미널에서 먼저 확인 (--no-mcp 없이)
python slack_agent_bot.py          # 슬랙 봇 실행
```

<details><summary>setup.ps1 없이 직접 설치</summary>

```powershell
python -m venv venv
venv\Scripts\Activate.ps1
pip install -r requirements.txt
ollama pull gemma3:4b
ollama pull qwen3-embedding:0.6b
ollama pull llama3.2:3b            # MCP 도구를 고르는 모델 (필수)
copy .env.example .env
```
</details>

- 자료 없이 먼저 돌려 보기: `python build_my_index.py my_data_example` (견본 동아리 회칙 · FAQ)
- 슬랙 앱 설정: Socket Mode 켜기 · Event Subscriptions 에 `app_mention` · Bot Token Scopes 에 `app_mentions:read`, `chat:write` · 봇을 채널에 초대
- 임베딩 모델을 바꾸면 인덱스를 다시 만든다 (만들 때와 실행할 때 모델이 다르면 시작할 때 경고가 뜬다)
- 설정은 `bot_config.py` 한 곳 (주제 · 청크 크기 · TOP_K · 모델 · 프롬프트)

**자료 출처** ✏️

| 파일 | 어디서 받나 | 형식 | 분량 |
|---|---|---|---|
| ✏️ | ✏️ | PDF | ✏️ 쪽 |

## 6. 한계와 개선 방향

✏️ 실제로 돌려 보고 틀린 답을 1개 이상 적는다. (근거는 맞는데 답이 틀림 → **생성 문제** / 근거부터 엉뚱함 → **검색 문제**, `@봇 검색 질문` 으로 확인)

| 질문 | 봇의 답 | 실제(원문) | 원인 추정 |
|---|---|---|---|
| ✏️ | ✏️ | ✏️ | 검색 / 생성 |

알려진 한계
- 소형 모델(gemma3:4b)이라 실행마다 답이 조금씩 다르고, 근거 밖 내용을 덧붙이기도 한다.
- 분류를 LLM 한 번으로 하므로 가끔 잘못 분류한다 (예: 도구 질문이 주제로 감).
- 기억 · 승인 대기는 메모리(`MemorySaver`)에만 있어서 봇을 껐다 켜면 사라진다.
- 개선: ✏️

## 7. 테스트표

| # | 질문 종류 | 질문 | 봇의 답 (한 줄 요약) | 📚 근거 (봇이 보여 준 것) | 맞나 | 메모 |
|---|---|---|---|---|---|---|
| 1 | 표준 | ✏️ | | | ○ / × | |
| 2 | 구어체 · 줄임말 | ✏️ | | | | |
| 3 | 이어 묻기 («그럼 …») | ✏️ | | | | |
| 4 | 표준 | ✏️ | | | | |
| 5 | 자료에 없는 것 | ✏️ | | | «찾지 못했습니다» 라고 했나 | |

표는 `python make_test_table.py` 로 `bot_config.TEST_QUESTIONS` 5개를 실행해 채우고, «맞나» 는 원문과 대조해 고쳤다.

캡처: `captures/` — ① `--show` · ② 터미널 `bot_graph.py` · ③ 슬랙
