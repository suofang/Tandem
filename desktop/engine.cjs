const { spawn } = require("node:child_process");
const { createInterface } = require("node:readline");

class Engine {
  constructor(command, args, cwd) {
    this.command = command;
    this.args = args;
    this.cwd = cwd;
    this.pending = new Map();
    this.counter = 0;
  }

  start() {
    const child = spawn(this.command, [...this.args, "_desktop_api"], {
      cwd: this.cwd, stdio: ["pipe", "pipe", "inherit"], windowsHide: true
    });
    this.child = child;
    const finish = (error) => {
      if (this.child !== child) return;
      this.child = null;
      for (const resolve of this.pending.values()) resolve({ error: error.message });
      this.pending.clear();
    };
    child.once("error", finish);
    child.once("exit", () => finish(new Error("下载服务已退出，请重试。")));
    child.stdin.on("error", finish);
    createInterface({ input: child.stdout }).on("line", (line) => {
      let answer;
      try {
        answer = JSON.parse(line);
      } catch {
        return;
      }
      const resolve = this.pending.get(answer.id);
      this.pending.delete(answer.id);
      resolve?.(answer);
    });
  }

  request(method, params = {}) {
    if (!this.child) this.start();
    const id = ++this.counter;
    return new Promise((resolve) => {
      this.pending.set(id, resolve);
      this.child.stdin.write(JSON.stringify({ id, method, params }) + "\n");
    });
  }

  close() {
    this.child?.stdin.end();
    this.child?.kill();
  }
}

module.exports = { Engine };
