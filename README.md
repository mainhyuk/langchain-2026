# 롤 유니버스 스토리 봇 — 챔피언 스토리를 묻고 답하는 슬랙 RAG 봇

> 최신인공지능(2026) 미니 프로젝트 · 슬랙 + RAG + MCP 도구

## 1. 목적

리그 오브 레전드 유니버스의 챔피언 스토리는 챔피언마다 길고, "리 신은 왜 눈이 멀었지?"처럼 한 가지만 궁금할 때도 긴 글을 처음부터 읽어야 한다. 이 봇은 슬랙에서 질문하면 크롤링해 둔 챔피언 스토리를 검색해 **근거와 함께 답하고**, 원하면 스토리를 **요약**하거나 **전체 원문**을 보여 준다.

## 2. 기능

슬랙 채널에서 `@봇` 으로 부르면 **같은 스레드**에 답하고, 답 아래에 **📚 근거**(파일 · 챔피언 · 행/쪽)를 붙인다.

| 이렇게 물으면 | 이렇게 온다 | 처리 |
|---|---|---|
| 리 신이 눈이 먼 이유가 뭐야? | 스토리에 나온 이유 + 📚 근거(조각 번호 · 첫 구절) | RAG (리 신 청크 안에서만 검색) |
| 야스오 형 이름 머임? → 그럼 그 형은 어떻게 됐어? | 앞 질문의 야스오를 이어받아 답 | 스레드별 기억 |
| 아리 스토리 요약해 줘 | 5~7문장 요약 + 📚 근거 | 스토리 전체 → gemma3 요약 |
| 야스오 스토리 전체 보여 줘 / 누누 풀버전 | 원문 전체 (길면 여러 메시지로 나눔) | MCP 도구 `get_full_story` |
| 어떤 챔피언 있어? | 챔피언 목록 | MCP 도구 `list_champions` |
| 다음에 볼 챔피언 메모해 줘: 케인 | ⏸ 승인 요청 → `@봇 승인` 이면 저장, `@봇 거부` 면 실행 안 함 | MCP 도구 `save_note` (위험 도구) |
| 안녕 / 고마워 | 검색 없이 짧게 답 (📚 근거 없음) | 일반 |
| 검색 리신 눈 | 답 없이 검색된 청크만 | 검색 문제 · 생성 문제 구분용 |

## 3. 사용 모델과 선택 근거

| 역할 | 모델 | 크기(대략) |
|---|---|---|
| 답 생성 · 질문 분류 · 이어 묻기 풀어 쓰기 · 요약 | `gemma3:4b` (문맥 8192) | 3.3 GB + 문맥 캐시 |
| 임베딩 | `qwen3-embedding:0.6b` | 0.6 GB |
| MCP 도구 고르기 (tool calling) | `llama3.2:3b` | 2.0 GB |
| **합계** | | **8 GB 이내** (실습실 PC) |

- gemma3:4b 는 도구 호출(tool calling)을 지원하지 않아서, 도구 고르기만 llama3.2:3b 에 맡겼다.
- 요약할 때 스토리 전체(최대 6,000자)를 한 번에 넣어야 해서 생성 모델 문맥을 8192 로 늘렸다 (`bot_config.NUM_CTX`).
- ✏️ 4주차 비교표 근거 (한국어 답 품질 · 속도 등)
- 확인: 봇 실행 중 `ollama ps` → ✏️ (실측 값)

## 4. 사용 스택

- **슬랙**: slack-bolt (Socket Mode, 비동기) — `app_mention` → `thread_ts` 로 같은 스레드에 답, 3,500자가 넘는 답은 나눠 보냄
- **RAG**: 직접 작성한 로더(CSV · JSON · TXT · MD · PDF, 챔피언 이름을 metadata 로) → `RecursiveCharacterTextSplitter` → `OllamaEmbeddings` → FAISS (`index_my/`) + 챔피언별 스토리 전체 `stories.json`
- **MCP**: FastMCP stdio 서버(`mcp_server.py`) ↔ `langchain-mcp-adapters` 로 불러와 llama3.2:3b 에 `bind_tools`
- **LangGraph 그래프** (`bot_graph.py`) + `MemorySaver`(thread_id = 슬랙 스레드) + `interrupt`(승인)

