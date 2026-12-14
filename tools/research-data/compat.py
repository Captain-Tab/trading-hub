"""仅供已有 X 同步命令使用。"""
import json
import sys
from pathlib import Path

sys.path.insert(0,str(Path(__file__).resolve().parents[2]))
from research_data.compat import old_sync
from research_data.contracts import AccessContext, Rejected, unique, require, digest

if __name__=="__main__":
    try:
        raw=sys.stdin.buffer.read()
        opts=json.loads(raw,object_pairs_hook=unique)
        root=Path(sys.argv[1])
        grant=None
        if opts.get("write"):
            require(sys.argv[2:]==["--write-binding",digest(raw)],"approval_required")
            grant=AccessContext(root,"legacy.sync",digest(opts))
        print(json.dumps(old_sync(root,opts,authorization=grant)))
    except Rejected as exc:
        sys.exit(str(exc))
    except Exception:
        sys.exit("研究库操作失败")
