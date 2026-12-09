import { useEffect, useState } from "react";
import { Link, useParams } from "react-router-dom";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import QRCode from "qrcode";
import { api, type Page } from "./api";
import { useAuth } from "./auth";
import { ErrorBox, LoadState, Pager, useAction, useApi } from "./ui";
import { dateText, statuses, type EventData } from "./types";

export type Registration = {
  id: string;
  event_id: string;
  user_id: string;
  status: "active" | "cancelled";
  ticket_id: string | null;
  checked_in_at: string | null;
  created_at: string;
  activated_at: string;
  cancelled_at: string | null;
  event: EventData;
};
type TicketData = {
  id: string;
  registration_id: string;
  event_id: string;
  status: "active" | "revoked";
  token: string | null;
  checked_in_at: string | null;
  event: EventData;
  registration_status: "active" | "cancelled";
  locations: { name_snapshot: string; address_snapshot: string }[];
};
type Attendee = {
  registration_id: string;
  user_id: string;
  full_name: string;
  email: string;
  status: "active" | "cancelled";
  created_at: string;
  checked_in_at: string | null;
};
const participation = {
  active: "Участие подтверждено",
  cancelled: "Участие отменено",
};
const availability = {
  open: "Регистрация открыта",
  not_open: "Регистрация ещё не открыта",
  closed: "Регистрация закрыта",
  full: "Свободных мест нет",
  unavailable: "Регистрация недоступна",
};

export function CancelParticipation({
  id,
  allowed,
}: {
  id: string;
  allowed: boolean;
}) {
  const [confirm, setConfirm] = useState(false);
  const action = useAction();
  const client = useQueryClient();
  if (!allowed) return null;
  return (
    <div className="participation-actions">
      {confirm ? (
        <div className="notice">
          <p>Отменить участие? Ваш билет будет отозван, а место освободится.</p>
          <div className="controls">
            <button
              className="danger"
              disabled={action.pending}
              onClick={() =>
                void action.run(async () => {
                  try {
                    await api(`/registrations/${id}/cancel/`, "POST", {});
                    setConfirm(false);
                  } finally {
                    await client.invalidateQueries({ queryKey: ["api"] });
                  }
                })
              }
            >
              {action.pending ? "Отменяем…" : "Да, отменить участие"}
            </button>
            <button
              className="secondary"
              disabled={action.pending}
              onClick={() => setConfirm(false)}
            >
              Оставить участие
            </button>
          </div>
        </div>
      ) : (
        <button className="danger" onClick={() => setConfirm(true)}>
          Отменить участие
        </button>
      )}
      <ErrorBox error={action.error} />
    </div>
  );
}

export function RegistrationPanel({ event }: { event: EventData }) {
  const auth = useAuth();
  const client = useQueryClient();
  const action = useAction();
  const queryKey = ["api", "my-registration", event.id, auth.user?.id];
  const query = useQuery({
    queryKey,
    queryFn: async () =>
      (
        await api<{ registration: Registration | null }>(
          `/events/${event.id}/my-registration/`,
        )
      ).registration,
    enabled: !!auth.user,
    refetchInterval: 15000,
  });
  const reg = query.data;
  const active = reg?.status === "active";
  const open = event.registration_state === "open";
  if (auth.loading) return <p role="status">Проверяем вход…</p>;
  return (
    <section
      className="registration-box"
      aria-label="Регистрация на мероприятие"
    >
      <h2>Участие</h2>
      <p>{availability[event.registration_state]}</p>
      {event.status === "published" && (
        <p>Свободных мест: {event.available_places}</p>
      )}
      <ErrorBox error={auth.error} />
      {!!auth.error && (
        <button onClick={auth.retry}>Повторить проверку входа</button>
      )}
      {auth.user ? (
        <LoadState query={query}>
          {reg && (
            <p role="status" className={active ? "success" : "muted"}>
              {participation[reg.status]}
            </p>
          )}
          {active && reg.ticket_id && (
            <Link className="button" to={`/tickets/${reg.ticket_id}`}>
              Открыть билет
            </Link>
          )}
          {!active && !reg?.checked_in_at && open && (
            <button
              disabled={action.pending}
              onClick={() =>
                void action.run(async () => {
                  try {
                    const saved = await api<Registration>(
                      `/events/${event.id}/registrations/`,
                      "POST",
                      {},
                    );
                    client.setQueryData(queryKey, saved);
                  } finally {
                    await client.invalidateQueries({ queryKey: ["api"] });
                  }
                })
              }
            >
              {action.pending
                ? "Записываем…"
                : reg
                  ? "Зарегистрироваться повторно"
                  : "Зарегистрироваться"}
            </button>
          )}
          {reg && (
            <CancelParticipation
              id={reg.id}
              allowed={
                active &&
                !reg.checked_in_at &&
                Date.parse(event.starts_at) > Date.now() &&
                event.status === "published"
              }
            />
          )}
        </LoadState>
      ) : (
        !auth.error &&
        open && (
          <Link
            className="button"
            to="/login"
            state={{ from: `/events/${event.id}` }}
          >
            Войти и зарегистрироваться
          </Link>
        )
      )}
      <ErrorBox error={action.error} />
    </section>
  );
}

