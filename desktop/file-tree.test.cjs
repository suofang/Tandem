const { test } = require("node:test");
const assert = require("node:assert/strict");
const { buildFileTree } = require("./ui/file-tree.js");

test("directory selections include original indices of all descendants", () => {
  const { root, byId } = buildFileTree([
    { path: "models/part-a.safetensors" }, { path: "README.md" },
    { path: "models/auxiliary/config.json" }, { path: "configs/config.json" }
  ]);
  const models = root.children.get("d:models/");
  assert.deepEqual(models.indices, [0, 2]);
  const child = models.children.get("d:models/auxiliary/");
  assert.deepEqual(child.indices, [2]);
  assert.equal(byId.get(child.id), child);
  assert.equal(root.children.get("f:1").name, "README.md");
});
