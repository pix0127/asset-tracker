from gmail.client import archive

from . import db, ingest, quotes

if __name__ == "__main__":
    archive()
    ingest.main()
    n, bad = quotes.refresh(db.connect())
    print(f"行情更新 {n} 檔", *bad, sep="\n- " if bad else "")
