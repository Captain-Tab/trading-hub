import { createHash } from "node:crypto";

const LONG_TEXT_CHECK = 270;
const validId = value => typeof value === "string" && /^\d{1,20}$/.test(value);
const idOrNull = value => validId(value) ? value : null;

function hash(record) {
  const sorted = JSON.stringify(record, (_, value) => {
    if (!value || typeof value !== "object" || Array.isArray(value)) return value;
    return Object.fromEntries(Object.keys(value).sort().map(key => [key, value[key]]));
  });
  return createHash("sha256").update(sorted).digest("hex");
}

function body(post, official) {
  const article = post.article;
  if (!article) return post.note_tweet?.text || post.text;
  const blocks = article.content?.blocks;
  if (Array.isArray(blocks) && blocks.length && validId(article.id) &&
      blocks.every(block => typeof block?.text === "string")) {
    return blocks.map(block => block.text).join("\n");
  }
  return official ? article.plain_text : null;
}

export function observation(source, input) {
  const vx = source === "vx";
  const official = source === "x-api";
  const postId = vx ? input.tweetID : input.id;
  if (!validId(postId) || input.author?.protected) throw Error("invalid_post");
  // 只保留引用关系，避免将未授权的另一篇全文装入当前原件。
  const post = input.quote ? { ...input, quote: { id: idOrNull(input.quote.id) } } : input;
  const stamp = vx ? post.date_epoch : post.created_timestamp;
  if (!official && (!Number.isSafeInteger(stamp) || stamp <= 0)) throw Error("invalid_time");
  if (official && !/^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(\.\d{1,6})?Z$/.test(post.created_at)) {
    throw Error("invalid_time");
  }
  const published = new Date(official ? post.created_at : stamp * 1000).toISOString();
  const text = body(post, official);
  const authorId = idOrNull(official ? post.author_id : post.author?.id);
  const reference = type => post.referenced_tweets?.find(ref => ref.type === type)?.id;
  let quality = "full";
  if (!authorId) quality = "unverified";
  else if (typeof text !== "string" || !text.trim()) quality = "missing_full_text";
  else if (!official && !post.article && !post.is_note_tweet && [...text].length >= LONG_TEXT_CHECK) {
    quality = "unconfirmed";
  }
  return {
    postId, authorId, published, source, post, quality, text: typeof text === "string" ? text : null,
    precision: official ? "exact" : "second", rawHash: hash(post),
    handle: (vx ? post.user_screen_name : post.author?.screen_name) ?? null,
    articleId: idOrNull(post.article?.id), quote: idOrNull(post.quote?.id ?? reference("quoted")),
    parent: idOrNull(post.replying_to?.status ?? post.replying_to_status ?? post.replyingToID ?? reference("replied_to")),
  };
}

function compatible(a, b) {
  const width = a.precision === "second" || b.precision === "second" ? 19 : 24;
  return a.postId === b.postId && a.authorId === b.authorId &&
    a.published.slice(0, width) === b.published.slice(0, width);
}

export function choose(rows) {
  const first = rows.find(row => row.authorId) ?? rows[0];
  const valid = rows.filter(row => row.authorId && compatible(first, row));
  const articles = valid.filter(row => row.articleId || row.post.article);
  const group = articles.length ? articles : valid;
  const chosen = group.find(row => row.quality === "full") ?? group[0] ?? first;
  const statuses = rows.map(row => {
    if (!row.authorId) return "unverified";
    if (!valid.includes(row)) return "identity_mismatch";
    if (!group.includes(row)) return "missing_full_text";
    if (row.articleId && chosen.articleId && row.articleId !== chosen.articleId) return "conflict";
    if (!row.text || !chosen.text || row.text === chosen.text) return row.quality;
    if (row.quality === "unconfirmed" && chosen.quality === "full" && chosen.text.startsWith(row.text)) {
      return "truncated";
    }
    return "conflict";
  });
  const quality = statuses.includes("conflict") ? "conflict" : chosen.quality;
  const fields = rows.map((row, i) => ({
    source: row.source, rawHash: row.rawHash, selected: chosen === row && quality === "full",
    status: row === chosen ? quality : statuses[i],
    paths: ["authorId", "published", "text", "parent", "quote", "articleId"],
  }));
  const { postId, authorId, published, parent, quote, articleId } = chosen;
  return { ...chosen, post: { postId, authorId, published, parent, quote, articleId },
    quality, fields, text: quality === "full" ? chosen.text : null,
    url: "https://x.com/i/status/" + postId, media: chosen.post.media ?? [], errors: [] };
}

export function chain(rows, key) {
  const byId = new Map(rows.map(row => [row.postId, row]));
  if (!byId.has(key)) return { items: [], gaps: ["missing_post"] };
  const seen = new Set([key]);
  const ancestors = [byId.get(key)];
  const gaps = [];
  while (ancestors.at(-1).parent) {
    const parent = ancestors.at(-1).parent;
    if (seen.has(parent) || !byId.has(parent)) {
      gaps.push(seen.has(parent) ? "cycle" : "missing_parent");
      break;
    }
    seen.add(parent);
    ancestors.push(byId.get(parent));
  }
  const children = new Map();
  for (const row of byId.values()) {
    children.set(row.parent, [...(children.get(row.parent) ?? []), row]);
  }
  const items = ancestors.reverse();
  for (const item of items) {
    const replies = children.get(item.postId) ?? [];
    if (replies.length > 1) gaps.push("branch");
    for (const row of replies) {
      if (seen.has(row.postId)) continue;
      seen.add(row.postId);
      items.push(row);
    }
  }
  return { items, gaps };
}
