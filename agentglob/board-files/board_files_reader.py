"""Run by board_files.py in its own process, with limits and no keys: <pdf> <out.json> <most pages> <seconds> <bytes>.

The masks run here too, not in the gateway: whatever a strange PDF does to them, only this process is slow."""
import json
import re
import sys

MOST_TEXT = 2_000_000

_LONG = re.compile(r"(?<![\d.,$])\d{9,}(?!\d)(?![.,]\d)")
_DASHED_CARD = re.compile(r"(?<![\d-])\d{4}-\d{4}-\d{4}-\d{4}(?![\d-])")
# After a word that says what it is: one long number, or groups with one kind of separator.
_NAMED = re.compile(
    r"((?:account|acct|a/c|routing|aba|card) ?(?:number|no\.?|num\.?|#)? ?[:#]? ?)"
    r"(\d{8,}|\d{2,8}(?:-\d{1,8}){1,4}|\d{4,6}(?: \d{4,6}){2,3})(?![\d/-])(?![.,]\d)", re.I)


def _luhn(number: str) -> bool:
    digits = [int(c) for c in number if c.isdigit()][::-1]
    return sum(digits[::2]) % 10 == sum(sum(divmod(d * 2, 10)) for d in digits[1::2]) * -1 % 10


def mask(text: str) -> str:
    """Account and card numbers keep their last 4 digits. Amounts, dates, check numbers and ledger codes stay.
    A help, not a wall: a number in an unusual form can stay as it is."""
    def short(number: str) -> str:
        return "****" + re.sub(r"\D", "", number)[-4:]

    def named(m: re.Match) -> str:
        number, digits = m.group(2), re.sub(r"\D", "", m.group(2))
        # 5010-000-00 in a ledger is a code and 2026-12-28 is a date; "Account 1200 1300 1400" are amounts.
        marked = m.group(1).rstrip()[-1:] in ":#." or m.group(1).lower().split()[-1:] in (["number"], ["no"], ["num"])
        is_card = " " in number and len(digits) == 16 and _luhn(digits)
        return m.group(1) + short(number) if 8 <= len(digits) <= 20 and (number.isdigit() or marked or is_card) else m.group()

    text = _DASHED_CARD.sub(lambda m: short(m.group()) if _luhn(m.group()) else m.group(), text)
    return _NAMED.sub(named, _LONG.sub(lambda m: short(m.group()), text))


def tidy(text: str) -> str:
    return "\n".join(line for line in (re.sub(r"[^\S\n]+", " ", raw).strip() for raw in text.split("\n")) if line)


def read(path: str, most: int) -> dict:
    import pdfplumber
    from pdfminer.pdfdocument import PDFPasswordIncorrect
    try:
        with pdfplumber.open(path) as pdf:
            if len(pdf.pages) > most:
                return {"error": "long"}
            pages, size = [], 0
            for page in pdf.pages:
                pages.append(tidy(page.extract_text() or ""))
                size += len(pages[-1])
                if size > MOST_TEXT:
                    return {"error": "long"}
                page.close()  # a long file would keep every page in memory
    except Exception as error:
        chain = [error, error.__cause__, error.__context__, *error.args]
        return {"error": "password" if any(isinstance(e, PDFPasswordIncorrect) for e in chain) else "broken"}
    empty = [n for n, page in enumerate(pages, 1) if len(page) < 20]
    # Some pages may be pictures: the tool says which. A file that is mostly pictures is a scan.
    return {"error": "scan"} if len(empty) * 2 > len(pages) or not pages else {
        "pages": pages, "masked": [mask(page) for page in pages], "empty": empty}


def _limit(seconds: int, memory: int) -> None:
    import resource
    try:  # if the server runs out of memory, this goes and not the gateway
        with open("/proc/self/oom_score_adj", "w") as f:
            f.write("1000")
    except OSError:
        pass
    resource.setrlimit(resource.RLIMIT_AS, (memory, memory))
    resource.setrlimit(resource.RLIMIT_CPU, (seconds, seconds))
    resource.setrlimit(resource.RLIMIT_FSIZE, (50 * 1024 * 1024,) * 2)
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))


if __name__ == "__main__":
    _limit(int(sys.argv[4]), int(sys.argv[5]))
    result = read(sys.argv[1], int(sys.argv[3]))
    with open(sys.argv[2], "w", encoding="utf-8") as f:
        json.dump(result, f, ensure_ascii=False)
