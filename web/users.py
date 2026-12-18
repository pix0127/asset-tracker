import getpass
import sys

import accounts


def main(argv: list[str] | None = None) -> int:
    args = sys.argv[1:] if argv is None else argv
    if len(args) < 2 or args[0] != "reset":
        print("用法：python -m web.users reset <帳號>", file=sys.stderr)
        return 1
    name = args[1]
    first = getpass.getpass("新密碼：")
    second = getpass.getpass("再輸入一次新密碼：")
    if first != second:
        print("兩次輸入的密碼不一致", file=sys.stderr)
        return 1
    try:
        accounts.set_password(name, first)
    except accounts.AccountError as e:
        print(str(e), file=sys.stderr)
        return 1
    print(f"已重設 {name} 的密碼")
    return 0


if __name__ == "__main__":
    sys.exit(main())
