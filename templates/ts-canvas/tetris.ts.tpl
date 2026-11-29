/**
 * {{包}}：俄罗斯方块核心逻辑（模板锁 {{模板锁}}）。
 *
 * 由 NLZ 说明书展开生成，不要手改 —— 改说明书或模板后重新展开。
 * 这里只有纯逻辑与一个与 DOM 无关的 Game 状态机；渲染在 index.html。
 */

export const BOARD_W = {{board.w}};
export const BOARD_H = {{board.h}};
export const START_LEVEL = {{起始等级}};
export const BASE_INTERVAL_MS = {{起始间隔}};
export const SPEEDUP_MS = {{每级缩短}};
export const MIN_INTERVAL_MS = {{最低间隔}};
export const SCORE_PER_LINE = {{每行得分}};
export const LINES_PER_LEVEL = {{等级行数}};

export type PieceKind = "I" | "O" | "T" | "S" | "Z" | "J" | "L";

export const PIECE_KINDS: readonly PieceKind[] = ["I", "O", "T", "S", "Z", "J", "L"];

export const PIECE_COLORS: Record<PieceKind, string> = {
  I: "#4dd0e1",
  O: "#ffd54f",
  T: "#ba68c8",
  S: "#81c784",
  Z: "#e57373",
  J: "#7986cb",
  L: "#ffb74d",
};

/** 棋盘格子的值：0 = 空，1..7 对应 PIECE_KINDS 的顺序。 */
export const PIECE_COLOR_INDEX: Record<PieceKind, number> = {
  I: 1,
  O: 2,
  T: 3,
  S: 4,
  Z: 5,
  J: 6,
  L: 7,
};

export interface Point {
  readonly x: number;
  readonly y: number;
}

export interface Piece {
  readonly kind: PieceKind;
  readonly rot: number;
  readonly x: number;
  readonly y: number;
}

export type Board = number[][];

export interface ClearResult {
  readonly board: Board;
  readonly cleared: number;
}

interface ShapeDef {
  readonly size: number;
  readonly cells: readonly Point[];
}

// 每个方块在一个 size×size 的方框里定义 0 号旋转态；旋转 = 在方框内转 90°。
const SHAPES: Record<PieceKind, ShapeDef> = {
  I: {
    size: 4,
    cells: [
      { x: 0, y: 1 },
      { x: 1, y: 1 },
      { x: 2, y: 1 },
      { x: 3, y: 1 },
    ],
  },
  O: {
    size: 2,
    cells: [
      { x: 0, y: 0 },
      { x: 1, y: 0 },
      { x: 0, y: 1 },
      { x: 1, y: 1 },
    ],
  },
  T: {
    size: 3,
    cells: [
      { x: 1, y: 0 },
      { x: 0, y: 1 },
      { x: 1, y: 1 },
      { x: 2, y: 1 },
    ],
  },
  S: {
    size: 3,
    cells: [
      { x: 1, y: 0 },
      { x: 2, y: 0 },
      { x: 0, y: 1 },
      { x: 1, y: 1 },
    ],
  },
  Z: {
    size: 3,
    cells: [
      { x: 0, y: 0 },
      { x: 1, y: 0 },
      { x: 1, y: 1 },
      { x: 2, y: 1 },
    ],
  },
  J: {
    size: 3,
    cells: [
      { x: 0, y: 0 },
      { x: 0, y: 1 },
      { x: 1, y: 1 },
      { x: 2, y: 1 },
    ],
  },
  L: {
    size: 3,
    cells: [
      { x: 2, y: 0 },
      { x: 0, y: 1 },
      { x: 1, y: 1 },
      { x: 2, y: 1 },
    ],
  },
};

function normalizeRot(rot: number): number {
  return ((Math.floor(rot) % 4) + 4) % 4;
}

/** 方块在自身方框内的占格（纯函数，不改入参）。 */
export function rotatedCells(kind: PieceKind, rot: number): Point[] {
  const shape = SHAPES[kind];
  const turns = normalizeRot(rot);
  let cells: Point[] = shape.cells.map((cell) => ({ x: cell.x, y: cell.y }));
  for (let turn = 0; turn < turns; turn += 1) {
    cells = cells.map((cell) => ({ x: shape.size - 1 - cell.y, y: cell.x }));
  }
  return cells;
}

