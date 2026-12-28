import { type FormEvent, useRef, useState } from "react";
import { ApiError, accountApi } from "./api";
import { Links } from "./Info";
import { OFFLINE } from "./Start";
import { WorldMap } from "./map/Map";
import { HALF, OUTLINE, PANEL, SOLID } from "./ui";

/** `token` is from a login link. A press uses it, so a program that only opens the link does not. */
export function Login(props: { token: string | null; onIn: (email: string) => void; onOldLink: () => void }) {
  const { token, onIn, onOldLink } = props;
  const [email, setEmail] = useState("");
  const [sent, setSent] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const panel = useRef<HTMLDivElement>(null);

  async function attempt(work: () => Promise<void>) {
    if (busy) return;
    setBusy(true);
    setError("");
    try {
      await work();
    } catch (e) {
      const refused = e instanceof ApiError;
      setError(!refused ? OFFLINE : e.status === 422 ? "This is not an email address. Check it." : e.message);
      if (refused && token) onOldLink(); // back to the form
    } finally {
      setBusy(false);
    }
  }

  function send(ev: FormEvent) {
    ev.preventDefault();
    const to = email.trim();
    void attempt(async () => {
      await accountApi.sendLink(to);
      setSent(to);
    });
  }

  return (
    <>
      <WorldMap domain="flight" known={{}} searching={false} panel={panel} />
      <div ref={panel} className={`${PANEL} ${HALF}`}>
        <header className="flex min-h-14 items-center px-5 pt-2 lg:px-6 lg:pt-4">
          <h1 className="font-bold">BookingDesk</h1>
        </header>
        <main className="min-h-0 grow space-y-5 overflow-y-auto px-5 pt-2 pb-5 lg:px-6 lg:pt-8">
          <h2 className="animate-wipe text-display font-bold tracking-tighter">Log in</h2>
          {token ? (
            <button
              type="button"
              className={`${SOLID} w-full`}
              onClick={() => void attempt(async () => onIn((await accountApi.useLink(token)).email))}
            >
              Log in to BookingDesk
            </button>
          ) : (
            <form onSubmit={send} noValidate className="space-y-3">
              <p className="text-pretty">Your trips stay with your email address. There is no password.</p>
              <label htmlFor="email" className="block text-small font-semibold">
                Email
              </label>
              <input
                id="email"
                type="email"
                value={email}
                maxLength={254}
                autoComplete="email"
                aria-invalid={error ? true : undefined}
                aria-describedby={error ? "login-error" : undefined}
                onChange={(e) => setEmail(e.target.value)}
                className="min-h-12 w-full rounded-xl border-2 border-white bg-blue px-3"
              />
              <button type="submit" className={`${sent ? OUTLINE : SOLID} w-full`}>
                {sent ? "Send another link" : "Send me a link"}
              </button>
            </form>
          )}
          <p role="status" className="text-pretty break-words">
            {sent &&
              !token &&
              `Open the link for ${sent}. It works once, for 15 minutes. This prototype sends no email: the link is in the log of the agent.`}
          </p>
          {error && (
            <p
              id="login-error"
              role="alert"
              className="rounded-xl bg-white p-4 font-semibold text-pretty break-words text-error"
            >
              {error}
            </p>
          )}
          <Links />
        </main>
      </div>
    </>
  );
}
