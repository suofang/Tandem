function buildFileTree(files) {
  const root = { children: new Map(), indices: [] };
  const byId = new Map();
  for (const [index, file] of files.entries()) {
    const segments = file.path.split("/");
    const name = segments.pop();
    let parent = root;
    let directory = "";
    for (const segment of segments) {
      directory += segment + "/";
      const key = "d:" + directory;
      if (!parent.children.has(key)) {
        const node = { name: segment, children: new Map(), indices: [], id: byId.size };
        parent.children.set(key, node);
        byId.set(node.id, node);
      }
      parent = parent.children.get(key);
      parent.indices.push(index);
    }
    const node = { id: byId.size, name, file, indices: [index] };
    parent.children.set("f:" + index, node);
    byId.set(node.id, node);
  }
  return { root, byId };
}

if (typeof module !== "undefined") module.exports = { buildFileTree };
