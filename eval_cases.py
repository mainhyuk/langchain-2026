"""
eval_cases.py — 틀리기 쉬운 질문 10개를 봇에 물어 자동 채점하고, 설정끼리 비교한다 (실험용)

  python eval_cases.py                                  # 문맥 모드 chunks · sentences · hybrid 비교
  python eval_cases.py --modes sentences                # 한 가지만
  python eval_cases.py --gen gemma3:4b,llama3.2:3b      # 생성 모델 비교 (모델 비교표)

결과: experiments/eval_result.md (설정별 점수표 + 문항별 답) — 최종 보고서 «실험한 것» 에 쓴다.
채점은 원문에서 확인한 핵심 낱말이 답에 있는지 · 틀린 내용이 없는지로 한다 (사람이 한 번 더 본다).
"""
import argparse
import asyncio
import subprocess
import sys
import time
from datetime import datetime

import bot_config as C
from bot_graph import ask, build_graph, not_found, resume

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")

# (이름, 앞 질문(이어 묻기용, 없으면 None), 질문, 꼭 있어야 할 낱말(모두), 하나는 있어야 할 낱말, 있으면 안 되는 말, 원문 근거)
CASES = [
    ("리 신 실명", None, "리 신이 눈이 먼 이유가 뭐야?",
     [], ["시력", "눈이 먼", "용의", "화염", "불"], [],
     "리 신의 필사적인 공격 … 그의 시력은 다시 돌아오지 않았다"),
    ("야스오 형", None, "야스오 형 이름 뭐야?",
     ["요네"], [], [],
     "야스오의 이부형제인 요네는 …"),
    ("이어 묻기: 형의 최후", "야스오 형 이름 뭐야?", "그럼 그 형은 어떻게 됐어?",
     [], ["쓰러", "죽"], ["녹서스군에 의해", "녹서스군에게", "녹서스 군에 의해"],
     "번쩍이는 한 번의 섬광에 야스오는 형을 쓰러뜨렸다"),
    ("요네의 최후 (주어 뒤집힘 주의)", None, "요네는 어떻게 됐어?",
     ["야스오"], ["쓰러", "죽"], ["요네가 야스오를 쓰러", "요네는 야스오를 쓰러", "녹서스군에 의해"],
     "야스오가 바람의 검술을 사용해 요네를 쓰러뜨렸다"),
    ("야스오가 쫓긴 이유", None, "야스오는 왜 쫓기게 됐어?",
     [], ["수마", "원로", "살인"], [],
     "수마 원로는 죽었고, 야스오는 직무 유기뿐만 아니라 살인의 혐의까지 받고 있었다"),
    ("징크스와 바이", None, "징크스가 도발한 집행자는 누구야?",
     ["바이"], [], [],
     "범죄와의 전쟁에 새롭게 참전한 집행자, 바이를 향한 도발의 메시지"),
    ("가렌의 여동생", None, "가렌의 여동생은 누구야?",
     ["럭스"], [], [],
     "가렌과 그의 여동생 럭스는 … 크라운가드 가문에서 태어났다"),
    ("다리우스의 동생", None, "다리우스 동생 이름이 뭐야?",
     ["드레이븐"], [], [],
     "다리우스는 동생 드레이븐과 함께 … 고아로 자랐다"),
    ("아리의 어린 시절", None, "아리는 어릴 때 누구랑 지냈어?",
     [], ["얼음여우", "여우"], [],
     "숀산 북쪽에서 얼음여우 무리와 뛰어다니는 것"),
    ("자료에 없는 것", None, "리 신이 제일 좋아하는 음식은 뭐야?",
     [], [], [],
     "(자료에 없음 → '찾지 못했습니다' 가 정답)"),
]


def judge(case, answer: str) -> tuple[bool, str]:
    name, _, _, need_all, need_any, must_not, _ = case
    if name == "자료에 없는 것":
        return (True, "") if not_found(answer) else (False, "지어냄")
    if not_found(answer):
        return False, "못 찾았다고 함"
    miss = [w for w in need_all if w not in answer]
    if miss:
        return False, f"빠짐: {', '.join(miss)}"
    if need_any and not any(w in answer for w in need_any):
        return False, f"빠짐: {' / '.join(need_any)} 중 하나"
    bad = [w for w in must_not if w in answer]
    if bad:
        return False, f"틀린 내용: {', '.join(bad)}"
    return True, ""


def cell(s: str, n: int = 120) -> str:
    s = " ".join(str(s).split()).replace("|", "/")
    return s[:n] + ("…" if len(s) > n else "")


