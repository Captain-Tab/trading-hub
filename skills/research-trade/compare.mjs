import {readFileSync} from "node:fs";
import {compare} from "../../service/lib/trading-analysis/opportunities.mjs";

const {history,symbol,decision,end,plans}=JSON.parse(readFileSync(0,"utf8"));
const results=compare({history,symbol,decision,end},plans);
console.log(JSON.stringify({symbol,decision,end,model:"15m-touch",results}));
