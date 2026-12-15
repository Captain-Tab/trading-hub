import os
import re
from research_data.contracts import ROOT


def contact():
    value=os.getenv("SEC_CONTACT_EMAIL","").strip()
    config=ROOT/".env"
    if not value and config.is_file() and not config.is_symlink():
        with config.open(encoding="utf-8") as file:
            for line in file:
                if line.startswith("SEC_CONTACT_EMAIL="):
                    value=line.split("=",1)[1].strip().strip("'\"")
                    break
    if re.fullmatch(r"[a-zA-Z0-9._%+-]+@[a-zA-Z0-9.-]+\.[a-zA-Z]{2,}",value):
        return "trading-hub "+value
    return ""
