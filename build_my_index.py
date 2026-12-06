"""
build_my_index.py — 챔피언 스토리 폴더 → 청크 → 임베딩 → index_my/ (FAISS)

  python build_my_index.py                 # my_data/ 를 읽어 index_my/ 를 만든다
  python build_my_index.py --show          # 저장하지 않고 청크 · metadata 만 보여 준다 (제출 캡처 ①)
  python build_my_index.py 폴더 --out 이름  # 다른 폴더를 읽어 다른 이름으로 저장

지원 형식 (챔피언 이름을 찾는 방법):
  TXT · PDF   파일 하나 = 챔피언 하나 (파일 이름 = 챔피언 이름, 앞의 번호는 뺌. 예: 012_리 신.txt → 리 신)
  MD          '# 제목' 이 2개 이상이면 '# 제목' 마다 챔피언 하나, 아니면 파일 이름
  CSV · JSON  행(항목)마다 챔피언 하나. 이름 열은 bot_config.NAME_KEYS 에서 찾고, 가장 긴 글 열을 스토리로 쓴다
metadata 의 source · champion · page · row · title 이 슬랙 답의 «📚 근거» 가 됩니다.
인덱스와 함께 stories.json(챔피언별 스토리 전체)을 저장 → 요약 · 전체 보기(MCP 도구)에 쓴다.
"""
import argparse
import csv
import json
import re
import sys
from pathlib import Path

from langchain_core.documents import Document
from langchain_text_splitters import RecursiveCharacterTextSplitter

import bot_config as C

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")
csv.field_size_limit(10**8)


# ─────────────────────────────────────────────
# 챔피언 이름
# ─────────────────────────────────────────────
def norm(name: str) -> str:
    """비교용: 공백 · 기호를 빼고 소문자로. '리 신' == '리신' == 'Lee Sin'(→leesin)"""
    return re.sub(r"[\s\W_]+", "", str(name)).lower()


def find_in_text(text: str, names) -> str | None:
    """질문 안에 들어 있는 챔피언 이름 (가장 긴 것). '리신이 왜…' → '리 신'"""
    t = norm(text)
    hits = [n for n in names if len(norm(n)) >= 2 and norm(n) in t]
    return max(hits, key=lambda n: len(norm(n))) if hits else None


def lookup(name: str, names) -> str | None:
    """도구 인자로 온 이름 → 실제 챔피언 이름 (정확히 → 포함 → 비슷한 이름 순)"""
    import difflib

    table = {norm(n): n for n in names}
    q = norm(name)
    if q in table:
        return table[q]
    part = [n for k, n in table.items() if q and (q in k or k in q)]
    if part:
        return min(part, key=lambda n: abs(len(norm(n)) - len(q)))
    close = difflib.get_close_matches(q, list(table), n=1, cutoff=0.6)
    return table[close[0]] if close else None


def clean_stem(stem: str) -> str:
    return re.sub(r"^\d+[\s_\-.]*", "", stem).strip() or stem


def _key(keys, wanted) -> str | None:
    lookup = {norm(k): k for k in keys}
    for w in wanted:
        if norm(w) in lookup:
            return lookup[norm(w)]
    return None


def _as_text(v) -> str:
    if isinstance(v, list):
        return "\n\n".join(_as_text(x) for x in v)
    if isinstance(v, dict):
        return "\n".join(f"{k}: {_as_text(x)}" for k, x in v.items())
    return "" if v is None else str(v).strip()


def records_to_docs(records: list[dict], source: str, fallback_name: str, pos_key: str) -> list[Document]:
    """[{열: 값}] → 챔피언마다 Document. 이름 열 = NAME_KEYS, 스토리 열 = 가장 긴 글."""
    if not records:
        return []
    keys = list(dict.fromkeys(k for r in records for k in r))
    name_col = _key(keys, C.NAME_KEYS)
    lens = {k: sum(len(_as_text(r.get(k))) for r in records) for k in keys if k != name_col}
    text_col = max(lens, key=lens.get) if lens else None
    title_col = _key([k for k in keys if k not in (name_col, text_col)], ["제목", "부제", "칭호", "title", "subtitle"])
    docs = []
    for i, r in enumerate(records, 2 if pos_key == "row" else 0):
        story = _as_text(r.get(text_col)) if text_col else ""
        if not story:
            continue
        champ = _as_text(r.get(name_col)) if name_col else fallback_name
        meta = {"source": source, "champion": champ or fallback_name, pos_key: i}
        if title_col and _as_text(r.get(title_col)):
            meta["title"] = _as_text(r.get(title_col))[:60]
        # 칭호 · 지역처럼 짧은 열은 스토리 앞에 '열: 값' 으로 붙여 검색되게 한다
        extras = [f"{k}: {_as_text(r.get(k))}" for k in keys
                  if k not in (name_col, text_col) and 0 < len(_as_text(r.get(k))) <= 100]
        body = ("\n".join(extras) + "\n\n" + story) if extras else story
        docs.append(Document(page_content=body, metadata=meta))
    return docs


