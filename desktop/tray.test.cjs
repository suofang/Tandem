const { test } = require("node:test");
const assert = require("node:assert/strict");
const { queueSummary } = require("./tray.cjs");

test("tray reports live file and overall queue progress", () => {
  const summary = queueSummary([
    { state: "running", received: 30, total: 60, repo: "a/b", path: "model.bin" },
    { state: "queued", received: 0, total: 40, repo: "a/b", path: "config.json" },
    { state: "paused", received: 99, total: 100, repo: "c/d", path: "dataset.parquet" }
  ]);
  assert.equal(summary.progress, 30);
  assert.equal(summary.entries[0].status, 50);
  assert.equal(summary.paused, 1);
  assert.equal(summary.entries[0].state, "running");
});

test("unknown sizes keep the overall progress indeterminate", () => {
  const summary = queueSummary([{ state: "running", received: 1, total: null, repo: "a/b", path: "x" }]);
  assert.equal(summary.progress, null);
  assert.equal(summary.entries[0].status, null);
  assert.equal(queueSummary([]).active, 0);
});
