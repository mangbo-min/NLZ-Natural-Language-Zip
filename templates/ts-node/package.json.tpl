{
  "name": "{{包}}",
  "version": "0.1.0",
  "private": true,
  "description": "由 NLZ 展开生成（模板锁 {{模板锁}}）：TypeScript + Node 24，零第三方依赖。",
  "type": "module",
  "engines": {
    "node": ">=24"
  },
  "scripts": {
    "typecheck": "tsc --noEmit --strict -p tsconfig.json",
    "build": "tsc --outDir dist -p tsconfig.json",
    "start": "node dist/server.js",
    "test": "node --test tests/api.test.mjs"
  }
}
