#!/usr/bin/env python3

import argparse
import sys
import os
import re
from pathlib import Path
from typing import List, Tuple, Optional, Dict

try:
    import fitz  # PyMuPDF
except Exception as e:
    print("Не удалось импортировать PyMuPDF (fitz). Установите пакет:\n  pip install 'pymupdf>=1.25.0'", file=sys.stderr)
    raise

BULLET_CHARS = {"•", "◦", "▪", "‣", "–", "—", "-", "∙"}
NUMERIC_LIST_RE = re.compile(r"^\s*(\d+|[ivx]+|[IVX]+)[\.\)]\s+")
WHITESPACE_RE = re.compile(r"[ \t]+")

def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Конвертер PDF -> Markdown (текст, списки, изображения)."
    )
    parser.add_argument("input_path", help="Путь к PDF-файлу или директории с PDF.")
    parser.add_argument("-o", "--output", help="Путь к выходному .md (только для одиночного файла).")
    parser.add_argument("--images-dir", help="Папка для изображений (по умолчанию <basename>_images).")
    parser.add_argument("--pages", help="Страницы для конвертации, формат: '1-3,7,10-12'. Нумерация с 1.")
    parser.add_argument("--no-images", action="store_true", help="Не экспортировать изображения.")
    parser.add_argument("-v", "--verbose", action="store_true", help="Подробный лог.")
    return parser.parse_args()

def log(msg: str, verbose: bool):
    if verbose:
        print(msg, file=sys.stderr)

def sanitize_filename(name: str) -> str:
    name = re.sub(r"[^\w\-. ]", "_", name, flags=re.UNICODE)
    return name.strip() or "file"

def parse_page_ranges(pages_arg: Optional[str], page_count: int) -> List[int]:
    """Вернёт список индексов страниц (0-based) согласно строке диапазонов."""
    if not pages_arg:
        return list(range(page_count))
    pages = set()
    parts = [p.strip() for p in pages_arg.split(",") if p.strip()]
    for part in parts:
        if "-" in part:
            start_s, end_s = part.split("-", 1)
            try:
                start = max(1, int(start_s))
                end = min(page_count, int(end_s))
                for p in range(start, end + 1):
                    pages.add(p - 1)
            except ValueError:
                pass
        else:
            try:
                p = int(part)
                if 1 <= p <= page_count:
                    pages.add(p - 1)
            except ValueError:
                pass
    ordered = sorted(pages)
    return ordered

