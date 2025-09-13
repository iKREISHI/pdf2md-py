# PDF -> Markdown конвертер
## Зависимости: 
 - PyMuPDF (fitz)
## Установка:
```bash
pip install "pymupdf>=1.25.0"
```
или
```
uv sync
```

## Возможности:
- Текст с базовой разметкой Markdown (заголовки по размеру шрифта, **bold**, *italic*)
- Списки (буллеты и нумерация)
- Экспорт всех изображений (PNG/JPG как в источнике) и добавление ссылок в MD
- Диапазон страниц, директория и имя выходного файла, отключаемые изображения

## Примеры использования:
```
# Конвертировать один файл, результат рядом: report.pdf -> report.md + report_images/
python pdf2md.py input/report.pdf

# Явно указать выходной .md
python pdf2md.py input/report.pdf -o output/report_converted.md

# Сохранить изображения в кастомную папку:
python pdf2md.py input/book.pdf --images-dir output/book_imgs

# Конвертировать все PDF из папки (каждый в свой .md):
python pdf2md.py input_dir

# Только страницы 1–3 и 10:
python pdf2md.py docs/guide.pdf --pages 1-3,10

# Без выгрузки изображений:
python pdf2md.py whitepaper.pdf --no-images

# Повышенная информативность лога:
python pdf2md.py thesis.pdf -v
```