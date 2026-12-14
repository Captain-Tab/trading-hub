import { readFileSync } from "node:fs";
import { reserve } from "./budget.mjs";
import { POST_FIELDS } from "./client.mjs";
import { api, pagePath } from "./query.mjs";

function fetchPage(scope) {
  const { mode, id, handle, cursor } = scope;
  if (mode === "user") return api("/2/users/by/username/" + handle);
  if (mode === "ids") return api("/2/tweets/" + id + "?" + new URLSearchParams({"tweet.fields": POST_FIELDS}));
  return api(pagePath({...scope, from:Date.parse(scope.start), to:Date.parse(scope.end)}, cursor));
}

try {
  const input = JSON.parse(readFileSync(0, "utf8"));
  if (!["reserve", "fetch"].includes(input.action)) throw Error();
  const result = input.action === "reserve"
    ? reserve(input.previous, input.caps, input.price, input.posts)
    : fetchPage(input.scope);
  console.log(JSON.stringify(result));
} catch {
  process.exitCode = 1;
}
