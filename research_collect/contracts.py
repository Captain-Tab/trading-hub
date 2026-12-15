from dataclasses import dataclass
from research_data.contracts import AccessContext, CRUD, require, digest

DIRECTORY = CRUD | {"enable", "disable"}
ACTIONS = {"source": DIRECTORY, "endpoint": DIRECTORY, "catalog": {"preview","commit","export"},
           "collection": {"preview","commit","get","resume"}}
POLICIES = ("temporary","index","archive")


@dataclass(frozen=True)
class Context(AccessContext):
    # 授权来自宿主，不接收请求体中声明的权限。
    permissions: frozenset = frozenset()
    budget: object = None
    agent: str = ""
    step: str = ""
    refresh: bool = False
    sec_projection: object = None

    def allows(self, request, permission):
        return permission in self.permissions and self.binding == digest(request)


def validate(q):
    require(isinstance(q,dict) and q.get("resource") in ACTIONS)
    require(q.get("action") in ACTIONS[q["resource"]])
    require(q.get("mode","brief") in {"brief","full","stats"})
    if q["resource"] == "collection":
        require(q.get("fetchMode","auto") in {"auto","refresh","local_only"})
        require(q.get("storagePolicy","temporary") in POLICIES)
    for name in ("id","operationId","manifest","runId","cursor"):
        if name in q:
            require(isinstance(q[name],str) and q[name].strip())
    for name in ("expectedRevision","limit"):
        if name in q:
            require(type(q[name]) is int and q[name]>0)
