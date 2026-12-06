"""
bot_config.py — ✏️ 내 봇 설정 (내 자료에 맞게 고치는 곳은 여기 하나)

여기 값만 바꾸면 build_my_index.py · bot_graph.py · slack_agent_bot.py 가 모두 따라갑니다.
.env 에 같은 이름의 키(EMBED_MODEL, BOT_INDEX ...)를 적으면 .env 값이 우선합니다.
"""
import os
from pathlib import Path

from dotenv import load_dotenv

HERE = Path(__file__).resolve().parent
# slack_bot/.env 와 그 위 폴더(저장소 맨 위)의 .env 를 모두 읽는다
load_dotenv(HERE / ".env")
load_dotenv(HERE.parent / ".env")

# ─────────────────────────────────────────────
# ✏️ 1. 봇 주제 — 분류기 · 프롬프트 · 도움말에 쓰입니다
# ─────────────────────────────────────────────
BOT_NAME = "내 자료 봇"
TOPIC = "내가 넣은 자료(my_data/)의 내용"          # 예: "동양미래대 학사 규정", "우리 동아리 회칙과 FAQ"
TOPIC_EXAMPLES = [                                # 슬랙 도움말에 보여 줄 예시 질문 2~3개
    "자료에 나온 ○○ 규정을 알려 줘",
    "○○ 기한이 언제야?",
]

# ─────────────────────────────────────────────
# ✏️ 2. 자료 · 인덱스
# ─────────────────────────────────────────────
DATA_DIR = (os.getenv("BOT_DATA") or "my_data")      # RAG 에 넣을 파일(PDF · MD · TXT · CSV) 폴더
INDEX = (os.getenv("BOT_INDEX") or "index_my")       # build_my_index.py 가 만드는 인덱스 폴더
CHUNK_SIZE = 500                                  # 청크 최대 글자 수
CHUNK_OVERLAP = 50                                # 청크끼리 겹치는 글자 수
TOP_K = 4                                         # 질문마다 가져올 청크 수

# ─────────────────────────────────────────────
# ✏️ 3. 모델 (실습실 PC VRAM 8GB 기준: 약 3.3 + 0.6 + 2.0 GB)
# ─────────────────────────────────────────────
GEN_MODEL = (os.getenv("GEN_MODEL") or "gemma3:4b")                  # 답 생성 · 분류
EMBED_MODEL = (os.getenv("EMBED_MODEL") or "qwen3-embedding:0.6b")   # 임베딩 (인덱스 만들 때와 같아야 함)
TOOL_MODEL = (os.getenv("TOOL_MODEL") or "llama3.2:3b")              # MCP 도구 고르기
OLLAMA_URL = (os.getenv("OLLAMA_URL") or "http://localhost:11434")

# ─────────────────────────────────────────────
# ✏️ 4. 문구
# ─────────────────────────────────────────────
NOT_FOUND = "자료에서 찾지 못했습니다."

RAG_SYSTEM = f"""너는 '{BOT_NAME}' 이다. 아래 [자료] 에 있는 내용만으로 한국어로 답한다.
규칙:
- [자료] 에 답이 없으면 다른 말 없이 정확히 "{NOT_FOUND}" 라고만 답한다.
- [자료] 에 없는 내용을 지어내거나 덧붙이지 않는다.
- 3~5문장 이내로 짧게 답한다. 숫자 · 날짜 · 금액은 자료에 적힌 그대로 쓴다."""

GENERAL_SYSTEM = f"""너는 슬랙에서 일하는 '{BOT_NAME}' 이다. 인사나 잡담에는 한두 문장으로 짧고 친근하게 한국어로 답한다.
모르는 사실을 지어내지 않는다."""

# ─────────────────────────────────────────────
# ✏️ 5. 테스트표 질문 5개 — python make_test_table.py 가 봇에 물어 README 7번 표를 채운다
#    (지금 값은 견본 my_data_example 기준 → 내 자료에 맞게 바꾼다)
#    '이어 묻기' 는 바로 앞 질문과 같은 스레드에서 묻는다
# ─────────────────────────────────────────────
TEST_QUESTIONS = [
    ("표준", "회비는 얼마고 언제까지 내야 해?"),
    ("구어체 · 줄임말", "장비 몇일 빌릴수있음?"),
    ("이어 묻기", "그럼 늦게 반납하면?"),
    ("표준", "정기 모임은 언제 어디서 해?"),
    ("자료에 없는 것", "동아리 회장 전화번호 알려 줘"),
]