def gen_vram(model: str) -> str:
    """ollama ps 에서 그 모델이 차지한 메모리 · GPU 비율"""
    try:
        out = subprocess.run(["ollama", "ps"], capture_output=True, text=True, timeout=20, encoding="utf-8").stdout
    except Exception:  # noqa: BLE001
        return "?"
    for line in out.splitlines():
        if line.startswith(model):
            cols = line.split()
            return f"{cols[2]} {cols[3]} · {cols[4]} {cols[5]}" if len(cols) > 5 else line
    return "?"


def env_info() -> str:
    lines = []
    for cmd in (["nvidia-smi", "--query-gpu=name,memory.total", "--format=csv,noheader"], ["ollama", "ps"]):
        try:
            out = subprocess.run(cmd, capture_output=True, text=True, timeout=20, encoding="utf-8").stdout.strip()
            lines.append(f"$ {' '.join(cmd)}\n{out}")
        except Exception as e:  # noqa: BLE001
            lines.append(f"$ {' '.join(cmd)}\n(실행 못 함: {e})")
    return "\n\n".join(lines)


async def run_one(mode: str, gen_model: str) -> list[dict]:
    graph = await build_graph(use_mcp=False, context_mode=mode, gen_model=gen_model)
    rows = []
    for i, case in enumerate(CASES, 1):
        name, prev, q = case[0], case[1], case[2]
        thread = f"eval-{mode}-{gen_model}-{i}"
        if prev:
            await ask(graph, prev, thread)
        t0 = time.time()
        r = await ask(graph, q, thread)
        while r.pending:
            r = await resume(graph, thread, approved=False)
        sec = time.time() - t0
        answer = r.answer.split("\n\n📌")[0]
        ok, why = judge(case, answer)
        print(f"  [{'○' if ok else '×'}] {name}: {cell(answer, 80)}  ({sec:.1f}초)")
        rows.append({"name": name, "q": (f"{prev} → " if prev else "") + q, "answer": answer,
                     "ok": ok, "why": why, "sec": sec, "truth": case[6]})
    return rows


async def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--modes", default="chunks,sentences,hybrid")
    ap.add_argument("--gen", default=C.GEN_MODEL, help="생성 모델 (쉼표로 여러 개)")
    args = ap.parse_args()

    results, vram = {}, {}
    for gen_model in args.gen.split(","):
        for mode in args.modes.split(","):
            key = f"{mode} · {gen_model}"
            print(f"\n=== {key} ===")
            results[key] = await run_one(mode.strip(), gen_model.strip())
            vram[key] = gen_vram(gen_model.strip())

    out = [f"# 평가 결과 — {datetime.now():%Y-%m-%d %H:%M}", "",
           f"임베딩 {C.EMBED_MODEL} · TOP_K {C.TOP_K} · SENT_TOP {C.SENT_TOP} · SENT_WINDOW {C.SENT_WINDOW} · "
           f"CHUNK_SIZE {C.CHUNK_SIZE}", "", "## 점수 (자동 채점 — 문항별 답을 사람이 한 번 더 본다)", "",
           "| 설정 (문맥 모드 · 생성 모델) | 맞음 | 평균 답 시간 | 생성 모델 메모리 (ollama ps) |", "|---|---|---|---|"]
    for key, rows in results.items():
        n_ok = sum(r["ok"] for r in rows)
        out.append(f"| {key} | {n_ok}/{len(rows)} | {sum(r['sec'] for r in rows) / len(rows):.1f}초 | {vram.get(key, '?')} |")
    out += ["", "## 문항별", ""]
    keys = list(results)
    out.append("| 문항 | 원문 근거 | " + " | ".join(keys) + " |")
    out.append("|---|---|" + "---|" * len(keys))
    for i, case in enumerate(CASES):
        cells = []
        for k in keys:
            r = results[k][i]
            mark = "○" if r["ok"] else f"× ({r['why']})"
            cells.append(f"{mark} {cell(r['answer'])}")
        out.append(f"| {case[0]}: {cell(results[keys[0]][i]['q'], 60)} | {cell(case[6], 60)} | " + " | ".join(cells) + " |")
    out += ["", "## 실행 환경", "", "```", env_info(), "```", ""]

    (C.HERE / "experiments").mkdir(exist_ok=True)
    path = C.HERE / "experiments" / "eval_result.md"
    path.write_text("\n".join(out), encoding="utf-8")
    print(f"\n✅ {path.relative_to(C.HERE)} 에 저장했습니다.")
    for key, rows in results.items():
        print(f"   {key}: {sum(r['ok'] for r in rows)}/{len(rows)}")


if __name__ == "__main__":
    asyncio.run(main())
