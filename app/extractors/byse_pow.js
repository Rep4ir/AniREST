// Reto proof-of-work de Byse, portado de su bundle `pow-*.js`.
//
// Entrada por stdin: {"nonce": "...", "difficulty": 16, "budgetMs": 18000}
// Salida por stdout: el contador que resuelve el reto. Código 2 si se agota el
// presupuesto. El algoritmo no es SHA-256: es un hash propio de 512 rondas, así
// que hay que replicarlo tal cual.

const { readFileSync } = require("node:fs");

const BLOCK = 512;
const MASK = BLOCK - 1;
const ROUNDS = 2;
const C1 = 2654435761;
const C2 = 2246822519;

function rotl(x, n) {
  return ((x << n) | (x >>> (32 - n))) >>> 0;
}

function mul(a, b) {
  return Math.imul(a, b) >>> 0;
}

function mix(s) {
  s[0] = (s[0] + s[1]) >>> 0;
  s[3] = rotl(s[3] ^ s[0], 16);
  s[2] = (s[2] + s[3]) >>> 0;
  s[1] = rotl(s[1] ^ s[2], 12);
  s[0] = (s[0] + s[1]) >>> 0;
  s[3] = rotl(s[3] ^ s[0], 8);
  s[2] = (s[2] + s[3]) >>> 0;
  s[1] = rotl(s[1] ^ s[2], 7);
}

function digest(bytes) {
  const state = new Uint32Array([1779033703, 3144134277, 1013904242, 2773480762]);
  for (let i = 0; i < bytes.length; i++) {
    state[0] = (state[0] + bytes[i]) >>> 0;
    state[0] = rotl(state[0], 7);
    mix(state);
  }
  for (let i = 0; i < 8; i++) mix(state);
  const table = new Uint32Array(BLOCK);
  for (let i = 0; i < BLOCK; i++) {
    mix(state);
    table[i] = (state[0] ^ state[2]) >>> 0;
  }
  for (let round = 0; round < ROUNDS; round++) {
    for (let i = 0; i < BLOCK; i++) {
      let value = (table[i] + table[table[i] & MASK]) >>> 0;
      value = rotl(value, 13);
      value = (value ^ mul(table[(i + 1) & MASK], C1)) >>> 0;
      table[i] = value;
      state[0] = (state[0] ^ value) >>> 0;
      mix(state);
    }
  }
  const words = new Uint32Array(8);
  const width = BLOCK / 8;
  for (let i = 0; i < 8; i++) {
    mix(state);
    let acc = state[0];
    const base = i * width;
    for (let j = 0; j < width; j++) {
      const value = table[base + j];
      acc = (acc + value) >>> 0;
      acc = rotl(acc, 5);
      acc = (acc ^ mul(value, C2)) >>> 0;
    }
    words[i] = (acc ^ state[2]) >>> 0;
  }
  return words;
}

function zeroBits(words) {
  let total = 0;
  for (let i = 0; i < words.length; i++) {
    if (words[i] === 0) {
      total += 32;
      continue;
    }
    return total + Math.clz32(words[i]);
  }
  return total;
}

function bytesOf(text) {
  const out = new Uint8Array(text.length);
  for (let i = 0; i < text.length; i++) out[i] = text.charCodeAt(i) & 255;
  return out;
}

function solve(nonce, difficulty, budgetMs) {
  const deadline = Date.now() + budgetMs;
  const prefix = nonce + ":";
  let counter = 0;
  for (;;) {
    for (let i = 0; i < BLOCK; i++) {
      if (zeroBits(digest(bytesOf(prefix + counter))) >= difficulty) {
        return String(counter);
      }
      counter += 1;
    }
    if (Date.now() > deadline) return null;
  }
}

const { nonce, difficulty, budgetMs } = JSON.parse(readFileSync(0, "utf8"));
const solution = solve(String(nonce), Number(difficulty), Number(budgetMs));
if (solution === null) {
  process.exitCode = 2;
} else {
  process.stdout.write(solution);
}
