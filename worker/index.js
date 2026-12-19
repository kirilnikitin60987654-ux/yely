import { Container, getContainer } from "@cloudflare/containers";

// Контейнер із ботом (Python + yt-dlp + ffmpeg).
export class BotContainer extends Container {
  defaultPort = 8080; // health-сервер усередині контейнера
  sleepAfter = "15m"; // таймер сну оновлюється при кожному запиті (див. cron нижче)

  constructor(ctx, env) {
    super(ctx, env);
    // Секрети з Cloudflare передаємо у змінні середовища контейнера
    this.envVars = {
      BOT_TOKEN: env.BOT_TOKEN,
      ADMIN_IDS: env.ADMIN_IDS ?? "",
      R2_ACCOUNT_ID: env.R2_ACCOUNT_ID,
      R2_ACCESS_KEY_ID: env.R2_ACCESS_KEY_ID,
      R2_SECRET_ACCESS_KEY: env.R2_SECRET_ACCESS_KEY,
      R2_BUCKET: env.R2_BUCKET,
      YT_PLAYER_CLIENT: env.YT_PLAYER_CLIENT ?? "",
    };
    // Порожні значення не передаємо (щоб спрацювали значення за замовчуванням у коді)
    for (const k of Object.keys(this.envVars)) {
      if (!this.envVars[k]) delete this.envVars[k];
    }
  }

  onStart() {
    console.log("Bot container started");
  }
  onStop() {
    console.log("Bot container stopped");
  }
  onError(error) {
    console.error("Bot container error:", error);
  }
}

const bot = (env) => getContainer(env.BOT, "main"); // завжди один і той самий екземпляр

export default {
  // Відкрите посилання на Worker показує, чи живий бот
  async fetch(request, env) {
    return bot(env).fetch(request);
  },

  // Cron: запускає контейнер і не дає йому заснути
  async scheduled(_event, env, ctx) {
    ctx.waitUntil(bot(env).fetch(new Request("http://container/health")));
  },
};
