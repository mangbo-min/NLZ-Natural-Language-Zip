// {{包}}：应用入口。由 NLZ 展开生成（模板锁 {{模板锁}}），不要手改。
//
// 只做装配：createServer 挂上 routes.handle；start(port) 返回 { server, port, url }，
// 测试用它起临时端口（start(0)），命令行直接 `node src/server.mjs` 也能跑。

import { createServer } from "node:http";
import { pathToFileURL } from "node:url";

import { handle } from "./routes.mjs";

export function createApp() {
  return createServer((req, res) => {
    handle(req, res).catch((error) => {
      console.error(error);
      if (!res.headersSent) res.writeHead(500, { "content-type": "application/json; charset=utf-8" });
      if (!res.writableEnded) res.end(JSON.stringify({ detail: "服务器内部错误" }));
    });
  });
}

export function start(port = Number(process.env.PORT) || 3000, host = process.env.HOST || "127.0.0.1") {
  const server = createApp();
  return new Promise((resolve, reject) => {
    server.once("error", reject);
    server.listen(port, host, () => {
      server.off("error", reject);
      const address = server.address();
      resolve({ server, port: address.port, url: `http://${host}:${address.port}` });
    });
  });
}

// 只在本文件被 `node src/server.mjs` 直接执行时起服务；被 import 时保持安静。
if (process.argv[1] && import.meta.url === pathToFileURL(process.argv[1]).href) {
  start()
    .then(({ url }) => {
      console.log(`{{包}} listening on ${url}（NLZ_DB=${process.env.NLZ_DB || "nlz.db"}）`);
    })
    .catch((error) => {
      console.error(error);
      process.exitCode = 1;
    });
}
