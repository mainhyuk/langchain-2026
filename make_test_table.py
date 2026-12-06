"""
make_test_table.py — bot_config.TEST_QUESTIONS 5개를 봇에 물어 README 7번 테스트표를 채운다

  python make_test_table.py              # 질문 5개 실행 → README.md 7번 표를 새 결과로 바꾼다
  python make_test_table.py --no-readme  # 표만 화면에 출력

'맞나' 칸은 내 자료(원문)와 대조해서 직접 ○ / × 로 고친다.
(근거는 맞는데 답이 틀림 → 생성 문제 / 근거부터 엉뚱함 → 검색 문제)
"""
import argparse
import asyncio
import re
import sys

import bot_config as C
from bot_graph import ask, build_graph, resume

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")

HEADER = ("| # | 질문 종류 | 질문 | 봇의 답 (한 줄 요약) | 📚 근거 (봇이 보여 준 것) | 맞나 | 메모 |\n"
          "|---|---|---|---|---|---|---|")


def cell(s: str, n: int = 80) -> str:
    s = " ".join(str(s).split()).replace("|", "/")
    return s[:n] + ("…" if len(s) > n else "")


async def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--no-readme", action="store_true")
    args = ap.parse_args()

    graph = await build_graph(use_mcp=True)
    rows, prev = [], None
    for i, (kind, q) in enumerate(C.TEST_QUESTIONS, 1):
        thread = prev if ("이어" in kind and prev) else f"test-{i}"
        print(f"\n[{i}] ({kind}) 🙋 {q}")
        r = await ask(graph, q, thread)
        while r.pending:                      # 테스트 중에는 쓰기 도구를 실행하지 않는다
            r = await resume(graph, thread, approved=False)
        print("🤖 " + r.text())
        prev = thread

        if "없" in kind:
            ok = "○ (찾지 못했다고 함)" if C.NOT_FOUND.rstrip(".") in r.answer else "× (지어냄)"
        else:
            ok = "○ / ×"
        rows.append(f"| {i} | {kind} | {cell(q, 60)} | {cell(r.answer)} | "
                    f"{'<br>'.join(cell(s, 60) for s in r.sources) or '(없음)'} | {ok} | "
                    f"경로: {' → '.join(r.path) or r.route} |")

    table = HEADER + "\n" + "\n".join(rows)
    print("\n" + table)

    if not args.no_readme:
        readme = C.HERE / "README.md"
        text = readme.read_text(encoding="utf-8")
        pat = re.compile(r"^\| # \| 질문 종류 \|.*?(?=\n(?!\|)|\Z)", re.S | re.M)
        if pat.search(text):
            readme.write_text(pat.sub(lambda _: table, text, count=1), encoding="utf-8")
            print("\n✅ README.md 7번 테스트표를 바꿨습니다. '맞나' 칸을 원문과 대조해 고치세요.")
        else:
            print("\n⚠️ README.md 에서 테스트표를 찾지 못했습니다. 위 표를 직접 붙여 넣으세요.")


if __name__ == "__main__":
    asyncio.run(main())
