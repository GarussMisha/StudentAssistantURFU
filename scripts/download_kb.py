#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Скачивание и валидация корпуса БЗ для RAG-ассистента."""

import os
import sys
import hashlib
import mimetypes
from pathlib import Path


TARGET_DIR = r"D:\Obsidian_Garuss\Learn_URFU\2026_2027\7 семестр\Предметы\6. Проектный практикум 6\StudentAssistantURFU\data\kb\raw"

MATERIALS = [
    # Agile / Scrum / Kanban
    ("Scrum_Guide_Russian.pdf", "https://scrumguides.org/docs/scrumguide/v2020/2020-Scrum-Guide-Russian.pdf"),
    ("Kanban_Guide_Russian.pdf", "https://kanbanguides.org/the-kanban-guide/2020.12/pdf/kanban-guide.v2020.12.ru.pdf"),
    # ГОСТы — управление проектами
    ("GOST_R_54869-2011_Proektnyj_menedzhment.pdf", "https://www.isopm.ru/download/gost-54869.pdf"),
    ("GOST_R_ISO_21500-2014_Upravlenie_proektami.pdf", "https://www.isopm.ru/download/GOST_R_ISO_21500-2014.pdf"),
    # ГОСТы — ТЗ и документация
    ("GOST_34.602-2020_TZ_AS.pdf", "https://www.swrit.ru/doc/gost34/34.602-2020.pdf"),
    ("GOST_19.201-78_ESPD_TZ.pdf", "https://www.swrit.ru/doc/espd/19.201-78.pdf"),
    ("GOST_34.601-90_Stadii_AS.pdf", "https://mpei.ru/Structure/Universe/tanpe/structure/astpc/DocLib/diploma/GOST_34.601-90.pdf"),
    ("GOST_R_59795-2021_Dokumenty_AS.pdf", "https://temperia.ru/wp-content/uploads/2024/10/gost-59795-2021.pdf"),
    # ГОСТ — отчётность
    ("GOST_7.32-2017_Otchet_NIR.pdf", "https://urfu.ru/fileadmin/user_upload/common_files/science/NICH/GOST_7.32-2017.pdf"),
    # Учебники (book)
    ("Boronina_Senuk_Osnovy_upravlenija_proektami.pdf", "https://elar.urfu.ru/bitstream/10995/43900/1/978-5-7996-1751-6_2016.pdf"),
    ("Baulina_Upravlenie_proektami_VGASU.pdf", "https://vgasu.ru/attachments/oi_baulina_01.pdf"),
    ("Sinyak_Upravlenie_proektami_BelSTU.pdf", "https://elib.belstu.by/bitstream/123456789/29086/1/Sinyak-Upravlenie-proektami.pdf"),
    ("Riski_Proekta_SGAU_2023.pdf", "https://repo.ssau.ru/bitstream/Uchebnye-izdaniya/Upravlenie-riskami-proekta-107369/1/978-5-7883-1978-0_2023.pdf"),
    # Статьи (article) — КиберЛенинка
    ("Gibkie_metody_upravlenija_proektami_KL.pdf", "https://cyberleninka.ru/article/n/gibkie-metody-upravleniya-proektami-vidy-analiz-i-sravnenie"),
    ("Agile_i_Scrum_perspektivy_buduschego_KL.pdf", "https://cyberleninka.ru/article/n/agile-i-scrum-perspektivy-buduschego"),
    ("Agile_metodologii_v_upravlenii_biznesom_KL.pdf", "https://cyberleninka.ru/article/n/agile-metodologii-v-upravlenii-biznesom-ot-teorii-k-praktike"),
    ("Metody_i_instrumenty_upravlenija_riskami_KL.pdf", "https://cyberleninka.ru/article/n/metody-i-instrumenty-upravleniya-riskami-v-proektnom-menedzhmente-analiz-i-optimizatsiya"),
    ("Praktika_vnedreniya_DevOps_CI_CD_KL.pdf", "https://cyberleninka.ru/article/n/praktika-vnedreniya-devops-i-ci-cd-v-komandnoy-razrabotke-programmnogo-obespecheniya"),
    ("Testirovanie_v_Devops_KL.pdf", "https://cyberleninka.ru/article/n/testirovanie-v-devops-metodologii-i-rekomendovannye-praktiki-po-avtomatizatsii"),
    ("Upravlenie_riskami_v_proektah_strategii_KL.pdf", "https://cyberleninka.ru/article/n/upravlenie-riskami-v-proektah-strategii-i-metody"),
    # Методички УрФУ (methodical)
    ("MetodUkazania_otchet_GUIP.pdf", "https://gsem.urfu.ru/fileadmin/user_upload/site_15921/students/shgup/bachelor/project_learning/MetodUkazania_otchet.pdf"),
    ("OM_Proektnyj_praktikum_2_UrFU.pdf", "https://urfu.ru/fileadmin/user_upload/common_files/education/licensing/2_41.04.06_InEHU/OM_Proektnyi___praktikum_2.pdf"),
    ("Instrukcija_projektnoe_obuchenie_LK_UrFU.pdf", "https://dit.urfu.ru/fileadmin/user_upload/site_15560/manuals/ruk_op/Instrukcija_dlja_studentov_po_proektnomu_obucheniju_v_LK__1_.pdf"),
]


