<!doctype html>
<!-- 由 NLZ 展开生成（模板锁 {{模板锁}}） -->
<html lang="zh">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1" />
  <title>{{包}} · 俄罗斯方块</title>
  <style>
    :root { color-scheme: dark; }
    * { box-sizing: border-box; }
    body {
      margin: 0;
      min-height: 100vh;
      display: grid;
      place-items: center;
      background: #0d1117;
      color: #e6edf3;
      font-family: "Segoe UI", system-ui, -apple-system, sans-serif;
    }
    main { display: flex; gap: 24px; align-items: flex-start; padding: 24px; }
    .panel { display: flex; flex-direction: column; gap: 12px; }
    h1 { margin: 0; font-size: 20px; letter-spacing: 0.08em; }
    .hud { display: flex; gap: 16px; font-size: 14px; color: #8b949e; }
    .hud b { color: #e6edf3; font-variant-numeric: tabular-nums; }
    canvas { display: block; border: 1px solid #30363d; border-radius: 8px; background: #010409; }
    .hint { margin: 0; font-size: 12px; line-height: 1.7; color: #8b949e; }
    #status { margin: 0; min-height: 1.5em; font-size: 14px; color: #f0b72f; }
  </style>
</head>
<body>
  <main>
    <section class="panel">
      <h1>{{包}}</h1>
      <div class="hud">
        <span>分数 <b id="score">0</b></span>
        <span>消行 <b id="lines">0</b></span>
        <span>等级 <b id="level">1</b></span>
      </div>
      <canvas id="board" aria-label="俄罗斯方块棋盘"></canvas>
      <p class="hint">← → 移动　↑ 旋转　↓ 软降　空格 直落　P 暂停　R 重开</p>
      <p id="status">按 ← → 开始</p>
    </section>
    <section class="panel">
      <span class="hint">下一个</span>
      <canvas id="next" width="120" height="120" aria-label="下一个方块"></canvas>
    </section>
  </main>
  <script type="module">
    // 用本地静态服务器打开（file:// 会拦截 type=module 的跨文件 import）：
    //   python -m http.server 8000
    import {
      BOARD_W,
      BOARD_H,
      PIECE_COLORS,
      PIECE_KINDS,
      Game,
      ghostPiece,
      pieceCells,
      rotatedCells,
    } from "./dist/tetris.js";

    const CELL = 30;
    const PREVIEW_CELL = 20;
    const boardCanvas = document.getElementById("board");
    const nextCanvas = document.getElementById("next");
    const scoreEl = document.getElementById("score");
    const linesEl = document.getElementById("lines");
    const levelEl = document.getElementById("level");
    const statusEl = document.getElementById("status");
    if (boardCanvas === null || nextCanvas === null || scoreEl === null || linesEl === null || levelEl === null || statusEl === null) {
      throw new Error("页面缺少 canvas/HUD 节点");
    }
    const boardCtx = boardCanvas.getContext("2d");
    const nextCtx = nextCanvas.getContext("2d");
    if (boardCtx === null || nextCtx === null) throw new Error("浏览器不支持 2d canvas");

    boardCanvas.width = BOARD_W * CELL;
    boardCanvas.height = BOARD_H * CELL;

    const palette = [null].concat(PIECE_KINDS.map((kind) => PIECE_COLORS[kind]));

    let game = new Game();
    let paused = false;
    let started = false;
    let dropTimer = 0;
    let lastFrame = performance.now();

    function drawCells(target, cells, color) {
      target.fillStyle = color;
      for (const cell of cells) {
        if (cell.y < 0) continue;
        target.fillRect(cell.x * CELL + 1, cell.y * CELL + 1, CELL - 2, CELL - 2);
      }
    }

    function drawBoard() {
      boardCtx.fillStyle = "#010409";
      boardCtx.fillRect(0, 0, boardCanvas.width, boardCanvas.height);

      boardCtx.strokeStyle = "#161b22";
      boardCtx.lineWidth = 1;
      for (let x = 1; x < BOARD_W; x += 1) {
        boardCtx.beginPath();
        boardCtx.moveTo(x * CELL + 0.5, 0);
        boardCtx.lineTo(x * CELL + 0.5, boardCanvas.height);
        boardCtx.stroke();
      }
      for (let y = 1; y < BOARD_H; y += 1) {
        boardCtx.beginPath();
        boardCtx.moveTo(0, y * CELL + 0.5);
        boardCtx.lineTo(boardCanvas.width, y * CELL + 0.5);
        boardCtx.stroke();
      }

      if (!game.over) {
        drawCells(boardCtx, pieceCells(ghostPiece(game.board, game.piece)), "rgba(230,237,243,0.10)");
        drawCells(boardCtx, pieceCells(game.piece), PIECE_COLORS[game.piece.kind]);
      }

      game.board.forEach((row, y) => {
        row.forEach((value, x) => {
          if (value === 0) return;
          boardCtx.fillStyle = palette[value] || "#8b949e";
          boardCtx.fillRect(x * CELL + 1, y * CELL + 1, CELL - 2, CELL - 2);
        });
      });
    }

    function drawNext() {
      nextCtx.fillStyle = "#010409";
      nextCtx.fillRect(0, 0, nextCanvas.width, nextCanvas.height);
      const cells = rotatedCells(game.nextKind, 0);
      const xs = cells.map((cell) => cell.x);
      const ys = cells.map((cell) => cell.y);
      const minX = Math.min.apply(null, xs);
      const maxX = Math.max.apply(null, xs);
      const minY = Math.min.apply(null, ys);
      const maxY = Math.max.apply(null, ys);
      const offsetX = (nextCanvas.width - (maxX - minX + 1) * PREVIEW_CELL) / 2;
      const offsetY = (nextCanvas.height - (maxY - minY + 1) * PREVIEW_CELL) / 2;
      nextCtx.fillStyle = PIECE_COLORS[game.nextKind];
      for (const cell of cells) {
        nextCtx.fillRect(
          offsetX + (cell.x - minX) * PREVIEW_CELL + 1,
          offsetY + (cell.y - minY) * PREVIEW_CELL + 1,
          PREVIEW_CELL - 2,
          PREVIEW_CELL - 2
        );
      }
    }

    function updateStatus() {
      if (game.over) statusEl.textContent = "游戏结束 · 按 R 重开";
      else if (paused) statusEl.textContent = "已暂停 · 按 P 继续";
      else statusEl.textContent = started ? "　" : "按 ← → 开始";
    }

    function render() {
      drawBoard();
      drawNext();
      scoreEl.textContent = String(game.score);
      linesEl.textContent = String(game.lines);
      levelEl.textContent = String(game.level);
    }

    function frame(now) {
      const elapsed = Math.min(now - lastFrame, 250);
      lastFrame = now;
      if (started && !paused && !game.over) {
        dropTimer += elapsed;
        const interval = game.nextInterval();
        let guard = 0;
        while (dropTimer >= interval && !game.over && guard < 8) {
          dropTimer -= interval;
          game.tick();
          guard += 1;
        }
      }
      render();
      requestAnimationFrame(frame);
    }

    function onKeyDown(event) {
      if (["ArrowLeft", "ArrowRight", "ArrowUp", "ArrowDown", " "].includes(event.key)) {
        event.preventDefault();
      }
      if (event.key === "p" || event.key === "P") {
        if (!game.over) {
          paused = !paused;
          updateStatus();
        }
        return;
      }
      if (event.key === "r" || event.key === "R") {
        game = new Game();
        paused = false;
        started = true;
        dropTimer = 0;
        lastFrame = performance.now();
        updateStatus();
        return;
      }
      if (paused || game.over) return;
      if (event.key === "ArrowLeft") game.move(-1);
      else if (event.key === "ArrowRight") game.move(1);
      else if (event.key === "ArrowUp") game.rotate(1);
      else if (event.key === "ArrowDown") {
        game.tick();
        dropTimer = 0;
      } else if (event.key === " ") {
        game.hardDrop();
        dropTimer = 0;
      } else {
        return;
      }
      started = true;
      updateStatus();
    }

    document.addEventListener("keydown", onKeyDown);
    updateStatus();
    requestAnimationFrame(frame);
  </script>
</body>
</html>
