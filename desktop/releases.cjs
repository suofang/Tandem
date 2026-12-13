const projectUrl = "https://github.com/suofang/Tandem";

function versionParts(value) {
  const match = /^v?(\d+)\.(\d+)\.(\d+)$/.exec(value);
  if (!match) throw new Error("Invalid release version.");
  return match.slice(1).map(Number);
}

function releaseUpdate(current, release, platform, arch) {
  if (release.draft || release.prerelease) throw new Error("Expected a stable release.");
  const latest = versionParts(release.tag_name);
  const installed = versionParts(current);
  const differs = latest.findIndex((part, index) => part !== installed[index]);
  const available = differs >= 0 && latest[differs] > installed[differs];
  const version = latest.join(".");
  const tag = release.tag_name;
  const formats = {
    "darwin-arm64": "macos-arm64.pkg",
    "darwin-x64": "macos-x86_64.pkg",
    "linux-x64": "linux-amd64.deb",
    "linux-arm64": "linux-arm64.deb",
    "win32-x64": "windows-x64.exe",
  };
  const format = formats[`${platform}-${arch}`];
  const installer = format && `${projectUrl}/releases/download/${tag}/Tandem-${version}-${format}`;
  const url = installer && release.assets?.some((asset) => asset.browser_download_url === installer)
    ? installer : `${projectUrl}/releases/tag/${tag}`;
  return { available, version, url };
}

module.exports = { projectUrl, releaseUpdate };
