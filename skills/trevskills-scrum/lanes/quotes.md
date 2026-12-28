# One With Arts quotes and mockups

Read this before any One With Arts quote or mockup is built or changed.

## Quotes

- **Build it on the dashboard.** A quote job creates the real quote (Admin Review, `POST /api/quotes/agent`, unsent) right away from the best reading of the order. Creating or changing an unsent quote never waits for a yes. Sending it to the customer still does, through `lanes/task.md` **Send approval.**
- **Ask after.** An open question (such as 1 or 2 colors) is asked after the quote exists, with its order number and link, and the answer is applied to that same quote.
- **Never just tell a quote.** No chat or job gives a total or says a quote is ready unless it comes from a quote that exists on the dashboard, and it names the order number. If the create fails, the job says no quote exists, gives the error and gives no total.
- **One quote per ask.** Never create a second quote for the same ask, including on a retry, resume or rework.
  - Before creating, look for the quote in the job's `report.md` and on the customer's recent quotes. An existing one is changed with `POST /api/quotes/agent/update` or in the quote builder.
  - Before the create call, save the request body to `$F/jobs/$ID/quote-request.json`. Send it with `Idempotency-Key: job-$ID`. A retry with no order number in `report.md` sends that saved body and key unchanged.
  - Append `Quote <number> <link>` to `report.md` as soon as the reply arrives.
  - A 409 that names an `orderId` (the open quote made today) means read that quote and change it if it is the same ask. `separateQuoteReason` is only for a different ask.
