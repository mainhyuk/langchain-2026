# CONTEXT — 봇이 다루는 자료와 설계

## 1. 대상 문서 (자료 목록) ✏️

| 파일 | 출처 (어디서 받나) | 형식 | 분량 | 왜 넣었나 |
|---|---|---|---|---|
| ✏️ | ✏️ | PDF / MD / TXT / CSV | ✏️ 쪽 · 행 | ✏️ |

> 자료 원본(`my_data/`)과 인덱스(`index_my/`)는 GitHub 에 올리지 않는다. 위 출처에서 받아 `my_data/` 에 넣고 `python build_my_index.py` 를 실행한다.

## 2. 분할 (build_my_index.py)

| 형식 | Document 단위 | metadata |
|---|---|---|
| PDF | 쪽마다 1개 | `source`, `page` |
| MD | `#` · `##` · `###` 제목마다 1개 | `source`, `title`(제목) |
| TXT | 파일 1개 | `source`, `title`(파일 이름) |
| CSV | 행마다 1개 (`열이름: 값 / …`) | `source`, `row`, `title`(첫 열 값) |

- 그다음 `RecursiveCharacterTextSplitter(chunk_size=500, chunk_overlap=50)` 로 다시 나누고 `chunk_id` 를 붙인다.
- ✏️ 이렇게 정한 이유 / 바꿔 본 값과 결과

## 3. 메타데이터 → 📚 근거

`source` · `page` · `row` · `title` 을 이어 한 줄로 만든다. 예: `학칙.pdf p.12`, `faq.csv 3행 · 전시회는 언제 하나요?`

## 4. MCP 도구가 다루는 데이터

| 도구 | 읽는 · 쓰는 데이터 | 위험(승인 필요) |
|---|---|---|
| `now` | 컴퓨터 시계 (한국 시간) | × |
| `calculate` | 입력한 계산식 (숫자 · 사칙연산만, `eval` 안 씀) | × |
| `save_note` | `notes.json` 에 메모 추가 | ○ |
| `list_notes` | `notes.json` 읽기 | × |
| `delete_note` | `notes.json` 에서 메모 삭제 | ○ |

`notes.json` 은 실행 중에 생기는 파일이라 GitHub 에 올리지 않는다.
