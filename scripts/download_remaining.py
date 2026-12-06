#!/usr/bin/env python3
"""Скачивание оставшихся материалов через Google Translate proxy."""

from pathlib import Path

import requests

# Корень проекта: scripts/ → ..; корпус лежит в data/kb/raw относительно него.
RAW_DIR = Path(__file__).resolve().parents[1] / "data" / "kb" / "raw"

MATERIALS = [
    (
        "Scrum_Guide_Russian.pdf",
        "https://translate.google.com/translate?u=https%3A%2F%2Fscrumguides.org%2Fdocs%2Fscrumguide%2Fv2020%2F2020-Scrum-Guide-Russian.pdf&sl=auto&tl=ru",
    ),
    (
        "GOST_19.201-78_ESPD_TZ.pdf",
        "https://translate.google.com/translate?u=http%3A%2F%2Ffiles.stroyinf.ru%2FData2%2F1%2F3344303%2F3344303054.pdf&sl=auto&tl=ru",
    ),
    (
        "GOST_R_ISO_21500-2014_alt.pdf",
        "https://translate.google.com/translate?u=https%3A%2F%2Fprotect.gost.ru%2Fru%2Fdocument%2Fgost-r-iso-21500-2014&sl=auto&tl=ru",
    ),
    (
        "GOST_34.602-2020_alt.pdf",
        "https://translate.google.com/translate?u=https%3A%2F%2Fprotect.gost.ru%2Fru%2Fdocument%2FGOST+34.602-2020&sl=auto&tl=ru",
    ),
    (
        "Gibkie_metody_KL.pdf",
        "https://translate.google.com/translate?u=https%3A%2F%2Fcyrillica.ru%2Farchive%2F57986&sl=auto&tl=ru",
    ),
    (
        "Upravlenie_riskami_SGAU_2023.pdf",
        "http://repo.ssau.ru/bitstream/Uchebnye-izdaniya/Upravlenie-riskami-proekta-107369/1/978-5-7883-1978-0_2023.pdf",
    ),
    (
        "Sinyak_Upravlenie_proektami_BelSTU.pdf",
        "https://translate.google.com/translate?u=https%3A%2F%2Felib.belstu.by%2Fbitstream%2F123456789%2F29086%2F1%2FSinyak-Upravlenie-proektami.pdf&sl=auto&tl=ru",
    ),
    (
        "Baulina_VGASU.pdf",
        "https://translate.google.com/translate?u=https%3A%2F%2Fvgasu.ru%2Fattachments%2Foi_baulina_01.pdf&sl=auto&tl=ru",
    ),
]


def download_file(url: str, max_retries: int = 3) -> bytes | None:
    """Скачивает файл с retry."""
    import time

    for attempt in range(max_retries):
        try:
            resp = requests.get(
                url,
                timeout=90,
                headers={
                    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36"
                },
            )
            if resp.status_code == 200:
                return resp.content
        except Exception as e:
            print(f"  Attempt {attempt + 1}/{max_retries} failed: {e}")
            time.sleep(5)

    return None


def main() -> None:
    RAW_DIR.mkdir(parents=True, exist_ok=True)

    for filename, url in MATERIALS:
        safe_name = filename.replace(" ", "_").replace(".", "__")[:150]
        target_path = RAW_DIR / safe_name

        print(f"\n{'=' * 80}")
        print(f"Downloading {safe_name}")
        print(f"   URL: {url[:75]}...")

        content = download_file(url)
        if content is None or len(content) == 0:
            print("   [FAIL] Download failed (network issue)")
            continue

        # Проверяем MIME-type для PDF
        ext = Path(filename).suffix.lower()
        if ext == ".pdf" and not content[:5].startswith(b"%PDF"):
            print("   WARNING: does not look like a PDF, saving anyway")

        target_path.write_bytes(content)
        size_kb = len(content) / 1024
        print(f"   [OK] Downloaded {size_kb:.1f} KB")

    # Итог
    total = sum(1 for _, _ in MATERIALS)
    downloaded = sum(1 for filename, _ in MATERIALS if (RAW_DIR / Path(filename).name).exists())
    print(f"\n{'=' * 80}")
    print(f"RESULTS: {downloaded}/{total} files downloaded")


if __name__ == "__main__":
    main()
