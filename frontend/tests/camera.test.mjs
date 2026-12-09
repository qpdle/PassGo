import assert from "node:assert/strict";
import test from "node:test";
import { CameraSession } from "../src/cameraSession.ts";

test("Ручная проверка блокирует новые кадры до следующего билета", async () => {
  const f = fixture();
  await f.session.start();
  await f.session.pause();
  f.frame("unexpected");
  assert.deepEqual(f.codes, []);
  await f.session.resume();
  f.frame("next");
  assert.deepEqual(f.codes, ["next"]);
  await f.session.dispose();
});

function fixture(start = async () => {}) {
  const calls = [];
  let read;
  const driver = {
    async start(callback) {
      calls.push("start");
      read = callback;
      await start();
    },
    pause() {
      calls.push("pause");
    },
    resume() {
      calls.push("resume");
    },
    async stop() {
      calls.push("stop");
    },
    clear() {
      calls.push("clear");
    },
  };
  const codes = [];
  const session = new CameraSession(
    () => driver,
    (code) => codes.push(code),
  );
  return { session, calls, codes, frame: (code) => read(code) };
}

test("Повторные кадры вызывают одну проверку до явного продолжения", async () => {
  const f = fixture();
  await f.session.start();
  f.frame("first");
  f.frame("first");
  f.frame("second");
  assert.deepEqual(f.codes, ["first"]);
  assert.equal(f.calls.filter((v) => v === "pause").length, 1);
  await f.session.resume();
  f.frame("second");
  assert.deepEqual(f.codes, ["first", "second"]);
  await f.session.dispose();
});

test("Уход со страницы во время запроса камеры останавливает поздний поток", async () => {
  let release;
  const f = fixture(
    () =>
      new Promise((resolve) => {
        release = resolve;
      }),
  );
  const started = f.session.start();
  await Promise.resolve();
  const disposed = f.session.dispose();
  f.frame("late");
  release();
  await started;
  await disposed;
  assert.deepEqual(f.codes, []);
  assert.deepEqual(f.calls, ["start", "stop", "clear"]);
  await f.session.start();
  assert.equal(f.calls.filter((v) => v === "start").length, 1);
});

test("Остановка во время включения не допускает позднюю проверку", async () => {
  let release;
  const f = fixture(
    () =>
      new Promise((resolve) => {
        release = resolve;
      }),
  );
  const started = f.session.start();
  await Promise.resolve();
  const stopped = f.session.stop();
  f.frame("late");
  release();
  await started;
  await stopped;
  assert.deepEqual(f.codes, []);
  assert.deepEqual(f.calls, ["start", "stop", "clear"]);
});

test("Пауза, остановка и повторный запуск сохраняют порядок операций", async () => {
  const f = fixture();
  await f.session.start();
  f.frame("first");
  await f.session.stop();
  await f.session.resume();
  await f.session.start();
  f.frame("second");
  await f.session.dispose();
  assert.deepEqual(f.codes, ["first", "second"]);
  assert.deepEqual(f.calls, [
    "start",
    "pause",
    "stop",
    "clear",
    "start",
    "pause",
    "stop",
    "clear",
  ]);
});

test("Отказ доступа к камере позволяет повторить запуск без лишней остановки", async () => {
  let rejected = true;
  const f = fixture(async () => {
    if (rejected) throw new Error("Доступ запрещён");
  });
  await assert.rejects(f.session.start());
  rejected = false;
  await f.session.start();
  f.frame("ticket");
  await f.session.dispose();
  assert.deepEqual(f.codes, ["ticket"]);
  assert.equal(f.calls.filter((v) => v === "stop").length, 1);
});