def gather_font_stats(doc: "fitz.Document", pages_idx: List[int], verbose: bool) -> Dict[str, float]:
    """Собирает статистику размеров шрифтов (для эвристики заголовков)."""
    sizes = []
    for pi in pages_idx:
        page = doc.load_page(pi)
        data = page.get_text("dict")
        for block in data.get("blocks", []):
            if block.get("type", 0) != 0:
                continue
            for line in block.get("lines", []):
                for span in line.get("spans", []):
                    sz = float(span.get("size", 0))
                    if sz > 0:
                        sizes.append(sz)
    if not sizes:
        # fallback
        return {"median": 10.0, "max": 12.0}

    sizes_sorted = sorted(sizes)
    n = len(sizes_sorted)
    median = sizes_sorted[n // 2] if n % 2 == 1 else 0.5 * (sizes_sorted[n // 2 - 1] + sizes_sorted[n // 2])
    max_sz = sizes_sorted[-1]
    stats = {"median": float(median), "max": float(max_sz)}
    log(f"[fonts] median={stats['median']:.2f}, max={stats['max']:.2f}, samples={n}", verbose)
    return stats

def heading_level_for_size(size: float, median: float, max_sz: float) -> int:
    """
    Простая эвристика:
    - очень крупный текст ~ H1
    - крупнее среднего ~ H2/H3
    """
    if size >= max_sz * 0.97 and size > median * 1.6:
        return 1
    if size >= median * 1.8:
        return 1
    if size >= median * 1.45:
        return 2
    if size >= median * 1.3:
        return 3
    return 0

def normalize_spaces(s: str) -> str:
    return WHITESPACE_RE.sub(" ", s).strip()

def maybe_merge_hyphen(prev: str, cur: str) -> Tuple[str, bool]:
    """
    Если предыдущая строка оканчивалась переносом по дефису, склеиваем с текущей.
    Пример: "инфор-\nмация" -> "информация"
    """
    if prev.endswith("-"):
        return prev[:-1] + cur.lstrip(), True
    return prev, False

def is_bullet_line(text: str) -> bool:
    stripped = text.lstrip()
    if not stripped:
        return False
    if stripped[0] in BULLET_CHARS:
        # Убираем случаи длинного тире, когда это не пункт списка (эвристика)
        if stripped.startswith("— ") or stripped.startswith("– "):
            return False
        return True
    if NUMERIC_LIST_RE.match(stripped):
        return True
    return False

def wrap_style(text: str, span: dict) -> str:
    """Жирный/курсив на основе флагов PyMuPDF."""
    flags = int(span.get("flags", 0))
    is_bold = bool(flags & 2)
    is_italic = bool(flags & 1)
    t = text
    # Экранируем markdown-символы в тексте, но аккуратно
    t = t.replace("*", "\\*").replace("_", "\\_").replace("`", "\\`")
    if is_bold and is_italic:
        return "***" + t + "***"
    if is_bold:
        return "**" + t + "**"
    if is_italic:
        return "*" + t + "*"
    return t

def extract_images_from_page(doc: "fitz.Document", page: "fitz.Page", out_dir: Path, page_num: int, verbose: bool) -> List[Path]:
    out_dir.mkdir(parents=True, exist_ok=True)
    md_paths = []
    images = page.get_images(full=True)
    for idx, img in enumerate(images, start=1):
        xref = img[0]
        try:
            base = doc.extract_image(xref)
            ext = base.get("ext", "png")
            image_bytes = base["image"]
            fname = f"p{page_num:03d}_{idx:02d}.{ext}"
            fpath = out_dir / fname
            with open(fpath, "wb") as f:
                f.write(image_bytes)
            md_paths.append(fpath)
            verbose and print(f"[img] page {page_num} -> {fpath}", file=sys.stderr)
        except Exception as e:
            verbose and print(f"[img] page {page_num} xref={xref} error: {e}", file=sys.stderr)
    return md_paths

def lines_from_page_dict(page_dict: dict) -> List[Tuple[dict, List[dict]]]:
    """
    Возвращает список кортежей (line_meta, spans) для text-block'ов.
    Позволяет пройтись по линиям, не теряя спаны и их стили.
    """
    result = []
    for block in page_dict.get("blocks", []):
        if block.get("type", 0) != 0:
            continue
        for line in block.get("lines", []):
            spans = line.get("spans", [])
            result.append((line, spans))
    return result

def convert_page_to_markdown(page: "fitz.Page", font_stats: Dict[str, float], verbose: bool) -> str:
    pd = page.get_text("dict")
    median = font_stats["median"]
    max_sz = font_stats["max"]

    md_lines: List[str] = []
    current_paragraph = ""
    last_was_list = False

    page_lines = lines_from_page_dict(pd)

    for line_meta, spans in page_lines:
        # Собираем текст строки из спанов с учётом стилей
        raw_parts = []
        max_span_size = 0.0
        for sp in spans:
            txt = sp.get("text", "")
            if not txt:
                continue
            max_span_size = max(max_span_size, float(sp.get("size", 0.0)))
            raw_parts.append(wrap_style(txt, sp))

        raw_text = normalize_spaces("".join(raw_parts))
        if not raw_text:
            # Пустая строка — завершить параграф.
            if current_paragraph:
                md_lines.append(current_paragraph)
                current_paragraph = ""
            last_was_list = False
            md_lines.append("")  # пустая строка для разделения абзацев
            continue

        # Проверка на заголовок
        h_level = heading_level_for_size(max_span_size, median, max_sz)
        if h_level > 0 and len(raw_text) <= 140:
            # завершить абзац перед заголовком
            if current_paragraph:
                md_lines.append(current_paragraph)
                current_paragraph = ""
            last_was_list = False
            md_lines.append(("#" * h_level) + " " + raw_text)
            continue

        # Определение списков
        if is_bullet_line(raw_text):
            if current_paragraph:
                md_lines.append(current_paragraph)
                current_paragraph = ""
            last_was_list = True
            # Нормализация маркера
            stripped = raw_text.lstrip()
            if NUMERIC_LIST_RE.match(stripped):
                # Нумерованный
                md_lines.append("1. " + NUMERIC_LIST_RE.sub("", stripped, count=1))
            else:
                # Буллет
                # Срезаем ведущий символ-маркер
                md_lines.append("- " + stripped[1:].lstrip())
            continue

        # Обычная строка — накапливаем в параграф
        if current_paragraph:
            # Попробовать склеить перенос по дефису
            merged, did = maybe_merge_hyphen(current_paragraph.rstrip(), raw_text)
            if did:
                current_paragraph = merged
            else:
                # Если предыдущей строкой был список — закрываем список и начинаем абзац
                if last_was_list:
                    md_lines.append("")
                    last_was_list = False
                # Иначе просто добавляем пробел для продолжения абзаца
                current_paragraph = current_paragraph + " " + raw_text
        else:
            current_paragraph = raw_text

    # Финальный слив буфера абзаца
    if current_paragraph:
        md_lines.append(current_paragraph)

    # Удаляем двойные пробелы в конце строк
    cleaned = []
    for ln in md_lines:
        cleaned.append(ln.rstrip())
    # Сжимаем избыточные пустые строки
    result = []
    skip_next_blank = False
    for i, ln in enumerate(cleaned):
        if ln == "":
            if result and result[-1] == "":
                # пропустить повторный пустой
                continue
        result.append(ln)
    return "\n".join(result).strip() + "\n"

def convert_pdf_to_markdown(
    pdf_path: Path,
    output_md: Optional[Path],
    images_dir: Optional[Path],
    pages_arg: Optional[str],
    export_images: bool,
    verbose: bool
) -> Path:
    if not pdf_path.exists() or not pdf_path.is_file():
        raise FileNotFoundError(f"PDF-файл не найден: {pdf_path}")

    base_name = pdf_path.stem
    if output_md is None:
        output_md = pdf_path.with_suffix(".md")
    output_md.parent.mkdir(parents=True, exist_ok=True)

    if images_dir is None:
        images_dir = output_md.with_suffix("").parent / f"{sanitize_filename(base_name)}_images"

    doc = fitz.open(pdf_path.as_posix())
    try:
        page_idxs = parse_page_ranges(pages_arg, page_count=len(doc))
        # Статистика шрифтов по выбранным страницам
        font_stats = gather_font_stats(doc, page_idxs, verbose)
        all_md_parts: List[str] = []

        for idx in page_idxs:
            page = doc.load_page(idx)
            log(f"[page] {idx+1}/{len(doc)}", verbose)
            page_md = convert_page_to_markdown(page, font_stats, verbose)
            all_md_parts.append(page_md)

            if export_images:
                md_imgs = extract_images_from_page(doc, page, images_dir, idx + 1, verbose)
                if md_imgs:
                    # Добавим секцию картинок этой страницы
                    all_md_parts.append(f"\n**Изображения страницы {idx + 1}:**\n")
                    for p in md_imgs:
                        rel = os.path.relpath(p, start=output_md.parent)
                        all_md_parts.append(f"![p{idx+1}]({rel.replace(os.sep, '/')})\n")

        final_md = "\n\n".join(all_md_parts).strip() + "\n"
        with open(output_md, "w", encoding="utf-8") as f:
            f.write(final_md)

        log(f"[done] {pdf_path} -> {output_md}", verbose)
        return output_md
    finally:
        doc.close()

def convert_path(input_path: Path, output: Optional[str], images_dir: Optional[str], pages: Optional[str], no_images: bool, verbose: bool):
    if input_path.is_file():
        pdfs = [input_path]
    else:
        if not input_path.exists():
            raise FileNotFoundError(f"Путь не найден: {input_path}")
        pdfs = sorted(p for p in input_path.iterdir() if p.is_file() and p.suffix.lower() == ".pdf")

    if not pdfs:
        raise FileNotFoundError("Не найдено PDF-файлов для обработки.")

    if len(pdfs) > 1 and output:
        raise ValueError("Ключ -o/--output можно использовать только для одиночного PDF-файла.")

    for pdf in pdfs:
        out_md = Path(output) if output else None
        imgs_dir = Path(images_dir) if images_dir else None
        result_md = convert_pdf_to_markdown(
            pdf_path=pdf,
            output_md=out_md,
            images_dir=imgs_dir,
            pages_arg=pages,
            export_images=(not no_images),
            verbose=verbose
        )
        print(result_md.as_posix())

def main():
    args = parse_args()
    try:
        convert_path(
            input_path=Path(args.input_path),
            output=args.output,
            images_dir=args.images_dir,
            pages=args.pages,
            no_images=args.no_images,
            verbose=args.verbose
        )
    except Exception as e:
        print(f"Ошибка: {e}", file=sys.stderr)
        sys.exit(1)

if __name__ == "__main__":
    main()
