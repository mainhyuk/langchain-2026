# CONTEXT — 봇이 다루는 자료와 설계

## 1. 대상 문서 (자료 목록)

| 파일 | 출처 (어디서 받나) | 형식 | 분량 | 왜 넣었나 |
|---|---|---|---|---|
| `lol_lore_all.json` | [League of Legends Universe](https://universe.leagueoflegends.com/ko_KR/) 챔피언 페이지를 직접 크롤링 | JSON 리스트 — 항목마다 `이름` · `타이틀` · `지역`(영문 주소) · `배경이야기` | 챔피언 174명 · 약 39.8만 자 (평균 2,287자, 최소 231자, 최대 6,709자) | 챔피언 스토리를 묻고 · 요약하고 · 전체를 보는 봇의 지식 |

> 자료 원본(`my_data/`)과 인덱스(`index_my/`)는 GitHub 에 올리지 않는다. 위 출처에서 받아 `my_data/` 에 넣고 `python build_my_index.py` 를 실행한다.

## 2. 분할 (build_my_index.py)

| 형식 | Document 단위 | 챔피언 이름 | metadata |
|---|---|---|---|
| CSV | 행마다 1개 | 이름 열 (`bot_config.NAME_KEYS`) | `source`, `champion`, `row`, `title`(칭호 열이 있으면) |
| JSON | 항목마다 1개 | 이름 키 (`NAME_KEYS`) | `source`, `champion`, `item`, `title` |
| TXT · PDF | 파일 1개 (PDF 는 쪽마다) | 파일 이름 (앞 번호 뺌) | `source`, `champion`, `page` |
| MD | `# 제목` 이 2개 이상이면 제목마다, 아니면 `##` 마다 | 제목 또는 파일 이름 | `source`, `champion`, `title` |

- 이 자료에서는 `이름` → `champion`, `배경이야기`(가장 긴 글) → 본문, `지역` → `region`(`bot_config.REGION_NAMES` 로 `ionia` → `아이오니아`). `타이틀` 은 174명 모두 이름과 같아서 쓰지 않는다.
- 지역 분포: 아이오니아 23 · 소속 없음 21 · 녹서스 17 · 데마시아 15 · 프렐요드 15 · 자운 14 · 슈리마 11 · 그림자 군도 10 · 공허 9 · 밴들 시티 · 이쉬탈 · 빌지워터 · 필트오버 각 8 · 타곤 산 7
- 그다음 `RecursiveCharacterTextSplitter(chunk_size=700, chunk_overlap=100)` 로 나누고 `chunk_id` 를 붙인다. 스토리는 문단이 길어 500 보다 크게 잡았다.
- 결과: 청크 718개 · 평균 605자 · 챔피언당 평균 4.1개. `part`(예: `2/4`)에 그 챔피언 스토리의 몇 번째 조각인지 적는다.
- 청크마다 앞에 `[챔피언 · 지역]` 을 붙인다 → 중간 문단 청크에도 누구 이야기인지 남아 검색이 덜 헷갈린다.
- 처음엔 `지역: …` 을 본문 맨 앞 줄에 넣었더니 첫 문단이 길 때 `지역: 소속 없음` 한 줄짜리 청크가 174개 생겨(청크 884개) 머리말로 옮겼다.
- 챔피언별 스토리 전체는 `index_my/stories.json` 에 따로 저장 → 요약(summarize)과 전체 보기(`get_full_story`)에 쓴다.
- ✏️ 바꿔 본 값과 결과 (예: chunk_size 500 ↔ 700, 챔피언 필터 있음 ↔ 없음)

## 3. 검색 · 메타데이터 → 📚 근거

- 질문에서 챔피언 이름을 찾으면(공백 무시: '리신' = '리 신') FAISS 검색에 `filter={"champion": 이름}` 을 걸어 그 챔피언 청크 안에서만 찾는다.
- 챔피언당 청크가 평균 4개라, 챔피언 필터를 걸면 TOP_K=5 로 그 챔피언 스토리 대부분이 근거로 들어간다.
- 근거 줄: `source` · `champion` · `(region)` · `조각 part` + 그 조각의 첫 구절. 예: `lol_lore_all.json · 리 신 (아이오니아) · 조각 1/4 — “아이오니아 인들이 숭상하는 …”`

## 4. MCP 도구가 다루는 데이터

| 도구 | 읽는 · 쓰는 데이터 | 위험(승인 필요) |
|---|---|---|
| `get_full_story` | `index_my/stories.json` 읽기 (챔피언 스토리 전체) | × |
| `list_champions` | `index_my/stories.json` 읽기 (챔피언 이름) | × |
| `save_note` | `notes.json` 에 메모 추가 | ○ |
| `list_notes` | `notes.json` 읽기 | × |
| `delete_note` | `notes.json` 에서 메모 삭제 | ○ |

`notes.json` 은 실행 중에 생기는 파일이라 GitHub 에 올리지 않는다.