/** 方块落在棋盘坐标系里的绝对占格。 */
export function pieceCells(piece: Piece): Point[] {
  return rotatedCells(piece.kind, piece.rot).map((cell) => ({
    x: piece.x + cell.x,
    y: piece.y + cell.y,
  }));
}

export function emptyBoard(width: number = BOARD_W, height: number = BOARD_H): Board {
  return Array.from({ length: height }, () => Array<number>(width).fill(0));
}

export function collides(board: Board, piece: Piece): boolean {
  const height = board.length;
  const width = height > 0 ? board[0].length : 0;
  for (const cell of pieceCells(piece)) {
    if (cell.x < 0 || cell.x >= width || cell.y < 0 || cell.y >= height) return true;
    if (board[cell.y][cell.x] !== 0) return true;
  }
  return false;
}

/** 新方块出生：方框水平居中，顶在棋盘第 0 行。 */
export function spawnPiece(kind: PieceKind, width: number = BOARD_W, rot = 0): Piece {
  const shape = SHAPES[kind];
  return {
    kind,
    rot: normalizeRot(rot),
    x: Math.floor((width - shape.size) / 2),
    y: 0,
  };
}

/** 能移动就返回新 Piece，撞了返回 null（不修改入参）。 */
export function tryMove(board: Board, piece: Piece, dx: number, dy: number): Piece | null {
  const candidate: Piece = { ...piece, x: piece.x + dx, y: piece.y + dy };
  return collides(board, candidate) ? null : candidate;
}

// 贴墙旋转的简单踢墙：先原地试，再左右各挪 1/2 格。
const KICKS: readonly number[] = [0, -1, 1, -2, 2];

export function tryRotate(board: Board, piece: Piece, direction: number = 1): Piece | null {
  const rot = normalizeRot(piece.rot + (direction >= 0 ? 1 : -1));
  for (const dx of KICKS) {
    const candidate: Piece = { ...piece, rot, x: piece.x + dx };
    if (!collides(board, candidate)) return candidate;
  }
  return null;
}

/** 当前方块还能垂直下落几格。 */
export function dropDistance(board: Board, piece: Piece): number {
  let distance = 0;
  for (;;) {
    const candidate: Piece = { ...piece, y: piece.y + distance + 1 };
    if (collides(board, candidate)) return distance;
    distance += 1;
  }
}

/** 落点预览（幽灵方块）。 */
export function ghostPiece(board: Board, piece: Piece): Piece {
  return { ...piece, y: piece.y + dropDistance(board, piece) };
}

/** 把方块钉进棋盘，返回新棋盘（纯函数）。 */
export function lockPiece(board: Board, piece: Piece): Board {
  const next = board.map((row) => row.slice());
  const width = board.length > 0 ? board[0].length : 0;
  for (const cell of pieceCells(piece)) {
    if (cell.y >= 0 && cell.y < next.length && cell.x >= 0 && cell.x < width) {
      next[cell.y][cell.x] = PIECE_COLOR_INDEX[piece.kind];
    }
  }
  return next;
}

/** 消掉填满的行，返回新棋盘与消行数（纯函数）。 */
export function clearLines(board: Board): ClearResult {
  const width = board.length > 0 ? board[0].length : 0;
  const kept = board.filter((row) => row.some((cell) => cell === 0));
  const cleared = board.length - kept.length;
  if (cleared === 0) return { board, cleared: 0 };
  const fresh = Array.from({ length: cleared }, () => Array<number>(width).fill(0));
  return { board: [...fresh, ...kept], cleared };
}

// 一次消 1/2/3/4 行的倍率（经典 100/300/500/800）。
const LINE_MULTIPLIER: readonly number[] = [0, 1, 3, 5, 8];

