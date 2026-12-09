import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { api, type Page } from "./api";
import { LoadState, Pager } from "./ui";
import { dateText, type EventData } from "./types";

type Attempt = {
  id: string;
  actor: { id: string; full_name: string };
  result: string;
  attempted_at: string;
  request_id: string;
};
const results: Record<string, string> = {
  accepted: "Вход подтверждён",
  already_checked_in: "Участник уже вошёл",
  invalid_ticket: "Билет не найден",
  revoked_ticket: "Билет отозван",
  wrong_event: "Билет другого мероприятия",
  checkin_not_open: "Вход ещё не открыт",
  event_cancelled: "Мероприятие отменено",
  event_completed: "Мероприятие завершено",
};

export function ScanJournal({ event }: { event: EventData }) {
  const [page, setPage] = useState(1);
  const query = useQuery({
    queryKey: ["api", "scan-attempts", event.id, page],
    queryFn: () =>
      api<Page<Attempt>>(`/events/${event.id}/scan-attempts/?page=${page}`),
    refetchInterval: 15000,
  });
  return (
    <section className="panel" aria-label="Журнал проверок">
      <h2>Журнал проверок</h2>
      <p>
        Последние проверки показаны первыми. Повторные запросы сохраняются
        отдельно от посещения.
      </p>
      <LoadState query={query}>
        {query.data?.results.length === 0 && <p>Билеты пока не проверяли.</p>}
        {query.data?.results.map((row) => (
          <article className="event" key={row.id}>
            <h3>{results[row.result] || "Неизвестный результат"}</h3>
            <p>{dateText(row.attempted_at, event.timezone)}</p>
            <p>Сотрудник: {row.actor.full_name}</p>
          </article>
        ))}
        <Pager page={page} count={query.data?.count || 0} setPage={setPage} />
      </LoadState>
    </section>
  );
}
