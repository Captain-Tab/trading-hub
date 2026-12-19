import { digest, marketKey, requireValue } from "./records.mjs";

const direction = position => position.startsWith("-") ? "short" : "long";
const location = ref => [ref.evidence[0].batch,ref.evidence[0].row].join("/");

export function actionKey(action) {
  const {tid,role,original,row} = action;
  return JSON.stringify([role,tid == null ? [original,row] : tid]);
}

function roles(action) {
  const {batch,row,digest:original} = action.evidence[0];
  const base = {...action,batch,row,original};
  if (action.type === "reverse") return [
    {...base,role:"close",direction:direction(action.before),after:"0",quantity:action.closed},
    {...base,role:"open",direction:direction(action.after),before:"0",quantity:action.opened},
  ];
  return [{...base,role:action.type,direction:direction(action.after==="0" ? action.before : action.after)}];
}

// 直接按公共回放给出的周期引用取动作。未归入周期的片段不跨缺口拼接。
export function marketCases({market,actions,cycles,gaps}) {
  const parts = actions.flatMap(roles);
  const lookup = new Map(parts.map(a=>[location(a)+a.direction,a]));
  const used = new Set();
  const cases = cycles.map(c=>{
    const selected = c.refs.map(ref=>lookup.get(location(ref)+c.direction));
    requireValue(selected.every(Boolean),"missing_action");
    selected.forEach(a=>used.add(a));
    return {market,direction:c.direction,status:"closed",actions:selected,gaps:c.reason ? [c.reason] : [],
      net:c.net,gross:c.gross,fees:c.fees,settlement:c.settlement};
  });
  const open = gaps.find(g=>g.reason==="open_end");
  let fragment;
  for (const a of parts) {
    if (used.has(a)) { fragment=null; continue; }
    if (!fragment || fragment.direction!==a.direction || fragment.actions.at(-1).after!==a.before ||
        gaps.some(g=>g.time>fragment.actions.at(-1).time && g.time<=a.time)) {
      fragment={market,direction:a.direction,status:"partial",actions:[],gaps:gaps.map(g=>g.reason),net:null};
      cases.push(fragment);
    }
    fragment.actions.push(a);
    if (open && location(open)===location(a) && a.after!=="0") fragment.status="open";
    if (a.after==="0") fragment=null;
  }
  return cases.map(c=>({...c,key:digest([marketKey(market),c.direction,c.actions.map(actionKey)])}));
}
