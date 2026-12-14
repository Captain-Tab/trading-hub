// 对齐小数位后以整数比较，超时也不退回预留。
export function reserve(previous, caps, price, posts) {
  const values = [previous.usd, price, caps.usd].map(String);
  if (!values.every(value => /^\d+(\.\d+)?$/.test(value))) throw Error("费用格式无效");
  const scale = Math.max(...values.map(value => value.split(".")[1]?.length || 0));
  const [spent, cost, limit] = values.map(value => {
    const [whole, fraction = ""] = value.split(".");
    return BigInt(whole + fraction.padEnd(scale, "0"));
  });
  const count = previous.posts + posts;
  if (![previous.posts, posts, count, caps.posts].every(n => Number.isSafeInteger(n) && n >= 0)
      || spent + cost > limit || count > caps.posts) throw Error("费用或条数超限");
  const digits = String(spent + cost).padStart(scale + 1, "0");
  const usd = scale ? (digits.slice(0,-scale) + "." + digits.slice(-scale)).replace(/\.?0+$/, "") : digits;
  return {usd, posts:count};
}
