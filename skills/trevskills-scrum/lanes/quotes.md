# One With Arts quotes and mockups

Read this before any One With Arts quote or mockup is built or changed.

## Quotes

- **Build it on the dashboard.** A quote job creates the real quote (Admin Review, `POST /api/quotes/agent`, unsent) right away from the best reading of the order. Creating or changing an unsent quote never waits for a yes. Sending it to the customer still does, through `lanes/task.md` **Send approval.**
- **Ask after.** An open question (such as 1 or 2 colors) is asked after the quote exists, with its order number and link, and the answer is applied to that same quote.
- **Never just tell a quote.** No chat or job gives a total or says a quote is ready unless it comes from a quote that exists on the dashboard, and it names the order number. If the create fails, the job says no quote exists, gives the error and gives no total.
- **Site blanks only** (Trevor 2026-12-31, quote #610: "building quotes we use our blanks unlesss i specifically ask for going off finding new ones"). Follow the onewitharts.com blanks rule at the top of `trevskills-email/profiles/owa/blanks.md`: Trevor's pick wins, no vendor or web search for a new blank unless his request asks for it, and when nothing on the site fits the job stops and asks him, naming the closest site blanks and what does not match. A customer provided line is only for garments the customer really brings, never a stand in for an outside blank.
- **One quote per ask.** Never create a second quote for the same ask, including on a retry, resume or rework.
  - Before creating, look for the quote in the job's `report.md` and on the customer's recent quotes. An existing one is changed with `POST /api/quotes/agent/update` or in the quote builder.
  - Before the create call, save the request body to `$F/jobs/$ID/quote-request.json`. Send it with `Idempotency-Key: job-$ID`. A retry with no order number in `report.md` sends that saved body and key unchanged.
  - Append `Quote <number> <link>` to `report.md` as soon as the reply arrives.
  - A 409 that names an `orderId` (the open quote made today) means read that quote and change it if it is the same ask. `separateQuoteReason` is only for a different ask.
- **A returning customer gets their own past pricing** (Trevor 2026-12-29, order 616: "we alreadyt have all his screens made and kept also i give him a bundle deal so i bring the back prints into a cheaper catergory"). The create API charges full setup and the plain chart price, so before a total goes to anyone:
  - Read what the customer's last orders charged for setup and per print, and look in `trevskills-email/profiles/owa/customers.md` for a deal Trevor gave them. Only a deal found there or on those orders counts: never invent one.
  - Art that matches a print on an earlier order of theirs (same art, size and colors) uses the screen on file: no film or screen charge. A new or changed print keeps its setup.
  - Never use a discount for this (Trevor 2026-12-29: "i dont dig the discount i feel like if we have the screen alreeady we leave that out"). Screens on file means no setup line at all, and a bundle deal is each print's own price category.
  - Until the agent API can set those two, leave the quote unsent, and give Trevor the exact changes to make in the quote builder: the setup to take off and how many categories each print goes down. No total goes in a draft to the customer until the quote shows it.

## Customer art

- **Look first.** Before building a quote or mockup, open every print (front, back and sleeves) on that customer's last quotes and orders (`GET /api/quotes/agent/lines?orderId=<id>` and the order page's mockups), and reuse the real vector pieces, size and placement.
- **Their art only.** Never typeset, redraw or substitute a font for customer art. If a piece is not there after that search, say which piece and stop the art work. No stand-in goes on a quote: the quote is created or kept with that print's art left off.
- **Compare before done.** Before it is called done, compare the new mockup beside the customer's last one for art, font, placement, garment and sleeve length, and run the existing mockup check (`GET /api/quotes/agent/link?orderId=<id>&mockups=1`) before a link goes out.
