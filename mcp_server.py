"""
mcp_server.py — ✏️ 내 MCP 도구 서버 (stdio)

bot_graph.py 가 이 파일을 하위 프로세스로 실행해 도구를 불러옵니다. 직접 실행할 필요는 없습니다.
도구를 더하려면 @mcp.tool() 함수를 하나 추가하고, bot_graph.py 의
  ① ROUTES["도구"] 설명  ② TOOL_SYSTEM  ③ DANGEROUS(쓰기 · 삭제 도구라면)
세 곳을 맞춥니다.

혼자 확인: python mcp_server.py --test 리신
"""
import json
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

from mcp.server.fastmcp import FastMCP

import bot_config as C
from build_my_index import lookup

STORIES = C.HERE / C.INDEX / "stories.json"
NOTES = C.HERE / "notes.json"
KST = timezone(timedelta(hours=9))

mcp = FastMCP("lol_story_tools", log_level="WARNING")   # 터미널에 요청 로그가 쏟아지지 않게


def _stories() -> dict:
    if not STORIES.exists():
        return {}
    return json.loads(STORIES.read_text(encoding="utf-8"))


# ── 1. 챔피언 스토리 전체 (원문 그대로) ──────────
@mcp.tool()
def get_full_story(champion: str) -> str:
    """챔피언 스토리 전체(원문)를 그대로 보여 준다. '야스오 스토리 전체 보여 줘', '리 신 풀버전' 같은 요청에 쓴다.
    champion 에 챔피언 이름만 넣는다 (예: '야스오', '리 신')."""
    stories = _stories()
    if not stories:
        return "stories.json 이 없습니다. 먼저 python build_my_index.py 를 실행하세요."
    name = lookup(champion, stories)
    if not name:
        return f"'{champion}' 챔피언을 자료에서 찾지 못했습니다."
    s = stories[name]
    return f"📖 {name} 스토리 전체 ({len(s['text']):,}자)\n\n{s['text']}"


# ── 2. 챔피언 목록 ─────────────────────────────
@mcp.tool()
def list_champions() -> str:
    """자료에 있는 챔피언 이름 목록과 수를 보여 준다. '어떤 챔피언 있어?', '챔피언 목록' 같은 질문에 쓴다."""
    names = sorted(_stories())
    if not names:
        return "stories.json 이 없습니다. 먼저 python build_my_index.py 를 실행하세요."
    return f"챔피언 {len(names)}명: " + ", ".join(names)


# ── 3. 메모 (쓰기 도구 → DANGEROUS 에 넣어 승인을 받는다) ──
def _load() -> list:
    if NOTES.exists():
        try:
            return json.loads(NOTES.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            return []
    return []


def _save(notes: list) -> None:
    NOTES.write_text(json.dumps(notes, ensure_ascii=False, indent=2), encoding="utf-8")


@mcp.tool()
def save_note(text: str) -> str:
    """메모를 저장한다. '메모해 줘', '기억해 둬', '적어 둬' 같은 요청에 쓴다. text 에 저장할 내용을 넣는다."""
    notes = _load()
    notes.append({"text": text, "time": datetime.now(KST).strftime("%Y-%m-%d %H:%M")})
    _save(notes)
    return f"메모 #{len(notes)} 저장: {text}"


@mcp.tool()
def list_notes() -> str:
    """저장된 메모 목록을 보여 준다. '메모 보여 줘', '내 메모 뭐 있어' 같은 질문에 쓴다."""
    notes = _load()
    if not notes:
        return "저장된 메모가 없습니다."
    return "\n".join(f"#{i} [{n['time']}] {n['text']}" for i, n in enumerate(notes, 1))


@mcp.tool()
def delete_note(number: int) -> str:
    """번호로 메모 하나를 지운다. '1번 메모 지워 줘' 같은 요청에 쓴다. number 는 1부터 센다."""
    notes = _load()
    if not 1 <= number <= len(notes):
        return f"{number}번 메모가 없습니다. (메모 {len(notes)}개)"
    gone = notes.pop(number - 1)
    _save(notes)
    return f"메모 #{number} 삭제: {gone['text']}"


if __name__ == "__main__":
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    if "--test" in sys.argv:
        who = sys.argv[sys.argv.index("--test") + 1] if len(sys.argv) > sys.argv.index("--test") + 1 else "리 신"
        print("list_champions →", list_champions()[:200])
        print("get_full_story →", get_full_story(who)[:300])
        print("list_notes     →", list_notes())
    else:
        mcp.run(transport="stdio")
