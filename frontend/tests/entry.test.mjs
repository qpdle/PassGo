import assert from "node:assert/strict";
import test from "node:test";
import { entryError, readEntryResult } from "../src/entryResult.ts";

const accepted = {
  result: "accepted",
  check_in_id: "51",
  checked_in_at: "2026-11-07T06:30:00Z",
  participant: { full_name: "Участник встречи" },
  request_id: "test-request",
};

test("Успешный и повторный вход сохраняют фактическое время сервера", () => {
  assert.equal(readEntryResult(accepted).result, "accepted");
  const repeated = readEntryResult({
    ...accepted,
    result: "already_checked_in",
  });
  assert.equal(repeated.checked_in_at, accepted.checked_in_at);
  assert.equal(repeated.check_in_id, accepted.check_in_id);
});

test("Повреждённый или отрицательный ответ не подтверждает вход", () => {
  for (const value of [
    null,
    {},
    { result: "revoked_ticket" },
    { ...accepted, checked_in_at: "unknown" },
    { ...accepted, participant: null },
    { ...accepted, check_in_id: 51 },
    { ...accepted, request_id: null },
  ])
    assert.throws(
      () => readEntryResult(value),
      /Подтверждение входа не получено/,
    );
});

test("Потерянный ответ и ошибка сервера требуют явной проверки того же кода", () => {
  for (const status of [0, 500, 502, 504]) {
    const error = Object.assign(new Error("Ошибка"), { status });
    assert.match(entryError(error).message, /Подтверждение входа не получено/);
    assert.match(entryError(error).message, /этого же кода/);
  }
});

test("Отсутствие доступа и превышение частоты отличаются от отказа билета", () => {
  for (const status of [403, 404])
    assert.match(
      entryError(Object.assign(new Error(), { status })).message,
      /Нет доступа/,
    );
  assert.match(
    entryError(Object.assign(new Error(), { status: 429 })).message,
    /Подождите минуту/,
  );
  const rejected = Object.assign(
    new Error("Этот билет относится к другому мероприятию."),
    { status: 409 },
  );
  assert.equal(entryError(rejected), rejected);
});
