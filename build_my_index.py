"""
build_my_index.py — 내 자료 폴더 → 청크 → 임베딩 → index_my/ (FAISS)

  python build_my_index.py                 # my_data/ 를 읽어 index_my/ 를 만든다
  python build_my_index.py --show          # 저장하지 않고 청크 · metadata 만 보여 준다 (제출 캡처 ①)
  python build_my_index.py 폴더 --out 이름  # 다른 폴더를 읽어 다른 이름으로 저장

지원 형식: PDF(쪽마다 1개) · MD(## 제목마다 1개) · TXT(파일 1개) · CSV(행마다 1개)
metadata 의 source · page · row · title 이 슬랙 답의 «📚 근거» 가 됩니다.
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


def read_text(path: Path) -> str:
    for enc in ("utf-8-sig", "cp949", "euc-kr"):
        try:
            return path.read_text(encoding=enc)
        except UnicodeDecodeError:
            continue
    return path.read_text(encoding="utf-8", errors="ignore")


def load_pdf(path: Path) -> list[Document]:
    from pypdf import PdfReader

    docs = []
    for i, page in enumerate(PdfReader(str(path)).pages, 1):
        text = (page.extract_text() or "").strip()
        if text:
            docs.append(Document(page_content=text,
                                 metadata={"source": path.name, "page": i}))
    return docs


def load_md(path: Path) -> list[Document]:
    """# · ## · ### 제목을 기준으로 나눈다. 제목은 metadata title 과 본문 맨 앞에 둔다."""
    text = read_text(path)
    parts = re.split(r"(?m)^(?=#{1,3}\s)", text)
    docs = []
    for part in parts:
        part = part.strip()
        if not part:
            continue
        first = part.splitlines()[0]
        if first.startswith("#") and len(part.splitlines()) == 1:
            continue                              # 본문 없는 제목 줄만 있는 조각은 버린다
        title = first.lstrip("#").strip() if first.startswith("#") else path.stem
        docs.append(Document(page_content=part,
                             metadata={"source": path.name, "title": title}))
    return docs


def load_txt(path: Path) -> list[Document]:
    text = read_text(path).strip()
    return [Document(page_content=text, metadata={"source": path.name, "title": path.stem})] if text else []


def load_csv(path: Path) -> list[Document]:
    """한 행 = Document 1개. 첫 열 값을 title 로, '열이름: 값 / 열이름: 값' 으로 본문을 만든다."""
    rows = list(csv.DictReader(read_text(path).splitlines()))
    docs = []
    for i, row in enumerate(rows, 2):           # 1행은 머리글 → 데이터는 2행부터
        row = {k.strip(): (v or "").strip() for k, v in row.items() if k}
        if not any(row.values()):
            continue
        body = " / ".join(f"{k}: {v}" for k, v in row.items() if v)
        title = next(iter(row.values()), "")[:60]
        docs.append(Document(page_content=body,
                             metadata={"source": path.name, "row": i, "title": title}))
    return docs


LOADERS = {".pdf": load_pdf, ".md": load_md, ".txt": load_txt, ".csv": load_csv}


def load_folder(folder: Path) -> list[Document]:
    files = sorted(p for p in folder.rglob("*") if p.suffix.lower() in LOADERS)
    if not files:
        sys.exit(f"❌ {folder}/ 에 PDF · MD · TXT · CSV 파일이 없습니다.")
    docs = []
    for f in files:
        try:
            d = LOADERS[f.suffix.lower()](f)
        except Exception as e:  # noqa: BLE001
            print(f"① {f.name} → 읽기 실패 ({e}) — 건너뜀")
            continue
        print(f"① {f.name} → Document {len(d)}개")
        docs.extend(d)
    return docs


def split(docs: list[Document]) -> list[Document]:
    splitter = RecursiveCharacterTextSplitter(
        chunk_size=C.CHUNK_SIZE, chunk_overlap=C.CHUNK_OVERLAP,
        separators=["\n\n", "\n", ". ", "다. ", " ", ""],
    )
    chunks = splitter.split_documents(docs)
    for i, c in enumerate(chunks):
        c.metadata["chunk_id"] = i
    return chunks


def show(chunks: list[Document], n: int = 6) -> None:
    print("── ③ 청크 몇 개와 metadata (저장 안 함) ──")
    # 파일마다 골고루 보이도록 파일별로 앞쪽 청크를 고른다
    by_src: dict[str, list[Document]] = {}
    for c in chunks:
        by_src.setdefault(c.metadata["source"], []).append(c)
    picked = []
    while len(picked) < n and any(by_src.values()):
        for src in list(by_src):
            if by_src[src] and len(picked) < n:
                picked.append(by_src[src].pop(0))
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
    chunks = split(docs)
    lens = [len(c.page_content) for c in chunks]
    print(f"② 분할 → 청크 {len(chunks)}개 · 평균 {sum(lens) // max(len(lens), 1)}자 · 가장 긴 것 {max(lens, default=0)}자")
    print(f"   (CHUNK_SIZE={C.CHUNK_SIZE}, CHUNK_OVERLAP={C.CHUNK_OVERLAP})")

    if args.show:
        show(chunks)
        print("→ metadata 의 source · page · row · title 이 슬랙 답의 «📚 근거» 가 됩니다. 괜찮으면 --show 없이 다시.")
        return

    from langchain_community.vectorstores import FAISS
    from langchain_ollama import OllamaEmbeddings

    print(f"③ 임베딩 중… ({len(chunks)}개, 처음엔 몇 분 걸릴 수 있습니다)")
    emb = OllamaEmbeddings(model=C.EMBED_MODEL, base_url=C.OLLAMA_URL)
    vs = FAISS.from_documents(chunks, emb)
    vs.save_local(str(out))
    (out / "index_info.json").write_text(json.dumps(
        {"embed_model": C.EMBED_MODEL, "chunks": len(chunks), "source_folder": folder.name},
        ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"✅ 저장 완료 → {out.name}/  (bot_config.INDEX = \"{out.name}\" 인지 확인)")


if __name__ == "__main__":
    main()