```
START → prepare ──→ classify ─┬─ 주제   → retrieve(그 챔피언 청크만) → generate → END   (📚 근거)
 (이어 묻기 풀어 쓰기 ·        ├─ 요약   → summarize(스토리 전체 → 요약) ─────────→ END
  챔피언 이름 찾기)            ├─ 도구   → pick_tool ─┬─ 위험 도구 → approve ⏸ ─(승인)→ run_tools → END
                              │                      └─ 안전 도구 ───────────────→ run_tools → END
                              ├─ 도움말 → help → END
                              └─ 일반   → general → END                              (검색 안 함)
```

| 노드 | 하는 일 |
|---|---|
| prepare | 같은 스레드에 앞 대화가 있으면 "그럼 …" 을 혼자 읽히는 질문으로 다시 쓰고(`[rewrite]`), 질문에서 챔피언 이름을 찾는다(`[champion]`). '리신' · '리 신' 처럼 띄어쓰기가 달라도, '누누' · '트페' 같은 줄임말(`ALIASES`)도 찾는다. '진' · '오른' 같은 두 글자 이름은 '진짜' · '오른쪽' 에 걸리지 않게 낱말 + 조사일 때만 인정. 끝내 이름이 없으면 그 스레드에서 마지막으로 나온 챔피언을 쓴다 |
| classify | 챔피언 이름 + '요약' · '전체' 같은 낱말이 있으면 바로 정하고, 아니면 gemma3 가 주제 · 요약 · 도구 · 도움말 · 일반 중 하나로 분류 (`[classify]`) |
| retrieve / generate | 그 챔피언의 청크 안에서만 상위 5개를 검색 → 자료 안에서만 답, 없으면 "자료에서 찾지 못했습니다." |
| summarize | `stories.json` 의 스토리 전체를 넣어 5~7문장으로 요약 |
| pick_tool | '전체' 요청이면 `get_full_story(챔피언)` 으로 바로, 아니면 llama3.2:3b 가 도구와 인자를 고른다 |
| approve | `DANGEROUS`(save_note · delete_note) 이면 `interrupt` 로 멈추고 승인을 기다린다 |
| run_tools | MCP 도구 실행 (`🔧 MCP 도구 호출:` 로그) |

**추가한 MCP 도구** (`mcp_server.py`)

| 도구 | 하는 일 | 승인 |
|---|---|---|
| `get_full_story(champion)` | 챔피언 스토리 전체 원문 (이름이 조금 달라도 가장 가까운 챔피언) | × |
| `list_champions()` | 자료에 있는 챔피언 목록 | × |
| `save_note(text)` · `list_notes()` · `delete_note(number)` | 메모 저장 · 보기 · 삭제 (`notes.json`) | 저장 · 삭제 ○ |

## 5. 실행 방법

