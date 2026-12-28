-- BookingDesk on Supabase. Run it once in an empty project (deploy/README.md, ADR-026).
--
-- The app gets a login and a schema of its own. Supabase shows the schema "public" to the internet
-- (its Data API), so the app refuses to start there. The app makes its tables itself.

create role bookingdesk login;
grant bookingdesk to postgres; -- so that you see the tables in the dashboard
create schema desk;
grant usage, create on schema desk to bookingdesk;
alter role bookingdesk set search_path = desk;

-- Only one server saves at a time. One that Vercel freezes in the middle must not stop the others.
alter role bookingdesk set idle_in_transaction_session_timeout = '10s';
alter role bookingdesk set lock_timeout = '10s';
alter role bookingdesk set statement_timeout = '15s';

-- Then give the login a long random password, and never save it in this file:
--   alter role bookingdesk password '...';
--
-- To go back. This deletes all trips:
--   drop schema desk cascade; drop role bookingdesk;
