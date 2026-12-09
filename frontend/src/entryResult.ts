export type CheckInResult = {
  result: "accepted" | "already_checked_in";
  check_in_id: string;
  checked_in_at: string;
  participant: { full_name: string };
  request_id: string;
};

export function readEntryResult(value: unknown): CheckInResult {
  const data = value as Partial<CheckInResult> | null;
  if (
    !data ||
    !["accepted", "already_checked_in"].includes(data.result || "") ||
    typeof data.check_in_id !== "string" ||
    !/^[1-9][0-9]*$/.test(data.check_in_id) ||
    typeof data.checked_in_at !== "string" ||
    !Number.isFinite(Date.parse(data.checked_in_at)) ||
    typeof data.participant?.full_name !== "string" ||
    !data.participant.full_name.trim() ||
    typeof data.request_id !== "string" ||
    !data.request_id
  ) {
    throw new Error(
      "Подтверждение входа не получено. Повторите проверку этого же кода.",
    );
  }
  return data as CheckInResult;
}

export function entryError(error: unknown): Error {
  const status =
    error instanceof Error && "status" in error ? error.status : null;
  if (status === 0 || (typeof status === "number" && status >= 500))
    return new Error(
      "Подтверждение входа не получено. Проверьте соединение и повторите проверку этого же кода.",
    );
  if (status === 403 || status === 404)
    return new Error(
      "Нет доступа к проверке этого мероприятия. Обновите список или обратитесь к организатору.",
    );
  if (status === 429)
    return new Error(
      "Слишком много проверок. Подождите минуту и повторите запрос.",
    );
  return error instanceof Error
    ? error
    : new Error(
        "Не удалось подтвердить вход. Повторите проверку этого же кода.",
      );
}
