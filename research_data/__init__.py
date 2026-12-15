"""公共入口。外部资料只能作为请求数据，不能指定实现或权限。"""
import sqlite3
from .contracts import AccessContext, Rejected, error, validate


def execute(request, *, context=None):
    ctx = context or AccessContext()
    try:
        if isinstance(request,dict) and request.get("resource") in {"endpoint","catalog","collection","news_index"}:
            from .catalog import dispatch
            return dispatch(request,ctx)
        validate(request, ctx)
        from .service import dispatch
        return dispatch(request, ctx)
    except Rejected as exc:
        return error(str(exc))
    except (ValueError, KeyError, TypeError, OverflowError, RecursionError, IndexError, AttributeError):
        return error("validation_failed")
    except (OSError, sqlite3.Error):
        return error("storage_unavailable")
