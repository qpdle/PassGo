export interface CameraDriver {
  start(read: (text: string) => void): Promise<void>;
  pause(): void;
  resume(): void;
  stop(): Promise<void>;
  clear(): void;
}

export class CameraSession {
  private driver: CameraDriver | null = null;
  private queue: Promise<void> = Promise.resolve();
  private disposed = false;
  private running = false;
  private armed = false;
  private paused = false;
  private epoch = 0;
  private create: () => CameraDriver;
  private read: (text: string) => void;

  constructor(create: () => CameraDriver, read: (text: string) => void) {
    this.create = create;
    this.read = read;
  }

  private enqueue(action: () => Promise<void>): Promise<void> {
    const task = this.queue.then(action);
    this.queue = task.catch(() => {});
    return task;
  }

  start(): Promise<void> {
    const epoch = this.epoch;
    return this.enqueue(async () => {
      if (this.disposed || this.running || epoch !== this.epoch) return;
      this.driver ??= this.create();
      this.armed = true;
      try {
        await this.driver.start((text) => {
          if (this.disposed || !this.armed || epoch !== this.epoch) return;
          this.armed = false;
          this.paused = true;
          this.driver!.pause();
          this.read(text);
        });
        this.running = true;
      } catch (error) {
        this.armed = false;
        this.driver.clear();
        throw error;
      }
    });
  }

  resume(): Promise<void> {
    return this.enqueue(async () => {
      if (this.disposed || !this.running || !this.paused) return;
      this.armed = true;
      this.driver!.resume();
      this.paused = false;
    });
  }

  pause(): Promise<void> {
    this.armed = false;
    return this.enqueue(async () => {
      if (this.disposed || !this.running || this.paused) return;
      this.driver!.pause();
      this.paused = true;
    });
  }

  stop(): Promise<void> {
    this.epoch++;
    this.armed = false;
    return this.enqueue(async () => {
      if (this.running) {
        await this.driver!.stop();
        this.running = false;
      }
      this.paused = false;
      this.driver?.clear();
    });
  }

  dispose(): Promise<void> {
    // Позднее разрешение доступа к камере тоже заканчивается остановкой.
    this.disposed = true;
    return this.stop();
  }
}
