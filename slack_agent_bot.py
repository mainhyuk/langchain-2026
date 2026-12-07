"""
slack_agent_bot.py — 슬랙 @봇 멘션 → bot_graph → 같은 스레드에 답 + 📚 근거
(스토리 전체처럼 긴 답은 여러 메시지로 나눠 같은 스레드에 보낸다)

  python slack_agent_bot.py            # MCP 도구 포함 (기본)
  python slack_agent_bot.py --no-mcp   # RAG 만

.env 에 SLACK_BOT_TOKEN(xoxb-…) · SLACK_APP_TOKEN(xapp-…) 이 있어야 합니다 (Socket Mode).
- 같은 스레드 = 같은 기억 (thread_id = 슬랙 스레드 ts) → "그럼 …" 이어 묻기
- 위험 도구는 ⏸ 승인 요청 → 요청한 사람이 같은 스레드에서 '@봇 승인' / '@봇 거부'
- '@봇 검색 질문' → 답 없이 검색된 근거만
봇을 껐다 켜면 기억과 승인 대기가 모두 사라집니다 (MemorySaver = 메모리 안).
"""
import argparse
import asyncio
import os
import re
import sys

from slack_bolt.adapter.socket_mode.async_handler import AsyncSocketModeHandler
from slack_bolt.async_app import AsyncApp

import bot_config  # noqa: F401  (.env 읽기)
from bot_graph import ask, build_graph, log_to_file, pending_of, resume

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")

MENTION = re.compile(r"<@[A-Z0-9]+>")
LIMIT = 3500   # 슬랙 메시지 하나에 넣을 최대 글자 수 (스토리 전체는 여러 개로 나눠 보낸다)


def pieces(text: str) -> list[str]:
    units = []                                         # 문단 단위로, 너무 긴 문단은 LIMIT 로 자른다
    for para in text.split("\n\n"):
        units += [para[i:i + LIMIT] for i in range(0, len(para), LIMIT)] or [""]
    out, cur = [], ""
    for u in units:
        if cur and len(cur) + 2 + len(u) > LIMIT:
            out.append(cur)
            cur = u
        else:
            cur = f"{cur}\n\n{u}" if cur else u
    if cur.strip():
        out.append(cur)
    return out or [text]


async def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--no-mcp", action="store_true")
    args = ap.parse_args()

    bot_token, app_token = os.getenv("SLACK_BOT_TOKEN"), os.getenv("SLACK_APP_TOKEN")
    if not bot_token or not app_token:
        sys.exit("❌ .env 에 SLACK_BOT_TOKEN · SLACK_APP_TOKEN 을 넣으세요.")

    log_to_file("slack")                # 화면 출력을 logs/slack.log 에도 남긴다
    graph = await build_graph(use_mcp=not args.no_mcp)
    print(f"문맥 모드: {graph.mode} · MCP 도구: {graph.tool_names or '(꺼짐 --no-mcp)'}")
    app = AsyncApp(token=bot_token)
    requester: dict[str, str] = {}     # 스레드 → 승인 요청을 만든 사람
    lock = asyncio.Lock()              # 작은 PC 에서 모델 동시 호출을 막는다

    @app.event("app_mention")
    async def on_mention(event, say):
        text = MENTION.sub("", event.get("text", "")).strip()
        thread_ts = event.get("thread_ts") or event["ts"]
        user = event.get("user", "")
        print(f"\n📩 [{thread_ts}] {user}: {text}")

        async with lock:
            pend = await pending_of(graph, thread_ts)
            if pend:
                if text in ("승인", "거부"):
                    if user != requester.get(thread_ts):
                        await say(text="승인 · 거부는 요청한 사람만 할 수 있어요.", thread_ts=thread_ts)
                        return
                    r = await resume(graph, thread_ts, approved=(text == "승인"))
                else:
                    await say(text="⏸ 이 스레드에 승인 대기 중인 도구가 있어요. 먼저 `@봇 승인` 또는 `@봇 거부` 해 주세요.",
                              thread_ts=thread_ts)
                    return
            elif not text:
                await say(text="무엇이든 물어보세요! (`@봇 도움말`)", thread_ts=thread_ts)
                return
            else:
                try:
                    r = await ask(graph, text, thread_ts)
                except Exception as e:  # noqa: BLE001
                    print("❌", repr(e))
                    await say(text=f"⚠️ 처리 중 오류가 났어요: {e}", thread_ts=thread_ts)
                    return
            if r.pending:
                requester[thread_ts] = user
        print("🤖 " + r.text().replace("\n", "\n   "))
        parts = pieces(r.text())
        for i, part in enumerate(parts, 1):
            head = f"({i}/{len(parts)})\n" if len(parts) > 1 else ""
            await say(text=head + part, thread_ts=thread_ts)

    @app.event("message")
    async def ignore_messages():   # 멘션이 아닌 일반 메시지는 무시 (경고 로그 방지)
        pass

    print("⚡ 슬랙 봇 실행 중 — 채널에서 @봇 으로 불러 보세요. (Ctrl+C 종료)")
    await AsyncSocketModeHandler(app, app_token).start_async()


if __name__ == "__main__":
    asyncio.run(main())
