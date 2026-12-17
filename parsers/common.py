import re
from decimal import Decimal
from typing import cast

AMOUNT = re.compile(r"^-?\d{1,3}(?:,\d{3})*\.\d{2}$")
MASKED_ACCT = re.compile(r"^\d+\*+\d+$")
CURRENCY = re.compile(r"^[A-Z]{3}$")
Y_TOL = 3.0
LAYOUT_CHAR_PT = 3.0


def page_text(page) -> str:
    return cast(str, page.get_text())


def dec(s):
    return Decimal(s.replace(",", ""))


def group_lines(page):
    words = sorted(page.get_text("words"), key=lambda w: (w[1], w[0]))
    lines = []
    for w in words:
        if lines and abs(lines[-1]["y"] - w[1]) <= Y_TOL:
            lines[-1]["words"].append(w)
        else:
            lines.append({"y": w[1], "words": [w]})
    for ln in lines:
        ln["words"].sort(key=lambda w: w[0])
        ln["text"] = " ".join(w[4] for w in ln["words"])
    return lines


def layout_text(doc):
    out = []
    for page in doc:
        for ln in group_lines(page):
            buf = []
            for w in ln["words"]:
                pos = int(w[0] / LAYOUT_CHAR_PT)
                if buf and pos <= len(buf):
                    buf.append(" ")
                elif pos > len(buf):
                    buf.extend(" " * (pos - len(buf)))
                buf.extend(w[4])
            out.append("".join(buf))
    return "\n".join(out)
