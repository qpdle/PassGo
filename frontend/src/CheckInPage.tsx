import { useEffect, useRef, useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { allPages, api } from "./api";
import { entryError, readEntryResult, type CheckInResult } from "./entryResult";
import { ErrorBox, LoadState } from "./ui";
import { dateText, statuses } from "./types";
import TicketCamera from "./TicketCamera";

type EntryEvent = {
  id: string;
  title: string;
  timezone: string;
  status: string;
  starts_at: string;
  ends_at: string;
  checkin_opens_at: string;
  checkin_state: "open" | "not_open" | "closed" | "cancelled" | "draft";
};
const entryStates = {
  open: "Вход открыт",
  not_open: "Вход ещё не открыт",
  closed: "Вход закрыт",
  cancelled: "Мероприятие отменено",
  draft: "Мероприятие ещё не опубликовано",
};

export default function CheckInPage() {
  const [eventId, setEventId] = useState("");
  const events = useQuery({
    queryKey: ["api", "check-in-events"],
    queryFn: () => allPages<EntryEvent>("/me/check-in-events/"),
    refetchInterval: 15000,
  });
  const selected = events.data?.find((e) => e.id === eventId);
  return (
    <section className="panel">
      <h1>Проверка билетов</h1>
      <p>
        Выберите мероприятие и введите код билета. Успешная проверка сразу
        отмечает посещение.
      </p>
      <LoadState query={events}>
        {events.data?.length === 0 ? (
          <p>
            Нет доступных мероприятий. Организатор должен назначить вас
            сотрудником входа.
          </p>
        ) : (
          <label>
            Мероприятие для проверки
            <select
              value={selected?.id || ""}
              onChange={(e) => setEventId(e.target.value)}
            >
              <option value="" disabled hidden>
                Выберите мероприятие
              </option>
              {events.data?.map((e) => (
                <option key={e.id} value={e.id}>
                  {e.title} · {statuses[e.status] || e.status}
                </option>
              ))}
            </select>
          </label>
        )}
        {eventId && !selected && (
          <p role="status">
            Выбранное мероприятие больше недоступно. Проверьте назначение
            сотрудника.
          </p>
        )}
        {selected && <ManualCheckIn key={selected.id} event={selected} />}
      </LoadState>
    </section>
  );
}

function ManualCheckIn({ event }: { event: EntryEvent }) {
  const client = useQueryClient();
  const [code, setCode] = useState("");
  const [busy, setBusy] = useState(false);
  const [result, setResult] = useState<CheckInResult | null>(null);
  const [error, setError] = useState<unknown>(null);
  const lock = useRef(false);
  const alive = useRef(true);
  const input = useRef<HTMLInputElement>(null);
  const [resetCamera, setResetCamera] = useState(0);
  useEffect(() => {
    alive.current = true;
    return () => {
      alive.current = false;
    };
  }, []);
  async function submit(value = code) {
    if (lock.current) return;
    setResult(null);
    setError(null);
    const token = value.trim();
    if (!/^[A-Za-z0-9_-]{43}$/.test(token)) {
      setError(
        new Error(
          "Вставьте полный код билета: 43 символа без пробелов внутри.",
        ),
      );
      return;
    }
    lock.current = true;
    setBusy(true);
    try {
      const saved = readEntryResult(
        await api<unknown>(`/events/${event.id}/check-ins/`, "POST", { token }),
      );
      if (alive.current) setResult(saved);
      await client.invalidateQueries({ queryKey: ["api"] });
    } catch (e) {
      if (alive.current) setError(entryError(e));
    } finally {
      lock.current = false;
      if (alive.current) setBusy(false);
    }
  }
  return (
    <section className="entry-workplace" aria-label="Проверка входа">
      <h2>{event.title}</h2>
      <p>
        {dateText(event.starts_at, event.timezone)} —{" "}
        {dateText(event.ends_at, event.timezone)}
      </p>
      <p>
        Часовой пояс: {event.timezone}. Вход с{" "}
        {dateText(event.checkin_opens_at, event.timezone)}.
      </p>
      <p className="badge">{entryStates[event.checkin_state]}</p>
      <TicketCamera
        disabled={busy}
        paused={busy || !!result || !!error}
        reset={resetCamera}
        onRead={(text) => {
          if (lock.current) return;
          setCode(text);
          void submit(text);
        }}
      />
      <h3>Ручной ввод</h3>
      <form
        onSubmit={(e) => {
          e.preventDefault();
          void submit();
        }}
      >
        <label>
          Код билета
          <input
            ref={input}
            value={code}
            maxLength={512}
            required
            autoComplete="off"
            autoCapitalize="off"
            spellCheck={false}
            disabled={busy}
            onChange={(e) => {
              setCode(e.target.value);
              setResult(null);
              setError(null);
            }}
          />
        </label>
        <div className="controls">
          <button type="submit" disabled={busy || !code.trim()}>
            {busy ? "Проверяем…" : "Проверить билет"}
          </button>
          <button
            type="button"
            className="secondary"
            disabled={busy}
            onClick={() => {
              setCode("");
              setResult(null);
              setError(null);
              setResetCamera((value) => value + 1);
              input.current?.focus();
            }}
          >
            Следующий билет
          </button>
        </div>
      </form>
      <ErrorBox error={error} />
      {result && (
        <div
          role="status"
          className={
            result.result === "accepted"
              ? "entry-result success"
              : "entry-result notice"
          }
        >
          <h3>
            {result.result === "accepted"
              ? "Вход подтверждён"
              : "Участник уже вошёл"}
          </h3>
          <p>{result.participant.full_name}</p>
          <p>Первый вход: {dateText(result.checked_in_at, event.timezone)}</p>
          {result.result === "already_checked_in" && (
            <p>Повторный вход не зарегистрирован.</p>
          )}
        </div>
      )}
    </section>
  );
}
