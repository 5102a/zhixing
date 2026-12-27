"""Shared validation for user commands."""


class Invalid(Exception):
    pass


class Conflict(Invalid):
    pass


def require(ok, message="请求无效"):
    if not ok:
        raise Invalid(message)


def value(data, key, limit=1200, required=True):
    v = data.get(key, "")
    require(
        isinstance(v, str) and len(v) <= limit and (not required or v.strip()),
        "请检查必填项和字数",
    )
    return v.strip()
