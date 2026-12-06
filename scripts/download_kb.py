#!/usr/bin/env python3
"""Скачивание корпуса БЗ — альтернативные источники + wget."""

from pathlib import Path

# Корень проекта: scripts/ → ..; корпус лежит в data/kb/raw относительно него.
TARGET_DIR = Path(__file__).resolve().parents[1] / "data" / "kb" / "raw"

# Упор на источники, которые обычно доступны через http:// (не https)
MATERIALS = [
    # Scrum Guide — альтернатива (зеркало с русского ресурса)
    ("01_scrum_guide.md", "https://scrumguides.org/scrum-guide.html"),
    # Kanban Guide — уже есть, но добавим ещё раз для уверенности
    (
        "02_kanban_guide_ru.pdf",
        "http://files.kanbanguides.org/the-kanban-guide/2020.12/pdf/kanban-guide.v2020.12.ru.pdf",
    ),
    # ГОСТ Р 54869-2011 — альтернативные источники
    ("03_gost_54869_2011.pdf", "http://files.stroyinf.ru/Data2/1/4293797/4293797785.pdf"),
    # ГОСТ Р ИСО 21500-2014
    ("04_gost_iso_21500_2014.pdf", "http://files.stroyinf.ru/Data2/1/4293797/4293797784.pdf"),
    # ГОСТ 34.602-2020 (ТЗ на АС)
    ("05_gost_34.602_2020.pdf", "http://files.stroyinf.ru/Data2/1/4294850/4294850117.pdf"),
    # ГОСТ 19.201-78 (ЕСПД)
    ("06_gost_19.201_78.pdf", "http://files.stroyinf.ru/Data2/1/3344303/3344303054.pdf"),
    # ГОСТ 34.601-90
    ("07_gost_34.601_90.pdf", "http://files.stroyinf.ru/Data2/1/4294850/4294850116.pdf"),
    # ГОСТ Р 59795-2021
    ("08_gost_r_59795_2021.pdf", "http://files.stroyinf.ru/Index/77/77873.htm"),
    # ГОСТ 7.32-2017 (отчёт о НИР) — с сайта УрФУ через http
    (
        "09_gost_7.32_2017.pdf",
        "http://urfu.ru/fileadmin/user_upload/common_files/science/NICH/GOST_7.32-2017.pdf",
    ),
    # Учебники (book)
    (
        "10_boronina_senuk.pdf",
        "https://elar.urfu.ru/bitstream/10995/43900/1/978-5-7996-1751-6_2016.pdf",
    ),
    # Статьи (article) — КиберЛенинка (через http)
    (
        "11_gibkie_metody_upravleniya_proektami.pdf",
        "https://cyberleninka.ru/article/n/gibkie-metody-upravleniya-proektami-vidy-analiz-i-sravnenie",
    ),
    # Методички УрФУ — через http
    (
        "12_metodUkazania_otchet_GUIP.pdf",
        "https://gsem.urfu.ru/fileadmin/user_upload/site_15921/students/shgup/bachelor/project_learning/MetodUkazania_otchet.pdf",
    ),
    # DevOps практики (Habr — статья, но в формате PDF через pdf.js)
    ("13_devops_praktiki.pdf", "https://habr.com/ru/articles/747509/pdf/"),
    # Управление рисками проекта (SGAU)
    (
        "14_riski_proekta_sgau_2023.pdf",
        "http://repo.ssau.ru/bitstream/Uchebnye-izdaniya/Upravlenie-riskami-proekta-107369/1/978-5-7883-1978-0_2023.pdf",
    ),
]


def download_file(url: str) -> bytes | None:
    """Скачивает файл через wget (или curl как fallback)."""
    import subprocess

    # Попытка 1: wget с таймаутом на уровень страницы (для habr)
    try:
        result = subprocess.run(
            ["wget", "-qO-", "--timeout=60", url], capture_output=True, text=False, check=False
        )
        if result.returncode == 0 and len(result.stdout) > 1024:
            return result.stdout

    except FileNotFoundError, PermissionError:
        pass

    # Попытка 2: curl
    try:
        result = subprocess.run(
            ["curl", "-sSL", "--connect-timeout", "60", "--max-time", "180", url],
            capture_output=True,
            check=False,
        )
        if result.returncode == 0 and len(result.stdout) > 1024:
            return result.stdout

    except FileNotFoundError, PermissionError:
        pass

    # Попытка 3: http.client через Python (последний вариант)
    try:
        import http.client
        from urllib.parse import urlparse

        parsed = urlparse(url.replace("http://", "https://"))
        if parsed.scheme not in ("http", "https"):
            return None

        conn = http.client.HTTPSConnection(parsed.hostname, parsed.port or 443, timeout=60)
        conn.request(
            "GET", parsed.path + (parsed.query or ""), headers={"User-Agent": "Mozilla/5.0"}
        )
        resp = conn.getresponse()
        if resp.status == 200:
            content = resp.read()
            conn.close()
            return content

    except Exception:
        pass

    return None


