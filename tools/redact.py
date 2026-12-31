#!/usr/bin/env python3
import getpass
import re
import sys
from pathlib import Path
from typing import cast

import pymupdf

from paths import SECRETS

PATTERNS = {
    "身分證字號": r"[A-Z][12]\d{8}",
    "卡號": r"\d{4}[- ]\d{4}[- ]\d{4}[- ]\d{4}",
    "帳號/長數字": r"\d[\d-]{8,}\d",
    "手機": r"09\d{2}[- ]?\d{3}[- ]?\d{3}",
    "Email": r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+",
}
MIN_DIGITS = {"帳號/長數字": 10}


def password_candidates(pid, bday):
    out = []

    def add(label, pw):
        if pw and all(pw != p for _, p in out):
            out.append((label, pw))

    bdays = {}
    if bday:
        y, m, d = int(bday[:4]), bday[4:6], bday[6:8]
        roc = y - 1911
        bdays = {
            "生日 YYYYMMDD": bday,
            "生日 民國 YYYMMDD": f"{roc:03d}{m}{d}",
            "生日 民國 YYMMDD": f"{roc}{m}{d}",
            "生日 YYMMDD": f"{bday[2:]}",
            "生日 MMDD": f"{m}{d}",
            "生日 YYYY": bday[:4],
        }
    up = pid.upper()
    if pid:
        add("身分證(大寫)", up)
        add("身分證(原樣)", pid)
        add("身分證(小寫)", pid.lower())
        for n in (4, 5, 6, 8):
            add(f"身分證後{n}碼", up[-n:])
        add("身分證數字部分", up[1:])
    for label, b in bdays.items():
        add(label, b)
    if pid and bday:
        add("身分證後2碼+生日MMDD", up[-2:] + bday[4:8])
        add("身分證後4碼+生日MMDD", up[-4:] + bday[4:8])
    if pid:
        for label, b in bdays.items():
            add(f"身分證大寫+{label}", up + b)
            add(f"{label}+身分證大寫", b + up)
            add(f"身分證小寫+{label}", pid.lower() + b)
    return out


def open_pdf(path, pid, bday):
    doc = pymupdf.open(path)
    if not doc.needs_pass:
        print("此 PDF 沒有加密")
        return doc
    for label, pw in password_candidates(pid, bday):
        if doc.authenticate(pw):
            print(f"解密成功，密碼規則：{label}")
            return doc
    print("自動嘗試的密碼都不對")
    try:
        pw = getpass.getpass("手動輸入密碼（直接 Enter 放棄）: ")
    except EOFError:
        sys.exit("無法解密（非互動模式，無法手動輸入密碼）")
    if pw and doc.authenticate(pw):
        print("解密成功（手動密碼）")
        return doc
    sys.exit("無法解密，請確認 email 裡寫的密碼規則")


def find_sensitive(text, literals):
    found = {}
    for lit in literals:
        if lit and lit in text:
            found.setdefault("你提供的姓名/ID", set()).add(lit)
    for label, pat in PATTERNS.items():
        for m in re.finditer(pat, text):
            s = m.group(0)
            if len(re.sub(r"\D", "", s)) < MIN_DIGITS.get(label, 0):
                continue
            found.setdefault(label, set()).add(s)
    return found


def load_secrets():
    path = SECRETS
    vals = {}
    if path.exists():
        for ln in path.read_text(encoding="utf-8").splitlines():
            ln = ln.strip()
            if ln and not ln.startswith("#") and "=" in ln:
                k, v = ln.split("=", 1)
                vals[k.strip()] = v.strip()
    return vals


def redact_one(src, dst, name, pid, bday):
    dst.parent.mkdir(parents=True, exist_ok=True)
    doc = open_pdf(src, pid, bday)

    literals = []
    if name:
        literals += [name, " ".join(name), "　".join(name)]
        if len(name) >= 3:
            literals += [name[0] + m * (len(name) - 2) + name[-1] for m in "ＯO○◎*＊Ｘx"]
    if pid:
        literals += [pid, pid.upper()]
    literals = list(dict.fromkeys(literals))

    counts = {}
    for page in doc:
        targets = set(literals)
        for label, strings in find_sensitive(page.get_text(), literals).items():
            counts[label] = counts.get(label, 0) + len(strings)
            targets |= strings
        for t in targets:
            for rect in page.search_for(t):
                page.add_redact_annot(rect, fill=(0, 0, 0))
        page.apply_redactions()

    doc.save(dst, garbage=4, deflate=True, encryption=pymupdf.PDF_ENCRYPT_NONE)  # pyright: ignore[reportAttributeAccessIssue]
    doc.close()

    out = pymupdf.open(dst)
    text = "".join(cast(str, p.get_text()) for p in out)
    images = sum(len(p.get_images()) for p in out)
    left = find_sensitive(text, literals)
    if left:
        dst.unlink()
        sys.exit(f"驗證失敗，文字層仍殘留：{', '.join(left)}。已刪除輸出檔")

    print(f"完成：{dst}")
    print("已遮蔽：" + ("、".join(f"{k} {v} 處" for k, v in counts.items()) or "（沒有找到符合的內容）"))
    print("驗證：輸出檔文字層已查無上述內容")
    if images:
        print(f"注意：PDF 內有 {images} 張圖片（條碼/QR/logo），請開檔確認其中沒有個資")
    print("請自己開輸出檔看一眼，確認沒漏再交給我")


def main():
    if len(sys.argv) < 2:
        sys.exit("用法: redact.py 原檔1.pdf [原檔2.pdf ...]")
    secrets = load_secrets()
    name = secrets.get("NAME") or input("姓名（會被遮蔽，可留空）: ").strip()
    pid = secrets.get("ID_NUMBER") or getpass.getpass("身分證字號（輸入不顯示，可留空）: ").strip()
    bday = secrets.get("BIRTHDAY") or getpass.getpass("生日 YYYYMMDD（輸入不顯示，可留空）: ").strip()
    if bday and not re.fullmatch(r"\d{8}", bday):
        sys.exit("生日格式要是 8 碼數字，例如 19900315")

    out_dir = Path(__file__).resolve().parent.parent / "samples"
    failed = []
    for arg in sys.argv[1:]:
        src = Path(arg)
        print(f"\n== {src.name} ==")
        try:
            redact_one(src, out_dir / f"{src.stem}_redacted.pdf", name, pid, bday)
        except SystemExit as e:
            print(f"失敗：{e}")
            failed.append(src.name)
    if failed:
        sys.exit(f"\n{len(failed)} 個檔案失敗：{', '.join(failed)}")


if __name__ == "__main__":
    main()
