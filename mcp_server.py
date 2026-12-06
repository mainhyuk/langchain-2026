"""
mcp_server.py — ✏️ 내 MCP 도구 서버 (stdio)

bot_graph.py 가 이 파일을 하위 프로세스로 실행해 도구를 불러옵니다. 직접 실행할 필요는 없습니다.
도구를 더하려면 @mcp.tool() 함수를 하나 추가하고, bot_graph.py 의
  ① ROUTES["도구"] 설명  ② TOOL_SYSTEM  ③ DANGEROUS(쓰기 · 삭제 도구라면)
세 곳을 맞춥니다.

혼자 확인: python mcp_server.py --test
"""
import ast
import json
import operator
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

from mcp.server.fastmcp import FastMCP

NOTES = Path(__file__).resolve().parent / "notes.json"
KST = timezone(timedelta(hours=9))

mcp = FastMCP("my_tools", log_level="WARNING")   # 터미널에 요청 로그가 쏟아지지 않게


# ── 1. 현재 날짜 · 시간 ──────────────────────
@mcp.tool()
def now() -> str:
    """지금 날짜, 요일, 시각(한국 시간)을 알려 준다. '오늘 며칠이야', '지금 몇 시야' 같은 질문에 쓴다."""
    t = datetime.now(KST)
    days = "월화수목금토일"
    return t.strftime(f"%Y년 %m월 %d일 ({days[t.weekday()]}) %H시 %M분")


# ── 2. 계산기 ─────────────────────────────────
_OPS = {
    ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul,
    ast.Div: operator.truediv, ast.FloorDiv: operator.floordiv, ast.Mod: operator.mod,
    ast.Pow: operator.pow, ast.USub: operator.neg, ast.UAdd: operator.pos,
}


def _eval(node):
    if isinstance(node, ast.Constant) and isinstance(node.value, (int, float)):
        return node.value
    if isinstance(node, ast.BinOp) and type(node.op) in _OPS:
        return _OPS[type(node.op)](_eval(node.left), _eval(node.right))
    if isinstance(node, ast.UnaryOp) and type(node.op) in _OPS:
        return _OPS[type(node.op)](_eval(node.operand))
    raise ValueError("숫자와 + - * / // % ** 괄호만 쓸 수 있습니다")


@mcp.tool()
def calculate(expression: str) -> str:
    """사칙연산 계산기. expression 에 '20000*2+5000' 처럼 숫자와 + - * / ( ) 만 넣는다."""
    try:
        expr = expression.replace("×", "*").replace("÷", "/").replace(",", "")
        result = _eval(ast.parse(expr, mode="eval").body)
        if isinstance(result, float) and result.is_integer():
            result = int(result)
        return f"{expression} = {result}"
    except Exception as e:  # noqa: BLE001
        return f"계산할 수 없습니다: {e}"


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
    if "--test" in sys.argv:
        print("now        →", now())
        print("calculate  →", calculate("20000*2+5000"))
        print("list_notes →", list_notes())
    else:
        mcp.run(transport="stdio")
