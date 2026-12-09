import { useEffect, useId, useRef, useState } from "react";
import { Html5Qrcode, Html5QrcodeSupportedFormats } from "html5-qrcode";
import { CameraSession } from "./cameraSession";

export default function TicketCamera({
  onRead,
  disabled,
  reset,
  paused,
}: {
  onRead: (text: string) => void;
  disabled: boolean;
  reset: number;
  paused: boolean;
}) {
  const id = "camera-" + useId().replace(/[^a-zA-Z0-9]/g, "");
  const session = useRef<CameraSession | null>(null);
  const callback = useRef(onRead);
  callback.current = onRead;
  const alive = useRef(false);
  const [busy, setBusy] = useState(false);
  const [running, setRunning] = useState(false);
  const [message, setMessage] = useState("Камера включается только по кнопке.");

  useEffect(() => {
    alive.current = true;
    const current = new CameraSession(
      () => {
        const reader = new Html5Qrcode(id, {
          formatsToSupport: [Html5QrcodeSupportedFormats.QR_CODE],
          verbose: false,
        });
        return {
          start: (read) =>
            reader
              .start(
                { facingMode: "environment" },
                {
                  fps: 10,
                  qrbox: (width, height) => ({
                    width: Math.min(width, height, 250) * 0.8,
                    height: Math.min(width, height, 250) * 0.8,
                  }),
                },
                read,
                () => {},
              )
              .then(() => {}),
          pause: () => reader.pause(true),
          resume: () => reader.resume(),
          stop: () => reader.stop(),
          clear: () => reader.clear(),
        };
      },
      (text) => {
        if (!alive.current) return;
        setMessage(
          "QR прочитан. Ожидаем ответ сервера. Для нового QR нажмите «Следующий билет».",
        );
        callback.current(text);
      },
    );
    session.current = current;
    return () => {
      alive.current = false;
      void current.dispose().catch(() => {});
    };
  }, [id]);

  useEffect(() => {
    if (paused)
      void session.current?.pause().catch(() => {
        if (alive.current)
          setMessage(
            "Не удалось приостановить камеру. Остановите её кнопкой ниже.",
          );
      });
  }, [paused]);

  useEffect(() => {
    if (!reset) return;
    void session.current
      ?.resume()
      .then(() => {
        if (alive.current && running)
          setMessage("Наведите камеру на QR-код билета.");
      })
      .catch(() => {
        if (alive.current)
          setMessage(
            "Не удалось продолжить сканирование. Остановите и включите камеру заново.",
          );
      });
  }, [reset]);

  async function change(start: boolean) {
    if (busy) return;
    if (
      start &&
      (!window.isSecureContext || !navigator.mediaDevices?.getUserMedia)
    ) {
      setMessage(
        "Для камеры нужен HTTPS или localhost. Используйте ручной ввод.",
      );
      return;
    }
    setBusy(true);
    try {
      if (start) await session.current?.start();
      else await session.current?.stop();
      if (alive.current) {
        setRunning(start);
        setMessage(
          start ? "Наведите камеру на QR-код билета." : "Камера остановлена.",
        );
      }
    } catch {
      if (alive.current)
        setMessage(
          start
            ? "Камера недоступна или доступ запрещён. Проверьте разрешение камеры или введите код вручную."
            : "Не удалось остановить камеру. Закройте вкладку.",
        );
    } finally {
      if (alive.current) setBusy(false);
    }
  }

  return (
    <section aria-label="Камера для проверки билетов">
      <h3>Сканирование QR</h3>
      <div id={id} className="camera-reader" />
      <p role="status">{message}</p>
      <div className="controls">
        <button
          type="button"
          disabled={disabled || paused || busy || running}
          onClick={() => void change(true)}
        >
          Включить камеру
        </button>
        <button
          type="button"
          className="secondary"
          disabled={busy || !running}
          onClick={() => void change(false)}
        >
          Остановить камеру
        </button>
      </div>
    </section>
  );
}