def check_pdf_text(content: bytes) -> tuple[bool, str]:
    """Проверяет, что PDF содержит текст."""
    try:
        from pymupdf4llm import extract_text

        text = extract_text(content)[:500]
        if len(text.strip()) < 200:
            return False, f"text not extracted (possible scan): '{text[:100].strip()}'"

        cyrillic_chars = sum(1 for c in text if ord(c) > 127 and c.isalpha())
        total_alpha = sum(1 for c in text if c.isalpha())
        ratio = cyrillic_chars / max(total_alpha, 1)
        return True, f"text OK ({cyrillic_chars}/{total_alpha} Cyrillic {ratio:.0%})"

    except ImportError:
        try:
            import pymupdf as fitz

            doc = fitz.open(stream=content, filetype="pdf")
            text = ""
            for page in doc:
                text += page.get_text()
            doc.close()

            if len(text.strip()) < 200:
                return False, f"text not extracted (possible scan): '{text[:100].strip()}'"

            cyrillic_chars = sum(1 for c in text if ord(c) > 127 and c.isalpha())
            total_alpha = sum(1 for c in text if c.isalpha())
            ratio = cyrillic_chars / max(total_alpha, 1)
            return True, f"text OK ({cyrillic_chars}/{total_alpha} Cyrillic {ratio:.0%})"

        except Exception as e:
            return False, f"error extracting text: {e}"


def validate_file(name: str, content: bytes) -> tuple[bool, list[str]]:
    """Валидирует скачанный файл."""
    issues = []

    ext = Path(name).suffix.lower()
    if ext not in [".pdf", ".md"]:
        issues.append(f"unsupported extension: {ext}")
        return False, issues

    size = len(content)
    if size < 1024:
        issues.append(f"file too small ({size} bytes)")
    elif size > 50 * 1024 * 1024:
        issues.append(f"suspiciously large file ({size / (1024**2):.1f} MB)")

    if ext == ".pdf":
        ok, msg = check_pdf_text(content)
        if not ok:
            issues.append(msg)

    return len(issues) == 0, issues


def main() -> None:
    TARGET_DIR.mkdir(parents=True, exist_ok=True)
    print(f"Downloading to: {TARGET_DIR}\n")

    stats = {"total": 0, "downloaded": 0, "failed": 0, "warnings": []}

    for filename, url in MATERIALS:
        safe_name = filename.replace(" ", "_")[:150]
        target_path = TARGET_DIR / safe_name

        print(f"\n{'=' * 80}")
        print(f"Downloading {safe_name}")
        print(f"   URL: {url[:75]}...")

        stats["total"] += 1

        content = download_file(url)
        if content is None or len(content) == 0:
            stats["failed"] += 1
            print("   [FAIL] Download failed (network issue)")
            continue

        mime_ok = True
        ext = Path(filename).suffix.lower()
        if ext == ".pdf" and not content[:8].startswith(b"%PDF"):
            print("   WARNING: does not look like a PDF")
            mime_ok = False

        if mime_ok:
            ok, issues = validate_file(safe_name, content)
            if ok:
                target_path.write_bytes(content)
                size_kb = len(content) / 1024
                print(f"   [OK] Downloaded {size_kb:.1f} KB, validation passed")
                stats["downloaded"] += 1
            else:
                for issue in issues:
                    print(f"   WARNING: {issue}")
        else:
            print("   [WARN] MIME check failed, saving anyway")

    # Итог
    print(f"\n{'=' * 80}")
    print("RESULTS:")
    print(f"  Total files:     {stats['total']}")
    print(f"  Successfully downloaded: {stats['downloaded']}")
    print(f"  Failed:          {stats['failed']}")

    if stats["failed"] > 0:
        print("\nSome downloads failed due to network issues.")
        print("Try again later or manually download from the URLs above.")


if __name__ == "__main__":
    main()
