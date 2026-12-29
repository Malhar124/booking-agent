# ADR-031: Paid answers for all servers

## Status
Accepted by the owner. Changes an alternative that [ADR-009](009-a-backend-that-holds.md) rejected.

## Date
2026-12-29

## Context
A paid answer is used again for 30 minutes, so that the same search is not paid twice. It was only in the
memory of one server. On one computer a restart is rare. Vercel starts and stops servers all the time, and
each deploy starts a new one. Then the same search took 20 s and 15 credits again, of 500 a month.

## Decision
**A table `answers` in the database of the trips** (`agent/answers.py`): the search, the time until which its
prices count as fresh, and the answer as it came. A server looks in its memory, then in the table, then it
pays. A search that must not pay ("free") also looks in the table.

**Still 30 minutes.** The plan shows the time of the source, not the time of the second look. After that the
price is asked again.

**An answer has no user.** It belongs to a search: cities, dates, number of people and limits. The key is a
hash, because a token of Google can be too long for an index. Old rows go at the start of a server and
at each run. The Privacy page says so. A copy of the database does not have them.

**A fault while saving does not take the answer from the user.** It is paid. The log says `answer_not_kept`.

## Alternatives considered
- **Upstash Redis:** it deletes old rows itself. But it is one more company, one more key and one more package.
- **The cache of Vercel:** it does not work on one computer, and its tests need Vercel.
- **Longer than 30 minutes:** fewer credits, but the plan would show prices that are not true any more.

## Consequences
- A search that is not in memory needs one more look in the database, some milliseconds each.
- Two servers that start the same search in the same seconds both pay. One server still pays once.
- An answer of a deleted trip or account can stay until its 30 minutes are over and somebody uses the app. It
  was the same in memory. It does not say whose search it was.
- The app makes the table at its first start. Then turn on row level security for it
  ([deploy/README.md](../../deploy/README.md)). The version before does not know the table, so `vercel rollback`
  works. To remove it: `drop table desk.answers`.