# ─────────────────────────────────────────────
# 형식별 로더
# ─────────────────────────────────────────────
def read_text(path: Path) -> str:
    for enc in ("utf-8-sig", "cp949", "euc-kr"):
        try:
            return path.read_text(encoding=enc)
        except UnicodeDecodeError:
            continue
    return path.read_text(encoding="utf-8", errors="ignore")


def load_pdf(path: Path) -> list[Document]:
    from pypdf import PdfReader

    champ = clean_stem(path.stem)
    docs = []
    for i, page in enumerate(PdfReader(str(path)).pages, 1):
        text = (page.extract_text() or "").strip()
        if text:
            docs.append(Document(page_content=text,
                                 metadata={"source": path.name, "champion": champ, "page": i}))
    return docs


def load_txt(path: Path) -> list[Document]:
    text = read_text(path).strip()
    champ = clean_stem(path.stem)
    return [Document(page_content=text, metadata={"source": path.name, "champion": champ})] if text else []


def load_md(path: Path) -> list[Document]:
    text = read_text(path)
    h1 = re.findall(r"(?m)^#\s+(.+)$", text)
    docs = []
    if len(h1) >= 2:                                   # 파일 하나에 챔피언 여러 명
        for part in re.split(r"(?m)^(?=#\s)", text):
            lines = part.strip().splitlines()
            if not lines or not lines[0].startswith("# ") or len(lines) < 2:
                continue
            champ = lines[0][2:].strip()
            body = "\n".join(lines[1:]).strip()
            if body:
                docs.append(Document(page_content=body, metadata={"source": path.name, "champion": champ}))
        return docs
    champ = clean_stem(path.stem)                      # 파일 하나 = 챔피언 하나, '##' 마다 나눔
    for part in re.split(r"(?m)^(?=#{1,3}\s)", text):
        lines = part.strip().splitlines()
        if not lines or (lines[0].startswith("#") and len(lines) == 1):
            continue
        meta = {"source": path.name, "champion": champ}
        if lines[0].startswith("#"):
            meta["title"] = lines[0].lstrip("#").strip()
        docs.append(Document(page_content=part.strip(), metadata=meta))
    return docs


def load_csv(path: Path) -> list[Document]:
    rows = [{(k or "").strip(): (v or "").strip() for k, v in r.items()}
            for r in csv.DictReader(read_text(path).splitlines(keepends=True))]
    return records_to_docs(rows, path.name, clean_stem(path.stem), "row")


def load_json(path: Path) -> list[Document]:
    data = json.loads(read_text(path))
    if isinstance(data, dict):
        lists = [v for v in data.values() if isinstance(v, list) and v and isinstance(v[0], dict)]
        if lists:                                      # {"champions": [ {...}, ... ]}
            data = lists[0]
        else:                                          # {"리 신": "스토리…"} 또는 {"리 신": {...}}
            data = [({"name": k, **v} if isinstance(v, dict) else {"name": k, "story": v}) for k, v in data.items()]
    if isinstance(data, list) and data and not isinstance(data[0], dict):
        data = [{"story": x} for x in data]
    return records_to_docs(data if isinstance(data, list) else [], path.name, clean_stem(path.stem), "item")


LOADERS = {".pdf": load_pdf, ".md": load_md, ".txt": load_txt, ".csv": load_csv, ".json": load_json}


def load_folder(folder: Path, quiet: bool = False) -> list[Document]:
    files = sorted(p for p in folder.rglob("*") if p.suffix.lower() in LOADERS)
    if not files:
        sys.exit(f"❌ {folder}/ 에 PDF · MD · TXT · CSV · JSON 파일이 없습니다.")
    docs = []
    many = len(files) > 15                      # 파일이 많으면 앞 3개 · 마지막 1개만 출력
    for i, f in enumerate(files):
        try:
            d = LOADERS[f.suffix.lower()](f)
        except Exception as e:  # noqa: BLE001
            print(f"① {f.name} → 읽기 실패 ({e}) — 건너뜀")
            continue
        if not quiet:
            if not many or i < 3 or i == len(files) - 1:
                print(f"① {f.name} → Document {len(d)}개")
            elif i == 3:
                print("   …")
        docs.extend(d)
    if many and not quiet:
        print(f"① 파일 {len(files)}개 → Document 합계 {len(docs)}개")
    return docs


