/**
 * 产物验收用例：直接测编译后的 dist/tetris.js，而不是回头测 TypeScript 源。
 * 由 NLZ 展开生成（模板锁 {{模板锁}}）；改模板或说明书后重新展开，不要手改。
 */

import { test } from "node:test";
import assert from "node:assert/strict";

import {
  BOARD_W,
  BOARD_H,
  START_LEVEL,
  BASE_INTERVAL_MS,
  SPEEDUP_MS,
  MIN_INTERVAL_MS,
  SCORE_PER_LINE,
  LINES_PER_LEVEL,
  PIECE_KINDS,
  emptyBoard,
  spawnPiece,
  rotatedCells,
  dropDistance,
  lockPiece,
  clearLines,
  scoreFor,
  levelFor,
  intervalFor,
  isGameOver,
  Game,
} from "../dist/tetris.js";

const key = (cell) => `${cell.x},${cell.y}`;
const keySet = (cells) => cells.map(key).sort();

test("旋转占格：7 种方块各 4 格，旋转在方框内改变占格", () => {
  for (const kind of PIECE_KINDS) {
    for (let rot = 0; rot < 4; rot += 1) {
      const cells = rotatedCells(kind, rot);
      assert.equal(cells.length, 4, `${kind} 旋转 ${rot} 应有 4 格`);
      assert.equal(new Set(cells.map(key)).size, 4, `${kind} 旋转 ${rot} 的 4 格不能重叠`);
      for (const cell of cells) {
        assert.ok(cell.x >= 0 && cell.x < 4 && cell.y >= 0 && cell.y < 4, `${kind} 旋转 ${rot} 越出方框`);
      }
    }
    assert.deepEqual(keySet(rotatedCells(kind, 4)), keySet(rotatedCells(kind, 0)), `${kind} 转 4 次应回原位`);
  }

  assert.deepEqual(keySet(rotatedCells("T", 0)), ["0,1", "1,0", "1,1", "2,1"]);
  assert.deepEqual(keySet(rotatedCells("T", 1)), ["1,0", "1,1", "1,2", "2,1"]);
  assert.notDeepEqual(keySet(rotatedCells("T", 0)), keySet(rotatedCells("T", 1)));
});

test("消行加分：满行被消掉，得分按行数与当前等级放大", () => {
  const board = emptyBoard();
  const bottom = BOARD_H - 1;
  for (let x = 0; x < BOARD_W; x += 1) {
    board[bottom][x] = 7;
  }
  const result = clearLines(board);
  assert.equal(result.cleared, 1);
  assert.equal(result.board.length, BOARD_H);
  assert.ok(result.board[bottom].every((value) => value === 0), "消行后底部整行应为空");
  assert.ok(board[bottom].every((value) => value !== 0), "纯函数不能改原棋盘");

  const untouched = clearLines(emptyBoard());
  assert.equal(untouched.cleared, 0);
  assert.equal(untouched.board.length, BOARD_H);

  assert.equal(scoreFor(1, 1), SCORE_PER_LINE);
  assert.equal(scoreFor(4, 1), SCORE_PER_LINE * 8);
  assert.equal(scoreFor(2, 3), SCORE_PER_LINE * 3 * 3);
});

test("等级间隔：每 LINES_PER_LEVEL 行升一级，下落间隔递减且有下限", () => {
  assert.equal(levelFor(0), START_LEVEL);
  assert.equal(levelFor(LINES_PER_LEVEL), START_LEVEL + 1);
  assert.equal(levelFor(LINES_PER_LEVEL * 3 + LINES_PER_LEVEL - 1), START_LEVEL + 3);

  assert.equal(intervalFor(START_LEVEL), BASE_INTERVAL_MS);
  assert.equal(intervalFor(START_LEVEL + 1), BASE_INTERVAL_MS - SPEEDUP_MS);
  assert.ok(intervalFor(START_LEVEL + 2) < intervalFor(START_LEVEL + 1));
  assert.equal(intervalFor(9999), MIN_INTERVAL_MS);
});

test("顶行结束：出生位置被占住就是 game over", () => {
  const empty = emptyBoard();
  for (const kind of PIECE_KINDS) {
    assert.equal(isGameOver(empty, kind), false, `${kind} 在空棋盘不该结束`);
  }

  const topTwo = emptyBoard();
  for (let y = 0; y < 2; y += 1) {
    for (let x = 0; x < BOARD_W; x += 1) {
      topTwo[y][x] = 1;
    }
  }
  assert.equal(isGameOver(topTwo, "T"), true);
});

test("直落与锁定：Gravity 落到堆顶，Game 锁定方块并给出下一个", () => {
  const board = emptyBoard();
  const piece = spawnPiece("T");
  const distance = dropDistance(board, piece);
  assert.equal(distance, BOARD_H - 2, "T 占两行，应落到倒数第二行");
  const landed = { ...piece, y: distance };
  const locked = lockPiece(board, landed);
  assert.equal(locked.flat().filter((value) => value !== 0).length, 4);
  assert.equal(board.flat().filter((value) => value !== 0).length, 0, "纯函数不能改原棋盘");

  let seed = 0;
  const game = new Game(() => {
    seed = (seed + 0.37) % 1;
    return seed;
  });
  game.hardDrop();
  assert.equal(game.board.flat().filter((value) => value !== 0).length, 4);
  assert.equal(game.over, false);
  assert.equal(game.lines, 0);
  assert.ok(PIECE_KINDS.includes(game.nextKind), "nextKind 必须是 7 种方块之一");
});
