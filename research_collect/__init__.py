"""按明确任务选取入口，所有持久化通过研究资料的公共接口。"""
from research_data.contracts import Rejected, encode, error
from .contracts import Context, validate
from research_data.safety import request_checks


def execute(request, *, context=None):
    ctx = context or Context()
    try:
        validate(request)
        encode(request)
        if request["resource"] == "collection":
            if isinstance(request.get("scope"),dict) and {"postId","keywords"}.intersection(request["scope"]):
                from .x_posts import collect_x as collect
            else:
                from .collector import collect
            with request_checks():
                return collect(request, ctx)
        from .registry import manage
        return manage(request, ctx)
    except Rejected as exc:
        return error(str(exc))
    except (ValueError, KeyError, TypeError, AttributeError, OverflowError, RecursionError):
        return error("validation_failed")
    except OSError:
        return error("storage_unavailable")
