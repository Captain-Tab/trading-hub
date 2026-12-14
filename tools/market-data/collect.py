"""仅选取 Quiver 历史表格的日线数字列，不执行页面中的代码。"""
import argparse
import re
from datetime import datetime
from html.parser import HTMLParser
from urllib.request import urlopen

from run import normalize
from research_core import encode, symbol, verified


class Prices(HTMLParser):
    def __init__(self):
        super().__init__()
        self.rows = []
        self.header = False
        self.cells = []
        self.cell = None
        self.title = ""
        self.in_title = False

    def handle_starttag(self,tag,attrs):
        if tag=="title":
            self.in_title=True
        if tag=="table":
            self.header=False
        if tag=="tr":
            self.cells=[]
        if tag in ("td","th"):
            self.cell=""

    def handle_data(self,data):
        if self.in_title:
            self.title+=data
        if self.cell is not None:
            self.cell+=data

    def handle_endtag(self,tag):
        if tag=="title":
            self.in_title=False
        if tag in ("td","th") and self.cell is not None:
            self.cells.append(self.cell.strip())
            self.cell=None
        if tag=="tr":
            if self.cells[:5]==["Date","Open","High","Low","Close"]:
                self.header=True
            elif self.header and len(self.cells)>=5:
                day=datetime.strptime(self.cells[0],"%b %d, %Y").date().isoformat()
                self.rows.append([day,*[float(x.replace(",","")) for x in self.cells[1:5]]])
        if tag=="table":
            self.header=False


def collect(instrument,start,stop):
    ticker=symbol(instrument)
    url=f"https://www.quiverquant.com/stock/{ticker}/historical-prices/"
    parser=Prices()
    with urlopen(url,timeout=20) as response:
        if response.url!=url:
            raise ValueError("行情地址发生变化")
        parser.feed(response.read(8*1024*1024).decode())
    if not re.match(re.escape(ticker)+r"\s+Historical",parser.title.strip()):
        raise ValueError("行情页面身份不符")
    data=dict(source=url,instrument=instrument,adjustment="close",
              rows=[row for row in parser.rows if start<=row[0]<stop])
    normalize(data,instrument)
    return verified(data,url)


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("instrument")
    parser.add_argument("start")
    parser.add_argument("stop")
    args=parser.parse_args()
    print(encode(collect(args.instrument,args.start,args.stop)).decode())
