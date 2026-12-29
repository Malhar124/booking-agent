import { type FormEvent, useEffect, useRef, useState } from "react";
import { ApiError, accountApi } from "./api";
import { Links } from "./Info";
import { OFFLINE } from "./Start";
import google from "./google.png";
import { WorldMap } from "./map/Map";
import { Alert, FIELD, OUTLINE, Panel, SOLID } from "./ui";

const AGREE = "When you log in, you agree to Privacy and Terms."; // above the key: a person reads it before the press

/** The logo is a file of Google, unchanged. By its rules it stands on white, also while the key is blue.
 * Google sends the browser back to "/", or to "/#login-failed" when nobody is logged in. */
function WithGoogle({ url }: { url: string }) {
  const [failed] = useState(() => location.hash === "#login-failed");
  useEffect(() => {
    if (failed) history.replaceState(null, "", location.pathname); // a reload does not say it again
  }, [failed]);
  return (
    <div className="space-y-part">
      <p className="text-pretty">{`BookingDesk gets your email address, and no name, photo or mail. ${AGREE}`}</p>
      {failed && <Alert title="You are not logged in. Try again." />}
      <a href={url} className={`${SOLID} w-full`}>
        <img src={google} alt="" width="20" height="20" className="box-content rounded-full bg-white p-line" />
        Continue with Google
      </a>
    </div>
  );
}

/** `token` is from a login link. A press uses it, so a program that only opens the link does not. */
export function Login(props: {
  googleUrl?: string;
  token: string | null;
  onIn: (email: string) => void;
  onOldLink: () => void;
}) {
  const { googleUrl, token, onIn, onOldLink } = props;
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
      <Panel at={panel} tall={false}>
        <div className="space-y-apart">
          <h2 className="animate-wipe text-display font-bold tracking-tighter">Log in</h2>
          <p className="text-pretty">
            BookingDesk compares flights and hotels in India for your dates and your budget.
          </p>
          {googleUrl ? (
            <WithGoogle url={googleUrl} />
          ) : token ? (
            <button
              type="button"
              className={`${SOLID} w-full`}
              onClick={() => void attempt(async () => onIn((await accountApi.useLink(token)).email))}
            >
              Log in to BookingDesk
            </button>
          ) : (
            <form onSubmit={send} noValidate className="space-y-part">
              <p className="text-pretty">{`Your trips stay with your email address. There is no password. ${AGREE}`}</p>
              <div className="space-y-near">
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
                  className={`${FIELD} w-full`}
                />
              </div>
              {error && <Alert id="login-error" title={error} />}
              <button type="submit" className={`${sent ? OUTLINE : SOLID} w-full`}>
                {sent ? "Send another link" : "Send me a link"}
              </button>
            </form>
          )}
          <p role="status" className="text-pretty break-words empty:m-0">
            {sent &&
              !token &&
              `Open the link for ${sent}. It works once, for 15 minutes. This prototype sends no email: the link is in the log of the agent.`}
          </p>
          {error && token && <Alert title={error} />}
          <Links />
        </div>
      </Panel>
    </>
  );
}