def stories_of(docs: list[Document]) -> dict:
    """챔피언 → {"source": 파일, "text": 스토리 전체} (요약 · 전체 보기용)"""
    out: dict[str, dict] = {}
    for d in docs:
        champ = d.metadata["champion"]
        s = out.setdefault(champ, {"source": d.metadata["source"], "text": ""})
        s["text"] = (s["text"] + "\n\n" + d.page_content).strip()
    return out


def split(docs: list[Document]) -> list[Document]:
    splitter = RecursiveCharacterTextSplitter(
        chunk_size=C.CHUNK_SIZE, chunk_overlap=C.CHUNK_OVERLAP,
        separators=["\n\n", "\n", ". ", "다. ", " ", ""],
    )
    chunks = splitter.split_documents(docs)
    for i, c in enumerate(chunks):
        c.metadata["chunk_id"] = i
        # 청크마다 챔피언 이름을 앞에 붙여 '리 신 …' 질문이 그 챔피언 청크와 가깝게 한다
        c.page_content = f"[{c.metadata['champion']}] {c.page_content}"
    return chunks


def show(chunks: list[Document], n: int = 6) -> None:
    print("── ③ 청크 몇 개와 metadata (저장 안 함) ──")
    by_champ: dict[str, list[Document]] = {}
    for c in chunks:
        by_champ.setdefault(c.metadata["champion"], []).append(c)
    picked = [cs[0] for cs in list(by_champ.values())[:n]]   # 챔피언마다 첫 청크
    for c in picked:
        print(c.metadata)
        body = c.page_content.replace("\n", " / ")
        print(body[:150] + (" …" if len(body) > 150 else ""))
        print()


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("folder", nargs="?", default=C.DATA_DIR)
    ap.add_argument("--out", default=C.INDEX)
    ap.add_argument("--show", action="store_true", help="저장하지 않고 청크 · metadata 만 보기")
    args = ap.parse_args()

    folder = Path(args.folder)
    if not folder.is_absolute():
        folder = C.HERE / folder
    out = Path(args.out)
    if not out.is_absolute():
        out = C.HERE / out

    print(f"입력 : {folder.name} → 출력 : {out.name}/ (임베딩 {C.EMBED_MODEL})")
    docs = load_folder(folder)
    stories = stories_of(docs)
    names = list(stories)
    print(f"   챔피언 {len(names)}명: {', '.join(names[:12])}{' …' if len(names) > 12 else ''}")
    chunks = split(docs)
    lens = [len(c.page_content) for c in chunks]
    print(f"② 분할 → 청크 {len(chunks)}개 · 평균 {sum(lens) // max(len(lens), 1)}자 · 가장 긴 것 {max(lens, default=0)}자"
          f" · 챔피언당 평균 {len(chunks) / max(len(names), 1):.1f}개")
    print(f"   (CHUNK_SIZE={C.CHUNK_SIZE}, CHUNK_OVERLAP={C.CHUNK_OVERLAP})")

    if args.show:
        show(chunks)
        print("→ metadata 의 source · champion · row · title 이 슬랙 답의 «📚 근거» 가 됩니다. 괜찮으면 --show 없이 다시.")
        return

    from langchain_community.vectorstores import FAISS
    from langchain_ollama import OllamaEmbeddings

    print(f"③ 임베딩 중… ({len(chunks)}개, 처음엔 몇 분 걸릴 수 있습니다)")
    emb = OllamaEmbeddings(model=C.EMBED_MODEL, base_url=C.OLLAMA_URL)
    vs = FAISS.from_documents(chunks, emb)
    vs.save_local(str(out))
    (out / "stories.json").write_text(json.dumps(stories, ensure_ascii=False, indent=1), encoding="utf-8")
    (out / "index_info.json").write_text(json.dumps(
        {"embed_model": C.EMBED_MODEL, "chunks": len(chunks), "champions": len(names),
         "source_folder": folder.name}, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"✅ 저장 완료 → {out.name}/ (index.faiss · stories.json)  bot_config.INDEX = \"{out.name}\" 인지 확인")


if __name__ == "__main__":
    main()
