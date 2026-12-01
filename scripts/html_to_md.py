#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Конвертация HTML → Markdown для статей КиберЛенинки и веб-страниц."""

import os
from pathlib import Path


def html_to_markdown(html_text: str) -> str:
    """Простая конвертация HTML в Markdown с поддержкой заголовков, таблиц и списков."""
    lines = html_text.split('\n')
    md_lines = []
    in_list = False

    for line in lines:
        stripped = line.strip()

        # Пропускаем мусорные теги и скрипты
        if any(tag in stripped.lower() for tag in ['<script', '<style', '<meta', '<link']):
            continue

        # Заголовки h1-h6
        for level in range(1, 7):
            marker = '#' * level + ' '
            if stripped.startswith(marker) and not stripped.startswith('#!'):
                md_lines.append(stripped[marker.__len__():])
                break
        else:
            # Пустые строки и пробелы пропускаем (но сохраняем одну пустую)
            if stripped == '' or stripped.isspace():
                continue

            # Списки — преобразуем <li> в - 
            if stripped.startswith('<li>') and not in_list:
                in_list = True
                md_lines.append('  ' + stripped[4:].replace('</li>', '').strip())
                continue
            elif in_list and (stripped.endswith('</li>') or stripped.startswith('<li>')):
                if stripped.startswith('<li>'):
                    md_lines.append('  ' + stripped[4:].replace('</li>', '').strip())
                else:
                    in_list = False
                continue

            # Таблицы — упрощённая обработка
            if '<table>' in line.lower() or '<tr>' in line.lower():
                md_lines.append(stripped)  # оставляем как есть, RAG справится с таблицами в HTML
                continue

            # Пустые блоки и переносы строк
            if stripped in ('</p>', '</div>', '</section>', '</article>'):
                continue

            md_lines.append(stripped)

    return '\n'.join(md_lines)


def convert_file(src_path: Path, dst_path: Path) -> None:
    """Конвертирует HTML файл в Markdown."""
    print(f"Converting {src_path.name}...")

    with open(src_path, 'r', encoding='utf-8') as f:
        html_text = f.read()

    # Пропускаем слишком большие файлы (возможно, страница с таблицей всех статей)
    if len(html_text.encode('utf-8')) > 1_000_000:
        print(f"  [SKIP] File too large ({len(html_text)} bytes)")
        return

    md_text = html_to_markdown(html_text)

    # Сохраняем в MD
    dst_path.write_text(md_text, encoding='utf-8')
    size_kb = len(md_text.encode('utf-8')) / 1024
    print(f"  [OK] Saved {size_kb:.1f} KB")


def main() -> None:
    raw_dir = Path(r"D:\Obsidian_Garuss\Learn_URFU\2026_2027\7 семестр\Предметы\6. Проектный практикум 6\StudentAssistantURFU\data\kb\raw")
    md_dir = raw_dir.parent / "md"

    print(f"Converting HTML files to Markdown in: {raw_dir}\n")

    converted = []
    for f in sorted(raw_dir.iterdir()):
        if f.suffix.lower() == ".html":
            dst = md_dir / (f.stem + ".md")
            convert_file(f, dst)
            converted.append((dst.name, str(dst.relative_to(Path.cwd()))))

    print("\n" + "="*60)
    print("Conversion complete:")
    for name, path in converted:
        print(f"  {name} → md/{path}")


if __name__ == "__main__":
    main()