export function scoreFor(cleared: number, level: number): number {
  const lines = Math.min(Math.max(0, Math.floor(cleared)), 4);
  const stages = Math.max(1, Math.floor(level));
  return SCORE_PER_LINE * stages * LINE_MULTIPLIER[lines];
}

export function levelFor(totalLines: number, startLevel: number = START_LEVEL): number {
  const lines = Math.max(0, Math.floor(totalLines));
  return Math.max(1, Math.floor(startLevel)) + Math.floor(lines / Math.max(1, LINES_PER_LEVEL));
}

export function intervalFor(level: number, baseMs: number = BASE_INTERVAL_MS): number {
  const steps = Math.max(0, Math.floor(level) - Math.max(1, START_LEVEL));
  return Math.max(MIN_INTERVAL_MS, baseMs - steps * SPEEDUP_MS);
}

/** 出生位置已被占住 = 顶行溢出，游戏结束。 */
export function isGameOver(board: Board, kind: PieceKind, width: number = BOARD_W): boolean {
  return collides(board, spawnPiece(kind, width));
}

function shuffle<T>(items: readonly T[], rng: () => number): T[] {
  const copy = items.slice();
  for (let index = copy.length - 1; index > 0; index -= 1) {
    const pick = Math.floor(rng() * (index + 1));
    const held = copy[index];
    copy[index] = copy[pick];
    copy[pick] = held;
  }
  return copy;
}

/** 7-bag：每 7 个方块里每种恰好一次，避免长时间不出某一种。 */
export class PieceBag {
  private remaining: PieceKind[];
  private readonly rng: () => number;

  constructor(rng: () => number = Math.random) {
    this.rng = rng;
    this.remaining = [];
  }

  next(): PieceKind {
    if (this.remaining.length === 0) {
      this.remaining = shuffle(PIECE_KINDS, this.rng);
    }
    const kind = this.remaining.pop();
    if (kind === undefined) throw new Error("方块袋子意外为空");
    return kind;
  }
}

/** 一局游戏的状态机；不碰 DOM，可以用固定 rng 复现。 */
export class Game {
  board: Board;
  piece: Piece;
  nextKind: PieceKind;
  score: number;
  lines: number;
  level: number;
  over: boolean;
  private readonly bag: PieceBag;

  constructor(rng: () => number = Math.random) {
    this.bag = new PieceBag(rng);
    this.board = emptyBoard();
    this.piece = spawnPiece(this.bag.next());
    this.nextKind = this.bag.next();
    this.score = 0;
    this.lines = 0;
    this.level = START_LEVEL;
    this.over = collides(this.board, this.piece);
  }

  move(dx: number): boolean {
    if (this.over) return false;
    const moved = tryMove(this.board, this.piece, dx, 0);
    if (moved === null) return false;
    this.piece = moved;
    return true;
  }

  rotate(direction: number = 1): boolean {
    if (this.over) return false;
    const rotated = tryRotate(this.board, this.piece, direction);
    if (rotated === null) return false;
    this.piece = rotated;
    return true;
  }

  /** 重力一步：能下落就下落，落不动就锁定并出下一个。 */
  tick(): void {
    if (this.over) return;
    const moved = tryMove(this.board, this.piece, 0, 1);
    if (moved === null) {
      this.settle();
      return;
    }
    this.piece = moved;
  }

  /** 直落到底并锁定，返回下落格数。 */
  hardDrop(): number {
    if (this.over) return 0;
    const distance = dropDistance(this.board, this.piece);
    this.piece = { ...this.piece, y: this.piece.y + distance };
    this.settle();
    return distance;
  }

  nextInterval(): number {
    return intervalFor(this.level);
  }

  private settle(): void {
    this.board = lockPiece(this.board, this.piece);
    const result = clearLines(this.board);
    this.board = result.board;
    if (result.cleared > 0) {
      this.lines += result.cleared;
      this.score += scoreFor(result.cleared, this.level);
      this.level = levelFor(this.lines);
    }
    this.piece = spawnPiece(this.nextKind);
    this.nextKind = this.bag.next();
    this.over = collides(this.board, this.piece);
  }
}