def sanitize_filename(name: str) -> str:
    """Сanitize filename for Windows filesystem."""
    invalid = '<>:"/\|?*'
    result = name
    for ch in invalid:
        result = result.replace(ch, "_")
    return result[:200]


def download_file(url: str) -> bytes | None:
    """Скачивает файл по URL. Возвращает b'' при ошибке."""
    import requests

    try:
        resp = requests.get(url, timeout=60, allow_redirects=True, stream=True)
        resp.raise_for_status()
        return resp.content
    except Exception as e:
        print(f"  [FAIL] {url[:75]}... -> {e}")
        return None


def check_pdf_text(content: bytes) -> tuple[bool, str]:
    """Проверяет, что PDF содержит текст (не скан)."""
    try:
        from pymupdf4llm import extract_text
        text = extract_text(content)[:500]  # пробуем извлечь ~500 символов
        if len(text.strip()) < 200:
            return False, f"text not extracted (possible scan): '{text[:100].strip()}'"
        cyrillic_chars = sum(1 for c in text if ord(c) > 127 and c.isalpha())
        total_alpha = sum(1 for c in text if c.isalpha())
        ratio = cyrillic_chars / max(total_alpha, 1)
        return True, f"text OK ({cyrillic_chars}/{total_alpha} Cyrillic {ratio:.0%})"
    except ImportError:
        # fallback через PyMuPDF
        try:
            import fitz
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
    os.makedirs(TARGET_DIR, exist_ok=True)
    print(f"Downloading to: {TARGET_DIR}\n")

    stats = {"total": 0, "downloaded": 0, "failed": 0}

    for filename, url in MATERIALS:
        safe_name = sanitize_filename(filename)
        target_path = TARGET_DIR / safe_name

        print(f"\n{'='*80}")
        print(f"Downloading {safe_name}")
        print(f"   URL: {url[:75]}...")

        stats["total"] += 1

        content = download_file(url)
        if content is None or len(content) == 0:
            stats["failed"] += 1
            print(f"   [FAIL] Download failed")
            continue

        mime = mimetypes.guess_type(url)[0] or ""
        if mime and not mime.startswith("application/pdf"):
            print(f"   WARNING: MIME {mime} (expected application/pdf)")

        ok, issues = validate_file(safe_name, content)
        if ok:
            target_path.write_bytes(content)
            size_kb = len(content) / 1024
            print(f"   [OK] Downloaded {size_kb:.1f} KB, validation passed")
            stats["downloaded"] += 1
        else:
            for issue in issues:
                print(f"   WARNING: {issue}")

    print(f"\n{'='*80}")
    print("RESULTS:")
    print(f"  Total files:     {stats['total']}")
    print(f"  Successfully downloaded: {stats['downloaded']}")
    print(f"  Errors:          {stats['failed']}")

    if stats["failed"] > 0:
        sys.exit(1)


if __name__ == "__main__":
    main()
