import { useEffect, useState } from "react";
import { Classic } from "./Classic";
import { Desk } from "./Desk";
import { Info, usePage } from "./Info";
import { Login } from "./Login";
import { useHealth } from "./Start";
import { accountApi, hasAccounts } from "./api";

/** The key in "/#login=...". It leaves the address bar at once, so it is not in the history. */
function useLoginLink() {
  const [token, setToken] = useState<string | null>(null);
  useEffect(() => {
    function read() {
      const found = /^#login=([\w-]+)$/.exec(location.hash);
      if (!found) return;
      setToken(found[1]!);
      history.replaceState(null, "", location.pathname);
    }
    read();
    addEventListener("hashchange", read); // a link that is pasted in an open page
    return () => removeEventListener("hashchange", read);
  }, []);
  return [token, setToken] as const;
}

export default function App() {
  const health = useHealth();
  const [token, setToken] = useLoginLink();
  const page = usePage();
  const [email, setEmail] = useState<string | null>(); // undefined: asking. null: logged out
  const accounts = hasAccounts(health);

  useEffect(() => {
    if (!accounts) return;
    accountApi
      .me()
      .then((me) => setEmail(me.email))
      .catch(() => setEmail(null));
  }, [accounts]);

  // The pages describe the planner of today, not the agent of before.
  if (page && page !== "profile" && page !== "bookings" && health?.planner !== "classic")
    return <Info key={page} page={page} health={health} />;
  // Which page it is: no trip page that goes away again, with the words that were typed in it.
  if (health === undefined || (accounts && email === undefined && !token)) {
    return <p className="p-edge">Connecting to the agent</p>;
  }
  if (health?.planner === "classic") return <Classic health={health} />;
  if (!accounts) return <Desk health={health} />;
  if (token || !email) {
    return (
      <Login
        googleUrl={health?.login_url}
        token={token}
        onOldLink={() => setToken(null)}
        onIn={(who) => {
          setToken(null);
          setEmail(who);
        }}
      />
    );
  }
  return <Desk key={email} health={health} account={{ email, onOut: () => setEmail(null) }} />;
}