```powershell
# 1) 설치 — 가상환경 · 패키지 · Ollama 모델 3개 · .env · my_data/ 를 한 번에
powershell -ExecutionPolicy Bypass -File setup.ps1
venv\Scripts\Activate.ps1          # Git Bash: source venv/Scripts/activate

# 2) .env 에 SLACK_BOT_TOKEN(xoxb-…) · SLACK_APP_TOKEN(xapp-…) 을 채우고
#    크롤링한 챔피언 스토리 파일을 my_data/ 에 넣는다 (GitHub 에는 없음 · 아래 «자료 출처»)

# 3) 실행
python build_my_index.py --show    # 청크 · metadata 확인 (저장 안 함)
python build_my_index.py           # my_data/ → index_my/ (+ stories.json)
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

- 슬랙 앱 설정: Socket Mode 켜기 · Event Subscriptions 에 `app_mention` · Bot Token Scopes 에 `app_mentions:read`, `chat:write` · 봇을 채널에 초대
- 자료 형식: 크롤링 파일 `lol_lore_all.json` 을 `my_data/` 에 그대로 넣으면 된다 (`이름` → 챔피언, `배경이야기` → 스토리, `지역` → 한국어 지역명). 다른 형식(CSV · TXT · MD · PDF)도 읽는다
- 임베딩 모델을 바꾸면 인덱스를 다시 만든다 (만들 때와 실행할 때 모델이 다르면 시작할 때 경고가 뜬다)
- 설정은 `bot_config.py` 한 곳 (청크 크기 · TOP_K · 모델 · 프롬프트 · 테스트 질문)

**자료 출처**

| 파일 | 어디서 받나 | 형식 | 분량 |
|---|---|---|---|
| `lol_lore_all.json` | [League of Legends Universe](https://universe.leagueoflegends.com/ko_KR/) 챔피언 페이지를 직접 크롤링 | JSON (`이름` · `타이틀` · `지역` · `배경이야기`) | 챔피언 174명 · 약 39.8만 자 (평균 2,287자 · 가장 긴 것 6,709자) → 청크 718개 |

## 6. 한계와 개선 방향

✏️ 실제로 돌려 보고 틀린 답을 1개 이상 적는다. (근거는 맞는데 답이 틀림 → **생성 문제** / 근거부터 엉뚱함 → **검색 문제**, `@봇 검색 질문` 으로 확인)

| 질문 | 봇의 답 | 실제(원문) | 원인 추정 |
|---|---|---|---|
| ✏️ | ✏️ | ✏️ | 검색 / 생성 |

알려진 한계
- 소형 모델(gemma3:4b)이라 실행마다 답이 조금씩 다르고, 스토리에 없는 설정을 덧붙이기도 한다.
- 질문에 챔피언 이름이 없거나 `ALIASES` 에 없는 별명('눈먼 스님')으로 부르면 챔피언을 못 찾아 전체에서 검색한다.
- 여러 챔피언이 얽힌 질문('야스오와 요네의 관계')은 한 챔피언 청크 안에서만 찾아 다른 쪽 이야기를 놓칠 수 있다.
- 요약은 스토리 앞 6,000자까지만 넣어서, 6,000자가 넘는 2명은 뒷부분이 빠진다.
- 일부 챔피언은 '배경이야기' 가 1인칭 단편 소설 형식이라, 사실을 묻는 질문에 답이 흐릿할 수 있다.
- 기억 · 승인 대기는 메모리(`MemorySaver`)에만 있어서 봇을 껐다 켜면 사라진다.
- 개선: ✏️

## 7. 테스트표

| # | 질문 종류 | 질문 | 봇의 답 (한 줄 요약) | 📚 근거 (봇이 보여 준 것) | 맞나 | 메모 |
|---|---|---|---|---|---|---|
| 1 | 표준 | 리 신이 눈이 먼 이유가 뭐야? | | | ○ / × | |
| 2 | 구어체 · 줄임말 | 야스오 형 이름 머임? | | | ○ / × | |
| 3 | 이어 묻기 | 그럼 그 형은 어떻게 됐어? | | | ○ / × | |
| 4 | 표준 | 아리 스토리 요약해 줘 | | | ○ / × | |
| 5 | 자료에 없는 것 | 리 신이 제일 좋아하는 음식은 뭐야? | | | «찾지 못했습니다» 라고 했나 | |

표는 `python make_test_table.py` 로 `bot_config.TEST_QUESTIONS` 5개를 실행해 채우고, «맞나» 는 원문과 대조해 고쳤다.

캡처: `captures/` — ① `--show` · ② 터미널 `bot_graph.py` · ③ 슬랙
