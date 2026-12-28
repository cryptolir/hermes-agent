"""Run by board_files.py in its own process, with limits and no keys: <pdf> <out.json> <most pages>."""
import json
import sys


def read(path: str, most: int) -> dict:
    import pdfplumber
    from pdfminer.pdfdocument import PDFPasswordIncorrect
    try:
        with pdfplumber.open(path) as pdf:
            if len(pdf.pages) > most:
                return {"error": "long"}
            pages = []
            for page in pdf.pages:
                pages.append(page.extract_text() or "")
                page.close()  # a long file would keep every page in memory
    except Exception as error:
        chain = [error, error.__cause__, error.__context__, *error.args]
        return {"error": "password" if any(isinstance(e, PDFPasswordIncorrect) for e in chain) else "broken"}
    # A page or two without text is normal; a file that is nearly all pictures is a scan.
    with_text = sum(1 for p in pages if len(p.strip()) >= 20)
    return {"error": "scan"} if with_text * 2 < len(pages) or not pages else {"pages": pages}


if __name__ == "__main__":
    result = read(sys.argv[1], int(sys.argv[3]))
    with open(sys.argv[2], "w", encoding="utf-8") as f:
        json.dump(result, f, ensure_ascii=False)
