// The pages about the app: help, privacy and terms. They are text, so they open without the agent.
// Each sentence is checked against the code. Change the page when you change what the app keeps or sends.
import { type ReactNode, useEffect, useRef, useState } from "react";
import type { Health } from "./api";
import { WorldMap } from "./map/Map";
import { PANEL, TALL, TEXT_KEY } from "./ui";

const TITLES = { help: "Help", privacy: "Privacy", terms: "Terms" };
export type Page = keyof typeof TITLES;
type Section = [title: string, text: ReactNode];

const read = () => (/^#(help|privacy|terms)$/.exec(location.hash)?.[1] as Page | undefined) ?? null;

/** The page in the address: "/#privacy". So the Back key of the browser works, and a link opens it. */
export function usePage(): Page | null {
  const [page, setPage] = useState(read);
  useEffect(() => {
    const change = () => setPage(read());
    addEventListener("hashchange", change);
    return () => removeEventListener("hashchange", change);
  }, []);
  return page;
}

export function Links() {
  return (
    <nav aria-label="About BookingDesk" className="flex flex-wrap gap-x-5">
      {Object.entries(TITLES).map(([page, title]) => (
        <a key={page} href={`#${page}`} className={`${TEXT_KEY} inline-flex items-center`}>
          {title}
        </a>
      ))}
    </nav>
  );
}

const DRAFT = "This is a draft for a prototype. No lawyer has read it.";

function contact(health: Health | null | undefined): Section {
  const to = health?.contact;
  return [
    "Questions",
    to ? (
      <>
        Write to{" "}
        <a href={`mailto:${to}`} className="underline underline-offset-4">
          {to}
        </a>
        .
      </>
    ) : (
      "There is no contact address yet: this is a prototype."
    ),
  ];
}

const HELP: Section[] = [
  [
    "Plan a trip",
    "Say where, when and your limits, in your own words: “Delhi to Goa in January for 3 nights, 2 people, flight and hotel under ₹45,000”. BookingDesk compares the days and shows up to three plans.",
  ],
  ["Change a detail", "Press a detail under the name of the trip, such as Leaving or Budget. Or write a new message."],
  [
    "Book it",
    "Press “Open on” in the plan. You book and pay on the site that sells it. To change, cancel or refund a booking, go to that site.",
  ],
  [
    "Met, Not met, Not checked",
    "Met: the offer says so. Not met: the offer says that it is not so. Not checked: no source says it, so look on the site before you pay.",
  ],
  [
    "What it cannot do",
    "It knows cities in India. It finds no trains, no buses, no flights to other countries, and one stay in each trip.",
  ],
];

const privacy = (health: Health | null | undefined): Section[] => {
  const accounts = health?.login === "email";
  const days = health?.keep_days ? `${health.keep_days} days` : "a limited number of days";
  return [
    [
      "What it keeps",
      `Your messages, the details of your trip and the plans. They stay for ${days} after the last message of the trip. The next use of BookingDesk after that deletes them.`,
    ],
    [
      "How to delete it",
      `“Delete” in a trip removes the trip at once.${accounts ? " “Delete account” removes your address and all your trips." : ""}`,
    ],
    [
      "Who can see it",
      accounts
        ? "Only you, when you are logged in, and the person who runs BookingDesk."
        : "There are no accounts here. Other people who can open this page can see the same trips, so write nothing private.",
    ],
    [
      "Who gets the search",
      "Travelpayouts (for Aviasales) and HasData (for Google Flights and Google Hotels) get the cities, the dates, the number of people and limits such as the price. They do not get your messages. When you open a link, that site gets the same details, and its own rules apply.",
    ],
    [
      "What it counts",
      "There is a limit of messages for each day. To count them, BookingDesk keeps a code that it makes from your account or your network address. It deletes the code when it counts on a later day. The log has times, trip numbers and costs, and no messages.",
    ],
    [
      "In your browser",
      `The browser keeps the number of your trip until you close the tab, so a reload shows the trip again.${accounts ? " One cookie keeps you logged in for 30 days." : ""} There are no ads and no trackers.`,
    ],
    ["Who runs the server", "On the public address, the server is from Vercel, in Mumbai."],
  ];
};

const TERMS: Section[] = [
  ["What it is", "BookingDesk is a free prototype that compares flights and hotels. It is not a travel agent."],
  [
    "Your booking",
    "BookingDesk takes no bookings and no payments. Your contract is with the site that sells the flight or the hotel, and the rules of that site apply.",
  ],
  [
    "Prices",
    "Prices come from other companies and can be old. The plan says when each price was read. Only the price on the site that sells it counts. The hotel tax in a total is an estimate.",
  ],
  [
    "Mistakes",
    "A plan can be wrong, and a cheaper offer can exist. Check the dates, the airport and the rules before you pay.",
  ],
  ["The order of the plans", "BookingDesk earns no commission. No seller can change the order."],
  ["The service", "There are limits for each day. The service can stop, and a saved trip can be lost."],
  ["Not decided yet", "Who runs BookingDesk, what it is liable for, and which law applies."],
];

/** One page about the app. `health` can be missing: the page opens before the agent answers. */
export function Info({ page, health }: { page: Page; health: Health | null | undefined }) {
  const panel = useRef<HTMLDivElement>(null);
  const top = useRef<HTMLHeadingElement>(null);
  useEffect(() => {
    top.current?.focus(); // a screen reader starts at the new page
    document.title = `${TITLES[page]}: BookingDesk`;
    return () => {
      document.title = "BookingDesk";
    };
  }, [page]);

  const text = page === "help" ? HELP : page === "privacy" ? privacy(health) : TERMS;
  return (
    <>
      <WorldMap domain="flight" known={{}} searching={false} panel={panel} />
      <div ref={panel} className={`${PANEL} ${TALL}`}>
        <header className="flex min-h-14 items-center justify-between gap-4 px-5 pt-2 lg:px-6 lg:pt-4">
          <h1 className="font-bold">BookingDesk</h1>
          <a href="#" className={`${TEXT_KEY} inline-flex items-center`}>
            Back
          </a>
        </header>
        <main className="min-h-0 grow space-y-5 overflow-y-auto overscroll-contain px-5 pt-2 pb-5 lg:px-6">
          <h2 ref={top} tabIndex={-1} className="text-title font-bold tracking-tight outline-none">
            {TITLES[page]}
          </h2>
          {page !== "help" && <p className="font-semibold">{DRAFT}</p>}
          {[...text, contact(health)].map(([title, words]) => (
            <section key={title}>
              <h3 className="font-semibold">{title}</h3>
              <p className="break-words text-pretty">{words}</p>
            </section>
          ))}
        </main>
      </div>
    </>
  );
}