export function MyTickets() {
  const [page, setPage] = useState(1);
  const query = useApi<Page<Registration>>(`/me/registrations/?page=${page}`);
  return (
    <section className="panel">
      <h1>Мои билеты</h1>
      <LoadState query={query}>
        {query.data?.results.length === 0 && (
          <p>
            Вы пока не записались на мероприятия.{" "}
            <Link to="/">Выбрать мероприятие</Link>
          </p>
        )}
        {query.data?.results.map((r) => (
          <article className="event" key={r.id}>
            <span className="badge">{participation[r.status]}</span>
            <h2>{r.event.title}</h2>
            <p>
              {dateText(r.event.starts_at, r.event.timezone)} ·{" "}
              {r.event.timezone}
            </p>
            <p>{statuses[r.event.status]}</p>
            {r.checked_in_at && (
              <p>
                Посещение отмечено:{" "}
                {dateText(r.checked_in_at, r.event.timezone)}
              </p>
            )}
            <div className="controls">
              {r.ticket_id && (
                <Link className="button" to={`/tickets/${r.ticket_id}`}>
                  Открыть билет
                </Link>
              )}
              <Link to={`/events/${r.event_id}`}>Страница мероприятия</Link>
            </div>
            <CancelParticipation
              id={r.id}
              allowed={
                r.status === "active" &&
                !r.checked_in_at &&
                r.event.status === "published" &&
                Date.parse(r.event.starts_at) > Date.now()
              }
            />
          </article>
        ))}
        <Pager page={page} count={query.data?.count || 0} setPage={setPage} />
      </LoadState>
    </section>
  );
}

function TicketQr({ token }: { token: string }) {
  const [qr, setQr] = useState<{ token: string; url: string } | null>(null);
  const [error, setError] = useState<unknown>(null);
  const [notice, setNotice] = useState("");
  useEffect(() => {
    let cancelled = false;
    setError(null);
    setNotice("");
    QRCode.toDataURL(token, {
      width: 320,
      margin: 4,
      errorCorrectionLevel: "M",
      color: { dark: "#000000", light: "#ffffff" },
    })
      .then((url) => {
        if (!cancelled) setQr({ token, url });
      })
      .catch(() => {
        if (!cancelled)
          setError(
            new Error(
              "Не удалось показать QR-код. Используйте код билета ниже.",
            ),
          );
      });
    return () => {
      cancelled = true;
    };
  }, [token]);
  return (
    <>
      {qr?.token === token ? (
        <img
          className="ticket-qr"
          src={qr.url}
          alt="QR-код билета"
          width="320"
          height="320"
        />
      ) : (
        !error && <p role="status">Готовим QR-код…</p>
      )}
      <ErrorBox error={error} />
      <p>Покажите QR-код сотруднику на входе. Код билета равнозначен QR.</p>
      <label>
        Код билета
        <textarea
          className="ticket-token"
          readOnly
          value={token}
          onFocus={(e) => e.currentTarget.select()}
        />
      </label>
      <button
        className="secondary"
        onClick={async () => {
          try {
            await navigator.clipboard.writeText(token);
            setNotice("Код скопирован.");
          } catch {
            setNotice("Нажмите на код, выделите его и скопируйте вручную.");
          }
        }}
      >
        Скопировать код
      </button>
      {notice && <p role="status">{notice}</p>}
    </>
  );
}

