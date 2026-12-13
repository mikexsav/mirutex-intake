const test = require("node:test");
const assert = require("node:assert/strict");
const extract = require("../../integrations/chrome/response.js");
const row = {field:"detail", source:"drawing", value:"Вал 1", reference:'графа “А” } ] "Б" \\'};
const raw = JSON.stringify({evidence:[row]});
test("quotes and brackets in location survive", () => assert.equal(extract("Ответ\n"+raw+"\nКонец"), raw));
test("top-level list", () => assert.equal(extract(JSON.stringify([row])), raw));
test("prompt followed by report", () => assert.equal(extract('{"evidence":[...]}\n'+raw),raw));
test("truncated report", () => assert.equal(extract(raw.slice(0,-1)), null));
test("empty list", () => assert.equal(extract('{"evidence":[]}'), null));
test("server sees duplicate keys", () => {
  const data = raw.replace('"detail"', '"detail","field":"execution"');
  assert.equal(extract(data),data);
});
test("oversized response", () => assert.throws(()=>extract('{"evidence":['+" ".repeat(240000)+"]}")));
