const activeStates = new Set(["queued", "running", "pausing"]);

function percent(received, total) {
  return total > 0 ? Math.round(Math.min(100, 100 * received / total)) : null;
}

function queueSummary(queue) {
  const active = queue.filter((row) => activeStates.has(row.state));
  // Aggregate only when each active file's total is known.
  const total = active.every((row) => row.total > 0) ? active.reduce((sum, row) => sum + row.total, 0) : 0;
  const complete = active.reduce((sum, row) => sum + row.received, 0);
  const progress = percent(complete, total);
  return {
    active: active.length + queue.filter((row) => row.state === "deleting").length,
    paused: queue.filter((row) => row.state === "paused").length,
    progress,
    entries: queue.slice(0, 8).map((row) => ({
      name: `${row.repo} / ${row.path}`.replace(/[\r\n\t]/g, " "),
      status: percent(row.received, row.total),
      state: row.state,
    })),
    more: Math.max(0, queue.length - 8)
  };
}

module.exports = { queueSummary, percent };
