const { test } = require("node:test");
const assert = require("node:assert/strict");
const { releaseUpdate } = require("./releases.cjs");

test("latest stable releases select the official platform installer", () => {
  const download = "https://github.com/suofang/Tandem/releases/download/v0.10.1/Tandem-0.10.1-macos-arm64.pkg";
  const release = { tag_name: "v0.10.1", assets: [{ browser_download_url: download }] };
  const newer = releaseUpdate("0.9.9", release, "darwin", "arm64");
  assert.equal(newer.available, true);
  assert.equal(newer.url, download);
  assert.equal(releaseUpdate("0.10.1", release, "darwin", "arm64").available, false);
  assert.equal(releaseUpdate("0.11.0", release, "darwin", "arm64").available, false);
});

test("unsupported installers fall back to the release page and prereleases are ignored", () => {
  const release = {tag_name: "v1.0.0", assets: [{browser_download_url: "https://example.com/Tandem-1.0.0-linux-amd64.deb"}]};
  assert.equal(releaseUpdate("0.9.9", release, "linux", "x64").url,
    "https://github.com/suofang/Tandem/releases/tag/v1.0.0");
  assert.throws(() => releaseUpdate("0.9.9", { ...release, prerelease: true }, "linux", "x64"));
});
