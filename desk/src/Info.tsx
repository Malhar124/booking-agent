// The pages about the app: help, privacy and terms. They are text, so they open without the agent.
// Each sentence is checked against the code. Change the page when you change what the app keeps or sends.
import { type ReactNode, useEffect, useRef, useState } from "react";
import { type Health, hasAccounts } from "./api";
import { WorldMap } from "./map/Map";
import { LINK, Panel, TEXT_KEY } from "./ui";

const TITLES = { help: "Help", privacy: "Privacy", terms: "Terms" };
type Text = keyof typeof TITLES;
export type Page = Text | "profile" | "bookings"; // Profile.tsx, Bookings.tsx: they need the agent
type Section = [title: string, text: ReactNode];

const read = () => (/^#(help|privacy|terms|profile|bookings)$/.exec(location.hash)?.[1] as Page | undefined) ?? null;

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
    <nav aria-label="About BookingDesk" className="flex flex-wrap gap-x-part">
      {Object.entries(TITLES).map(([page, title]) => (
        <a key={page} href={`#${page}`} className={TEXT_KEY}>
          {title}
        </a>
      ))}
    </nav>
  );
}

/** The title of a page that has its own address. */
export function PageTitle({ children }: { children: string }) {
  const top = useRef<HTMLHeadingElement>(null);
  useEffect(() => {
    top.current?.focus(); // a screen reader starts at the new page
    document.title = `${children}: BookingDesk`;
    return () => {
      document.title = "BookingDesk";
    };
  }, [children]);
  return (
    <h2 ref={top} tabIndex={-1} className="text-title font-bold tracking-tight outline-none">
      {children}
    </h2>
  );
}

const DRAFT = "This is a draft of 30 December 2026. No lawyer has read it.";

function contact(health: Health | null | undefined): Section {
  const to = health?.contact;
  return [
    "Questions",
    to ? (
      <>
        Write to{" "}
        <a href={`mailto:${to}`} className={LINK}>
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
  ["Find a chat again", "Press “Profile”. It has all your chats, the newest first."],
  [
    "Book it",
    "Press “Open on” in the plan. You book and pay on the site that sells it. To change, cancel or refund a booking, go to that site.",
  ],
  [
    "Save a booking",
    "Press “Bookings” on the first page and choose the PDF of your ticket, from any site. With no PDF, paste the text of the email. Check each field. BookingDesk says until when you can cancel the flight for free, compares the price now with the price that you paid, and gives you a file for your calendar. Your next flights are also on the first page. It does not watch the price or the flight for you.",
  ],
  [
    "The free 48 hours",
    "A rule of DGCA, the aviation authority of India: for 48 hours after you book, you can cancel or change a ticket with no charge, if the flight is 7 days away or more. It is clear for a ticket from the airline itself. For a ticket from a travel site or an agent, ask them first.",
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

const FROM_GOOGLE: Section = [
  "What comes from Google",
  "Google gives BookingDesk your email address and the number of your account. BookingDesk keeps the address, and a code that it makes from the number. It uses them only to log you in and to keep your chats apart. It gets no name, no photo, and nothing from your mail or files.",
];

const privacy = (health: Health | null | undefined): Section[] => {
  const accounts = hasAccounts(health);
  const google = health?.login === "google";
  const hosted = health?.database === "postgres";
  const days = health?.keep_days ? `up to ${health.keep_days} days` : "a limited number of days";
  return [
    [
      "What it keeps",
      `Your messages, the details of your trip and the plans. They stay for ${days} after the last message of the trip. An answer of a paid price service stays for 30 minutes, for all users and with no name, so that the same search is not paid twice. The next use of BookingDesk after that time deletes them.${hosted ? "" : " A restart of the public server deletes them sooner."}`,
    ],
    [
      "Your bookings",
      `When you save a booking, BookingDesk keeps the cities, the days, the times, the airline, the flight number, the price and the number of travellers. It keeps no names and no booking code (PNR). A PDF stays on your device: your browser sends only its text. Rules on the server read the text. It is not kept, and no AI model gets it. A booking stays for ${days} after its last flight.`,
    ],
    [
      "Why it keeps it",
      "To plan your trip, to help you with a flight that you booked, to show your chats again, to count the limits for each day, and to find faults. For nothing else.",
    ],
    ...(google ? [FROM_GOOGLE] : []),
    [
      "How to delete it",
      `“Delete” in a trip, or next to it in your profile, removes the trip at once. “Delete” under a booking removes the booking.${accounts ? " “Delete account” takes back your agreement: it removes your address, all your trips and all your bookings. “Download my data” gives you a file with all of it." : ""}${hosted ? " A safety copy can keep it for up to 30 days more. It is used only to repair a loss." : ""}`,
    ],
    [
      "Who can see it",
      accounts
        ? "Only you, when you are logged in, and the person who runs BookingDesk."
        : "There are no accounts here. Other people who can open this page can see the same trips, so write nothing private.",
    ],
    [
      "Who gets the search",
      "Travelpayouts (for Aviasales) and HasData (for Google Flights and Google Hotels) get the cities, the dates, the number of people and limits such as the price, also when you compare the price of a booking. They do not get your messages. When you open a link, that site gets the same details, and its own rules apply.",
    ],
    [
      "What it counts",
      "There is a limit of messages for each day. To count them, BookingDesk keeps a code that it makes from your account or your network address. It deletes the code when it counts on a later day. The log has times, trip numbers, costs and logins, and no names and no messages.",
    ],
    [
      "In your browser",
      `The browser keeps the number of your trip until you close the tab, so a reload shows the trip again. It also keeps the size that you give this window.${accounts ? " One cookie keeps you logged in for up to 30 days, or until you do not use it for 7 days." : ""}${google ? " Another one lives for 10 minutes while you log in." : ""} There are no ads and no trackers.`,
    ],
    [
      "Who runs the server",
      `On the public address, the server is from Vercel, in Mumbai. Vercel sees your network address, as each web server does.${hosted ? " The database with your trips is from Supabase, also in Mumbai." : ""}`,
    ],
  ];
};

const TERMS: Section[] = [
  ["What it is", "BookingDesk is a free prototype that compares flights and hotels. It is not a travel agent."],
  ["Who can use it", "You must be 18 or older."],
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
  [
    "Who runs it",
    "One person in India runs BookingDesk, for free. A plan can be wrong. As far as the law allows, BookingDesk does not pay for a loss that comes from it. The law of India applies.",
  ],
];

/** One page about the app. `health` can be missing: the page opens before the agent answers. */
export function Info({ page, health }: { page: Text; health: Health | null | undefined }) {
  const panel = useRef<HTMLDivElement>(null);
  const text = page === "help" ? HELP : page === "privacy" ? privacy(health) : TERMS;
  return (
    <>
      <WorldMap domain="flight" known={{}} searching={false} panel={panel} />
      <Panel
        at={panel}
        keys={
          <a href="#" className={TEXT_KEY}>
            Back
          </a>
        }
      >
        <div className="space-y-apart">
          <PageTitle>{TITLES[page]}</PageTitle>
          {page !== "help" && <p className="font-semibold">{DRAFT}</p>}
          {[...text, contact(health)].map(([title, words]) => (
            <section key={title}>
              <h3 className="font-semibold">{title}</h3>
              <p className="break-words text-pretty">{words}</p>
            </section>
          ))}
        </div>
      </Panel>
    </>
  );
}
