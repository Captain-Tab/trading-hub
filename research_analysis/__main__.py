"""只读核对资料库中的语义主张。"""
from tools.research_core import cli
from .library import review


def run(request, root):
    if set(request) - {"claims", "cutoff", "asOf"} or not request.get("claims"):
        raise ValueError("只接受非空 claims、cutoff 和可选 asOf")
    if not all(isinstance(c, dict) and "subject" in c for c in request["claims"]):
        raise ValueError("资料核对需要 subject，证券指标请使用公司入口")
    results = review(request["claims"], [], request["cutoff"], request.get("asOf"), root=root)
    return dict(claims=results, phase="partial" if any(r["gaps"] for r in results) else "complete")


if __name__ == "__main__":
    cli(run)
