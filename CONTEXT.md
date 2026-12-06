# CONTEXT — 봇이 다루는 자료와 설계

## 1. 대상 문서 (자료 목록)

| 파일 | 출처 (어디서 받나) | 형식 | 분량 | 왜 넣었나 |
|---|---|---|---|---|
| ✏️ | [League of Legends Universe](https://universe.leagueoflegends.com/ko_KR/) 챔피언 페이지를 직접 크롤링 | ✏️ | 챔피언 ✏️명 · ✏️자 | 챔피언 스토리를 묻고 · 요약하고 · 전체를 보는 봇의 지식 |

> 자료 원본(`my_data/`)과 인덱스(`index_my/`)는 GitHub 에 올리지 않는다. 위 출처에서 받아 `my_data/` 에 넣고 `python build_my_index.py` 를 실행한다.

## 2. 분할 (build_my_index.py)

| 형식 | Document 단위 | 챔피언 이름 | metadata |
|---|---|---|---|
| CSV | 행마다 1개 | 이름 열 (`bot_config.NAME_KEYS`) | `source`, `champion`, `row`, `title`(칭호 열이 있으면) |
| JSON | 항목마다 1개 | 이름 키 (`NAME_KEYS`) | `source`, `champion`, `item`, `title` |
| TXT · PDF | 파일 1개 (PDF 는 쪽마다) | 파일 이름 (앞 번호 뺌) | `source`, `champion`, `page` |
| MD | `# 제목` 이 2개 이상이면 제목마다, 아니면 `##` 마다 | 제목 또는 파일 이름 | `source`, `champion`, `title` |

- 스토리 열은 글이 가장 긴 열로 자동으로 고르고, 칭호 · 지역처럼 짧은 열은 본문 앞에 `열: 값` 으로 붙인다.
- 그다음 `RecursiveCharacterTextSplitter(chunk_size=700, chunk_overlap=100)` 로 나누고 `chunk_id` 를 붙인다. 스토리는 문단이 길어 500 보다 크게 잡았다.
- 청크마다 앞에 `[챔피언 이름]` 을 붙인다 → 중간 문단 청크에도 누구 이야기인지 남아 검색이 덜 헷갈린다.
- 챔피언별 스토리 전체는 `index_my/stories.json` 에 따로 저장 → 요약(summarize)과 전체 보기(`get_full_story`)에 쓴다.
- ✏️ 바꿔 본 값과 결과 (예: chunk_size 500 ↔ 700, 챔피언 필터 있음 ↔ 없음)

## 3. 검색 · 메타데이터 → 📚 근거

- 질문에서 챔피언 이름을 찾으면(공백 무시: '리신' = '리 신') FAISS 검색에 `filter={"champion": 이름}` 을 걸어 그 챔피언 청크 안에서만 찾는다.
- 근거 줄: `source` · `champion` · `row`/`page` · `title` 을 이어 한 줄로. 예: `champions.csv · 리 신 12행 · 눈먼 수도승`

## 4. MCP 도구가 다루는 데이터

| 도구 | 읽는 · 쓰는 데이터 | 위험(승인 필요) |
|---|---|---|
| `get_full_story` | `index_my/stories.json` 읽기 (챔피언 스토리 전체) | × |
| `list_champions` | `index_my/stories.json` 읽기 (챔피언 이름) | × |
| `save_note` | `notes.json` 에 메모 추가 | ○ |
| `list_notes` | `notes.json` 읽기 | × |
| `delete_note` | `notes.json` 에서 메모 삭제 | ○ |

`notes.json` 은 실행 중에 생기는 파일이라 GitHub 에 올리지 않는다.