export function TicketPage() {
  const { id } = useParams();
  const query = useQuery({
    queryKey: ["api", "ticket", id],
    queryFn: () => api<TicketData>(`/tickets/${id}/`),
    refetchInterval: 15000,
    gcTime: 0,
  });
  const data = query.data;
  return (
    <section className="panel ticket-page">
      <Link to="/my-tickets">К моим билетам</Link>
      <h1>Электронный билет</h1>
      <LoadState query={query}>
        {data && (
          <>
            <h2>{data.event.title}</h2>
            <p>
              {dateText(data.event.starts_at, data.event.timezone)} —{" "}
              {dateText(data.event.ends_at, data.event.timezone)}
            </p>
            <p className="muted">Часовой пояс: {data.event.timezone}</p>
            {data.checked_in_at && (
              <p className="success">
                Посещение отмечено:{" "}
                {dateText(data.checked_in_at, data.event.timezone)}
              </p>
            )}
            {data.locations.map((l, i) => (
              <p key={i}>
                {l.name_snapshot} · {l.address_snapshot}
              </p>
            ))}
            {data.status === "active" &&
            data.registration_status === "active" &&
            data.token &&
            data.event.status === "published" &&
            Date.parse(data.event.ends_at) > Date.now() ? (
              <>
                <p className="success" role="status">
                  Билет действует
                </p>
                <TicketQr token={data.token} />
              </>
            ) : (
              <p className="notice" role="status">
                {data.event.status === "cancelled"
                  ? "Мероприятие отменено. Билет недействителен."
                  : data.checked_in_at
                    ? "Посещение уже отмечено."
                    : data.status === "revoked"
                      ? "Билет отозван. Для повторного участия получите новый билет."
                      : "Мероприятие завершено. Билет недействителен."}
              </p>
            )}
            <p>
              <Link to={`/events/${data.event_id}`}>Страница мероприятия</Link>
            </p>
            <CancelParticipation
              id={data.registration_id}
              allowed={
                data.status === "active" &&
                data.registration_status === "active" &&
                !data.checked_in_at &&
                data.event.status === "published" &&
                Date.parse(data.event.starts_at) > Date.now()
              }
            />
          </>
        )}
      </LoadState>
    </section>
  );
}

export function Attendees({ event }: { event: EventData }) {
  const [page, setPage] = useState(1);
  const query = useQuery({
    queryKey: ["api", "attendees", event.id, page],
    queryFn: () =>
      api<Page<Attendee>>(`/events/${event.id}/registrations/?page=${page}`),
    refetchInterval: 15000,
  });
  return (
    <section className="panel">
      <h2>Участники</h2>
      <LoadState query={query}>
        {query.data?.results.length === 0 && (
          <p>На мероприятие пока никто не записался.</p>
        )}
        {query.data?.results.map((r) => (
          <article className="event" key={r.registration_id}>
            <h3>{r.full_name}</h3>
            <p className="break-text">{r.email}</p>
            <p>{participation[r.status]}</p>
            <p>
              {r.checked_in_at
                ? `Посетил: ${dateText(r.checked_in_at, event.timezone)}`
                : "Посещение пока не отмечено"}
            </p>
          </article>
        ))}
        <Pager page={page} count={query.data?.count || 0} setPage={setPage} />
      </LoadState>
    </section>
  );
}
